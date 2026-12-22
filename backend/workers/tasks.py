import asyncio
import sys
import uuid
import structlog
import logging
import json
from backend.workers.celery_app import celery_app
from backend.db.session import AsyncSessionLocal, use_session_factory
from backend.config import get_settings

logger = structlog.get_logger(__name__)

_STREAM_MAXLEN = 5000
_STREAM_TTL_SECONDS = 86400
_CHAT_TASK_LIMITS = {} if sys.platform == "win32" else {"soft_time_limit": 600, "time_limit": 660}
_FILE_TASK_LIMITS = {} if sys.platform == "win32" else {"soft_time_limit": 1800, "time_limit": 1860}


async def _xadd_bounded(redis_client, stream_key: str, fields: dict) -> None:
    """Append to a Redis stream with bounded length and expiration TTL."""
    await redis_client.xadd(stream_key, fields, maxlen=_STREAM_MAXLEN, approximate=True)
    await redis_client.expire(stream_key, _STREAM_TTL_SECONDS)

@celery_app.task(bind=True, max_retries=3, queue='agent_tasks')
def delete_user_data_task(self, user_id: str):
    """GDPR/DPDPA erasure task: remove user's uploaded files, Redis keys, and DB account."""
    try:
        return asyncio.run(_delete_user_data_async(user_id))
    except Exception as exc:
        logger.error("delete_user_data_task_failed", user_id=user_id, exc_info=True)
        raise self.retry(exc=exc, countdown=30)


async def _delete_user_data_async(user_id: str) -> dict:
    import shutil
    from pathlib import Path
    import redis.asyncio as aioredis
    from sqlalchemy import select, delete, pool
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
    from backend.db.models.conversation import Conversation
    from backend.db.models.file import File
    from backend.db.models.user import User

    uid = uuid.UUID(str(user_id))
    settings = get_settings()
    upload_root = Path(settings.UPLOAD_DIR).resolve()

    local_engine = create_async_engine(settings.DATABASE_URL, pool_pre_ping=True, poolclass=pool.NullPool)
    LocalSession = async_sessionmaker(local_engine, class_=AsyncSession, expire_on_commit=False)
    r = aioredis.from_url(settings.REDIS_URL, decode_responses=True, socket_timeout=2.0, socket_connect_timeout=2.0)

    removed_files = 0
    removed_redis_keys = 0
    conv_ids: list[str] = []

    try:
        async with LocalSession() as db:
            conv_rows = (await db.execute(select(Conversation.id).where(Conversation.user_id == uid))).scalars().all()
            conv_ids = [str(cid) for cid in conv_rows]

            file_rows = (await db.execute(select(File.storage_key).where(File.user_id == uid))).scalars().all()
            for storage_key in file_rows:
                if not storage_key:
                    continue
                candidate = (upload_root / storage_key).resolve()
                if candidate.is_relative_to(upload_root) and candidate.is_file():
                    try:
                        candidate.unlink()
                        removed_files += 1
                    except OSError:
                        logger.warning("gdpr_file_unlink_failed", user_id=str(uid))

            # Remove per-user directory inside UPLOAD_DIR if present and strictly contained
            user_dir = (upload_root / str(uid)).resolve()
            if user_dir.is_relative_to(upload_root) and user_dir != upload_root and user_dir.is_dir():
                shutil.rmtree(user_dir, ignore_errors=True)

            await db.execute(delete(User).where(User.id == uid))
            await db.commit()

        # Best-effort Redis cleanup for streams, cancel flags, and rate limits
        try:
            keys_to_delete = [f"stream:conversation:{cid}" for cid in conv_ids]
            keys_to_delete.append(f"rate_limit:user:{uid}")
            if keys_to_delete:
                removed_redis_keys += await r.delete(*keys_to_delete)
            async for key in r.scan_iter(match=f"cancel:request:{uid}:*", count=100):
                removed_redis_keys += await r.delete(key)
            async for key in r.scan_iter(match=f"rate_limit:*:{uid}", count=100):
                removed_redis_keys += await r.delete(key)
        except Exception:
            logger.warning("gdpr_redis_cleanup_failed", user_id=str(uid), exc_info=True)

        logger.info(
            "delete_user_data_task_completed",
            user_id=str(uid),
            removed_files=removed_files,
            removed_redis_keys=removed_redis_keys,
        )
        return {"status": "deleted", "removed_files": removed_files, "removed_redis_keys": removed_redis_keys}
    finally:
        try:
            await local_engine.dispose()
        except Exception:
            logger.warning("engine_dispose_failed", exc_info=True)
        await r.aclose()

# Fix P2: Added soft_time_limit and time_limit on POSIX to prevent wedging workers (unsupported on Windows)
@celery_app.task(bind=True, max_retries=3, queue='interactive', **_CHAT_TASK_LIMITS)
def process_chat_task(self, chat_request_dict: dict, user_id: str, conversation_id: str, request_id: str):
    asyncio.run(_process_chat_async(chat_request_dict, user_id, conversation_id, request_id))

async def _process_chat_async(chat_request_dict: dict, user_id: str, conversation_id: str, request_id: str):
    import time
    import redis.asyncio as aioredis
    from backend.observability.logger import user_id_var, request_id_var, conversation_id_var, llm_usage_var
    from backend.observability.metrics import AgentMetrics

    token_user = user_id_var.set(str(user_id))
    token_req = request_id_var.set(str(request_id))
    token_conv = conversation_id_var.set(str(conversation_id))
    llm_usage_var.set(None)
    turn_start = time.monotonic()
    metrics = AgentMetrics()

    settings = get_settings()
    r = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
    stream_key = f"stream:conversation:{conversation_id}"
    cancel_key = f"cancel:request:{user_id}:{request_id}"
    
    try:
        from backend.llm.ollama_provider import OllamaProvider
        from backend.llm.gateway import LLMGateway
        from backend.lystra.orchestration.execution_manager import ExecutionManager
        from backend.crud.message import message as crud_message
        from backend.schemas.message import MessageCreate
        
        from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
        from sqlalchemy import pool
        
        # Fix P2: Use NullPool so we don't exhaust global DB connections by making a full pool per task
        local_engine = create_async_engine(settings.DATABASE_URL, pool_pre_ping=True, poolclass=pool.NullPool)
        LocalSession = async_sessionmaker(local_engine, class_=AsyncSession, expire_on_commit=False)
        
        with use_session_factory(LocalSession):
            async with LocalSession() as db:
                # Fix P3: Idempotency protection inside the task itself
                from sqlalchemy import select
                from backend.db.models.message import Message
                stmt = select(Message).where(Message.request_id == request_id, Message.role == "assistant")
                existing_msg = (await db.execute(stmt)).scalars().first()
                if existing_msg:
                    logger.info("task_idempotency_hit", request_id=request_id)
                    # Task already ran to completion, just exit successfully
                    return
                
                # Fetch sliding-window history (excluding the just-persisted current user message to avoid duplication)
                history = await crud_message.get_conversation_messages(db, conversation_id=uuid.UUID(conversation_id))
                chat_message = chat_request_dict.get("message", "")
                style_modifier = chat_request_dict.get("style_modifier")
                polish_english_only = bool(chat_request_dict.get("polish_english_only", False))
                user_location = chat_request_dict.get("user_location")
                user_timezone = chat_request_dict.get("user_timezone")
                raw_file_ids = list(chat_request_dict.get("file_ids") or [])
                if chat_request_dict.get("file_id"):
                    raw_file_ids.append(chat_request_dict["file_id"])
                for att in (chat_request_dict.get("attachments") or []):
                    if isinstance(att, dict) and att.get("file_id"):
                        raw_file_ids.append(att["file_id"])
                attached_file_ids = [str(fid) for fid in dict.fromkeys(raw_file_ids) if fid]
                if history and history[-1].role == "user" and history[-1].content == chat_message:
                    history = history[:-1]
                history_dicts = [{"role": m.role, "content": m.content} for m in history[-10:]]
                
                # Init pipeline
                bg_llm = LLMGateway(OllamaProvider())
                execution_manager = ExecutionManager(bg_llm)
                
                await _xadd_bounded(r, stream_key, {
                    "event_type": "message.chunk",
                    "payload": json.dumps({"delta": ""}),
                    "request_id": request_id
                })
                
                # Real execution via stream
                final_response = ""
                collected_sources: list[dict] = []
                collected_images: list[dict] = []
                async for chunk in execution_manager.execute_stream(
                    user_id=user_id,
                    user_message=chat_message,
                    chat_history=history_dicts,
                    style_modifier=style_modifier,
                    polish_english_only=polish_english_only,
                    file_ids=attached_file_ids,
                    user_location=user_location,
                    user_timezone=user_timezone,
                    conversation_id=conversation_id,
                ):
                    # Fix P0: Cancel polling actually checks the redis flag
                    if await r.get(cancel_key):
                        logger.info("run_cancelled_by_user", request_id=request_id)
                        await _xadd_bounded(r, stream_key, {
                            "event_type": "run.cancelled", 
                            "payload": json.dumps({}), 
                            "request_id": request_id
                        })
                        return # Exit the task early
                        
                    event_type_val = "token"
                    text_delta = chunk
                    try:
                        parsed = json.loads(chunk)
                        if isinstance(parsed, dict) and "type" in parsed and "content" in parsed:
                            event_type_val = parsed["type"]
                            text_delta = parsed["content"]
                    except (json.JSONDecodeError, TypeError):
                        pass

                    if event_type_val == "token" and text_delta:
                        final_response += text_delta
                        await _xadd_bounded(r, stream_key, {
                            "event_type": "message.chunk",
                            "payload": json.dumps({"delta": text_delta}),
                            "request_id": request_id
                        })
                    elif event_type_val == "progress" and text_delta:
                        await _xadd_bounded(r, stream_key, {
                            "event_type": "agent.progress",
                            "payload": json.dumps({"status": text_delta}),
                            "request_id": request_id
                        })
                    elif event_type_val == "sources" and text_delta:
                        try:
                            sites_payload = json.loads(text_delta) if isinstance(text_delta, str) else text_delta
                            if isinstance(sites_payload, list) and sites_payload:
                                seen_urls = {s.get("url") for s in collected_sources if isinstance(s, dict)}
                                for site in sites_payload:
                                    if isinstance(site, dict) and site.get("url") and site["url"] not in seen_urls:
                                        seen_urls.add(site["url"])
                                        collected_sources.append(site)
                                await _xadd_bounded(r, stream_key, {
                                    "event_type": "sources",
                                    "payload": json.dumps({"sites": sites_payload}),
                                    "request_id": request_id
                                })
                        except Exception:
                            pass
                    elif event_type_val == "images" and text_delta:
                        try:
                            imgs_payload = json.loads(text_delta) if isinstance(text_delta, str) else text_delta
                            if isinstance(imgs_payload, list) and imgs_payload:
                                seen_img_urls = {i.get("imageUrl") for i in collected_images if isinstance(i, dict)}
                                for img in imgs_payload:
                                    if isinstance(img, dict) and img.get("imageUrl") and img["imageUrl"] not in seen_img_urls:
                                        seen_img_urls.add(img["imageUrl"])
                                        collected_images.append(img)
                                await _xadd_bounded(r, stream_key, {
                                    "event_type": "images",
                                    "payload": json.dumps({"images": collected_images}),
                                    "request_id": request_id
                                })
                        except Exception:
                            pass
                    elif event_type_val == "error":
                        raise RuntimeError(text_delta or "LLM generation failed")
                
                # Save assistant message — only if we actually got a response.
                # If execute_stream raised (prepare_turn_failed, llm_stream_failed),
                # final_response is empty and we must NOT write a blank/error row to the DB.
                turn_latency_ms = round((time.monotonic() - turn_start) * 1000.0, 2)
                usage_stats = llm_usage_var.get() or {}
                prompt_toks = int(usage_stats.get("prompt_tokens") or 0)
                comp_toks = int(usage_stats.get("completion_tokens") or 0)

                if final_response.strip():
                    from backend.security.scanner import SecretScanner
                    from backend.lystra.generation.output_sanitizer import sanitize_output_text
                    final_response = sanitize_output_text(SecretScanner.sanitize(final_response))
                    persisted_blocks = []
                    if collected_images:
                        persisted_blocks.append({"type": "images", "data": {"items": collected_images}})
                    if collected_sources:
                        persisted_blocks.append({"type": "sources", "data": {"items": collected_sources}})
                    asst_msg = MessageCreate(
                        role="assistant",
                        content=final_response,
                        conversation_id=uuid.UUID(conversation_id),
                        user_id=uuid.UUID(user_id),
                        request_id=request_id,
                        model_used=settings.OLLAMA_CHAT_MODEL,
                        tokens_prompt=prompt_toks or None,
                        tokens_completion=comp_toks or None,
                        duration_ms=int(turn_latency_ms),
                        blocks=persisted_blocks,
                    )
                    from sqlalchemy.exc import IntegrityError
                    try:
                        await crud_message.create(db, obj_in=asst_msg)
                        await db.commit()
                    except IntegrityError:
                        await db.rollback()
                        logger.info("task_idempotency_conflict", request_id=request_id)
                        return

                    try:
                        await metrics.record_request(
                            intent="chat",
                            status="success",
                            duration_ms=turn_latency_ms,
                            session=db,
                        )
                        if prompt_toks or comp_toks:
                            await metrics.record_llm_call(
                                model=settings.OLLAMA_CHAT_MODEL,
                                prompt_tokens=prompt_toks,
                                completion_tokens=comp_toks,
                                session=db,
                            )
                    except Exception as metric_err:
                        logger.warning("metrics_persist_failed", error=str(metric_err))

                    logger.info(
                        "chat_turn_observability",
                        user_id=user_id,
                        conversation_id=conversation_id,
                        request_id=request_id,
                        latency_ms=turn_latency_ms,
                        prompt_tokens=prompt_toks,
                        completion_tokens=comp_toks,
                        model=settings.OLLAMA_CHAT_MODEL,
                    )
                
                # Only emit completion events if we actually produced content.
                # If execution failed (exception raised inside execute_stream), 
                # the except block below emits run.failed instead.
                if final_response.strip():
                    await _xadd_bounded(r, stream_key, {
                        "event_type": "message.completed",
                        "payload": json.dumps({"content": final_response}),
                        "request_id": request_id
                    })
                    await _xadd_bounded(r, stream_key, {
                        "event_type": "run.completed",
                        "payload": json.dumps({}),
                        "request_id": request_id
                    })

                # Organic post-turn memory extraction (runs after run.completed so user gets zero latency penalty)
                if not polish_english_only and chat_message.strip():
                    await execution_manager.learn_from_turn(user_id, chat_message, history_dicts)

                # Fix P1: Engine is disposed in finally AFTER awaiting background tasks
                pending = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
                if pending:
                    logger.info("awaiting_background_tasks", count=len(pending))
                    await asyncio.gather(*pending, return_exceptions=True)
                
    except Exception as e:
        # Fix P1: Task failures swallowed, Internal exception leaked
        logger.exception("chat_task_failed", conversation_id=conversation_id, request_id=request_id)
        try:
            await _xadd_bounded(r, stream_key, {
                "event_type": "run.failed",
                "payload": json.dumps({"error": "Internal server error"}),
                "request_id": request_id
            })
        except Exception:
            logger.warning("run_failed_emit_error", conversation_id=conversation_id, request_id=request_id)
        raise # Let Celery see the failure, trigger retry/alerting
    finally:
        user_id_var.reset(token_user)
        request_id_var.reset(token_req)
        conversation_id_var.reset(token_conv)
        try:
            if 'execution_manager' in locals():
                await execution_manager.shutdown()
        except Exception as cleanup_err:
            logger.warning("execution_manager_shutdown_failed", exc_info=True)
            
        try:
            if 'local_engine' in locals():
                await local_engine.dispose()
        except Exception as cleanup_err:
            # Fix P3: Bare except in cleanup
            logger.warning("engine_dispose_failed", exc_info=True)
        await r.aclose()

@celery_app.task(bind=True, max_retries=3)
def execute_agent_task(self, task_id: str, user_id: str):
    # Fix P0
    raise NotImplementedError("execute_agent_task not yet implemented")



@celery_app.task(bind=True, max_retries=3, queue="document_processing", **_FILE_TASK_LIMITS)
def process_file_upload(self, file_id: str):
    import asyncio
    asyncio.run(_process_file_upload_async(file_id))

async def _process_file_upload_async(file_id: str):
    import uuid
    import os
    import tempfile
    import shutil
    from backend.storage.s3_client import S3Client
    from backend.lystra.files.security import FileSecurityValidator
    from backend.lystra.files.parsers import DocumentParser
    from backend.lystra.files.chunker import TextChunker
    from backend.llm.gateway import LLMGateway
    from backend.llm.ollama_provider import OllamaProvider
    from backend.db.models.file import File, FileChunk
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
    from sqlalchemy import pool, update, select
    from backend.config import get_settings
    import structlog
    
    logger = structlog.get_logger(__name__)
    settings = get_settings()
    local_engine = create_async_engine(settings.DATABASE_URL, pool_pre_ping=True, poolclass=pool.NullPool)
    LocalSession = async_sessionmaker(local_engine, class_=AsyncSession, expire_on_commit=False)

    s3 = S3Client()
    llm = LLMGateway(OllamaProvider())
    
    # Phase 38 & 39: Secure Temporary Workspace
    workspace_dir = tempfile.mkdtemp(prefix=f"lystra_file_{file_id}_")
    temp_file_path = os.path.join(workspace_dir, "downloaded_file.tmp")
    
    async def set_state(db, state: str, error: str = None):
        err_msg = str(error) if error else None
        await db.execute(update(File).where(File.id == uuid.UUID(file_id)).values(status=state, error=err_msg))
        await db.commit()

    async with LocalSession() as db:
        try:
            stmt = select(File).where(File.id == uuid.UUID(file_id))
            result = await db.execute(stmt)
            db_file = result.scalar_one_or_none()
            
            if not db_file:
                logger.error("file_not_found_in_db", file_id=file_id)
                return
                
            s3_key = db_file.storage_key.replace(f"s3://{settings.AWS_S3_BUCKET}/", "")
            original_filename = db_file.filename

            # 1. Download to Temp Storage (Phase 38: Large File Streaming avoidance of RAM limits)
            # Assuming s3.download_file_to_path exists, or we just stream it.
            # For now we use the existing download_file but write it to disk.
            file_bytes = await s3.download_file(s3_key)
            with open(temp_file_path, "wb") as f:
                f.write(file_bytes)

            # Phase 37: Processing States (VALIDATING)
            await set_state(db, "validating")
            is_valid, category, error_msg = FileSecurityValidator.validate_file_bytes(file_bytes, original_filename)
            if not is_valid:
                await set_state(db, "failed", error_msg)
                return

            # Phase 37: Processing States (PROCESSING)
            await set_state(db, "processing")
            text = DocumentParser.parse(file_bytes, category, original_filename)
            chunks = TextChunker.chunk_text(text)
            
            # Phase 37: Processing States (INDEXING)
            await set_state(db, "indexing")
            for i, chunk_text in enumerate(chunks):
                try:
                    emb = await llm.embed(chunk_text)
                    db_chunk = FileChunk(
                        file_id=uuid.UUID(file_id),
                        content=chunk_text,
                        chunk_index=i,
                        embedding=emb
                    )
                    db.add(db_chunk)
                except Exception as chunk_err:
                    await db.rollback()
                    logger.warning("file_chunk_index_failed", file_id=file_id, chunk_index=i, error=str(chunk_err))
                    raise
            await db.commit() # Flush chunks

            # 6. S3 Promotion & READY
            new_s3_key = s3_key.replace("uploads/", "processed/")
            await s3.move_file(s3_key, new_s3_key)
            new_storage_url = f"s3://{settings.AWS_S3_BUCKET}/{new_s3_key}"

            await db.execute(
                update(File)
                .where(File.id == uuid.UUID(file_id))
                .values(status="ready", storage_key=new_storage_url)
            )
            await db.commit()

        except Exception as e:
            await db.rollback()
            logger.exception("process_document_failed", file_id=file_id, error=str(e))
            # Phase 37: Provide useful failure without stack trace
            safe_error = "Processing failed during data extraction." if "struct" in str(e) else str(e)
            await set_state(db, "failed", safe_error)
        finally:
            # Phase 39: Secure Cleanup
            try:
                provider = getattr(llm, "provider", None)
                if provider is not None and hasattr(provider, "aclose"):
                    await provider.aclose()
            except Exception as cleanup_err:
                logger.warning("file_worker_llm_close_failed", error=str(cleanup_err))
            try:
                shutil.rmtree(workspace_dir, ignore_errors=True)
            except Exception as cleanup_err:
                logger.error("workspace_cleanup_failed", error=str(cleanup_err))
            await local_engine.dispose()


@celery_app.task(bind=True, max_retries=2, queue="scheduled")
def cleanup_expired_memories_task(self):
    """Mark expired temporary memories and stale low-confidence candidates as expired."""
    import asyncio
    return asyncio.run(_cleanup_expired_memories_async())


async def _cleanup_expired_memories_async() -> dict:
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import and_, or_, pool, update
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    from backend.config import get_settings
    from backend.db.models.memory import Memory

    settings = get_settings()
    local_engine = create_async_engine(settings.DATABASE_URL, pool_pre_ping=True, poolclass=pool.NullPool)
    LocalSession = async_sessionmaker(local_engine, class_=AsyncSession, expire_on_commit=False)
    now = datetime.now(timezone.utc)
    stale_cutoff = now - timedelta(days=30)
    try:
        async with LocalSession() as db:
            res = await db.execute(
                update(Memory)
                .where(
                    Memory.status.in_(["active", "validated", "updated", "candidate"]),
                    or_(
                        and_(Memory.expires_at.is_not(None), Memory.expires_at <= now),
                        and_(
                            Memory.status == "candidate",
                            Memory.confidence < 0.6,
                            Memory.updated_at <= stale_cutoff,
                        ),
                    ),
                )
                .values(status="expired", updated_at=now)
            )
            expired_count = int(res.rowcount or 0)
            await db.commit()
        logger.info("expired_memories_cleaned", expired_count=expired_count)
        return {"expired_count": expired_count}
    finally:
        await local_engine.dispose()
