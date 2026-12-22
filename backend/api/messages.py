from backend.api.errors import APIException
from backend.schemas.errors import ErrorCode
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
import uuid
import asyncio
import redis.asyncio as aioredis
import structlog

from backend.auth.dependencies import get_db_session, get_current_user, get_llm_gateway
from backend.db.models.user import User
from backend.db.models.conversation import Conversation
from backend.db.session import AsyncSessionLocal
from backend.llm.gateway import LLMGateway
from backend.schemas.message import ChatRequest, ChatResponse
from backend.config import get_settings
from backend.llm.model_router import ModelRouter

from backend.crud.conversation import conversation as crud_conversation
from backend.crud.message import message as crud_message
from backend.schemas.conversation import ConversationCreate, ConversationUpdate
from backend.schemas.message import MessageCreate
from backend.lystra.context.conversation_state import ConversationState

from backend.api.rate_limit import MultiRateLimit, user_rate_limit, model_usage_limit
from backend.events.replay import stream_events
from backend.events.schemas import CanonicalEvent
from backend.events.outbox import write_outbox_event

logger = structlog.get_logger(__name__)

_redis_pool: aioredis.ConnectionPool | None = None


def _get_redis_client() -> aioredis.Redis:
    global _redis_pool
    if _redis_pool is None:
        settings = get_settings()
        _redis_pool = aioredis.ConnectionPool.from_url(
            settings.REDIS_URL,
            decode_responses=True,
            socket_connect_timeout=2.0,
        )
    return aioredis.Redis(connection_pool=_redis_pool)


router = APIRouter(
    tags=["chat"],
    dependencies=[Depends(MultiRateLimit(user_rate_limit, model_usage_limit))]
)

async def _get_or_create_conversation(db: AsyncSession, current_user: User, conversation_id=None) -> Conversation:
    if conversation_id:
        try:
            conv_uuid = conversation_id if isinstance(conversation_id, uuid.UUID) else uuid.UUID(str(conversation_id))
            conv = await crud_conversation.get(db, id=conv_uuid, user_id=current_user.id)
            if conv:
                return conv
            else:
                # Fix P2: Silent conversation fallback on bad conversation_id
                raise HTTPException(status_code=404, detail="Conversation not found")
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid conversation ID format")

    return await crud_conversation.create(
        db, 
        obj_in=ConversationCreate(
            title="New Chat",
            user_id=current_user.id,
            metadata_={"state": ConversationState().model_dump()}
        )
    )

@router.post("/api/v1/chat/stream")
async def chat_stream(
    request: Request,
    chat_request: ChatRequest,
    llm: LLMGateway = Depends(get_llm_gateway),
    db: AsyncSession = Depends(get_db_session),
    # Fix P1: get_optional_current_user changed to get_current_user since auth is required
    current_user: User = Depends(get_current_user)
):
    try:
        from backend.security.moderation import ContentModerator
        if (chat_request.message or "").strip():
            mod_result = await ContentModerator.check_input(chat_request.message)
            if not mod_result.allowed:
                raise HTTPException(
                    status_code=400,
                    detail=mod_result.reason or "Request blocked by content moderation policy.",
                )

        from backend.api.idempotency import check_idempotency, save_idempotency_result
        idem_result = await check_idempotency(request, db, current_user)
        if idem_result is not None:
            return idem_result
            
        conv = await _get_or_create_conversation(db, current_user, chat_request.conversation_id)
        cid = conv.id
        request_id = request.headers.get("X-Chat-Request-ID") or str(uuid.uuid4())
        
        if conv.title == "New Chat" or not conv.title:
            if (chat_request.message or "").strip():
                raw_title = chat_request.message.strip()
            elif chat_request.attachments:
                raw_title = chat_request.attachments[0].filename
            else:
                raw_title = "Document Analysis"
            truncated = raw_title[:30] + ("..." if len(raw_title) > 30 else "")
            await crud_conversation.update_title(db, id=cid, title=truncated)
        
        last_event_id = request.headers.get("Last-Event-ID")
        
        if not last_event_id:
            # New run
            user_metadata = {}
            if chat_request.attachments:
                user_metadata["attachments"] = [a.model_dump() for a in chat_request.attachments]
            user_msg = MessageCreate(
                role="user",
                content=chat_request.message or "",
                conversation_id=cid,
                user_id=current_user.id,
                metadata_=user_metadata
            )
            await crud_message.create(db, obj_in=user_msg)
            
            # Initial Events in outbox (outbox is for durability of terminal/critical events)
            # Ephemeral streaming chunks will be written directly (fire-and-forget) by the worker.
            ev_start = CanonicalEvent(
                event_type="run.started",
                request_id=request_id,
                conversation_id=cid,
                payload={}
            )
            ev_acc = CanonicalEvent(
                event_type="message.accepted",
                request_id=request_id,
                conversation_id=cid,
                payload={"message": chat_request.message}
            )
            await write_outbox_event(db, ev_start, "conversation", cid)
            await write_outbox_event(db, ev_acc, "conversation", cid)
            
            await db.commit()

            # Queue the actual AI work in Celery.
            from backend.workers.tasks import process_chat_task
            chat_req_dict = chat_request.model_dump(mode="json")
            # Must pass original idempotency key to task if it needs it, but we can save result here
            idempotency_key = request.headers.get("Idempotency-Key")
            chat_req_dict["idempotency_key"] = idempotency_key
            
            try:
                process_chat_task.apply_async(
                    args=[
                        chat_req_dict,
                        str(current_user.id),
                        str(cid),
                        request_id,
                    ],
                    queue="interactive",
                )
                
                # Fix P0: Idempotency is half-baked
                if idempotency_key:
                    # Record that we successfully enqueued this task, so retries don't duplicate work
                    # Streaming Response itself isn't cacheable by JSON idempotency logic, so we save now.
                    await save_idempotency_result(
                        key=idempotency_key,
                        user_id=current_user.id,
                        result={"status": "enqueued", "request_id": request_id, "conversation_id": str(cid)},
                        db=db,
                    )
            except Exception as exc:
                import json
                error_redis = _get_redis_client()
                try:
                    await error_redis.xadd(
                        name=f"stream:conversation:{cid}",
                        fields={
                            "event_type": "run.failed",
                            "payload": json.dumps({"error": "Unable to queue the chat task."}),
                            "request_id": request_id,
                        },
                    )
                finally:
                    await error_redis.aclose()
                logger.exception("chat_worker_unavailable", request_id=request_id)
                raise HTTPException(status_code=503, detail="Chat worker unavailable") from exc

        r = _get_redis_client()
        stream_key = f"stream:conversation:{cid}"

        async def _sse_with_cleanup():
            try:
                async for chunk in stream_events(
                    r,
                    stream_key,
                    last_event_id,
                    request_id=request_id,
                ):
                    yield chunk
            finally:
                await r.aclose()

        return StreamingResponse(
            _sse_with_cleanup(),
            media_type="text/event-stream; charset=utf-8",
            headers={
                "X-Chat-Request-ID": request_id,
                "Cache-Control": "no-cache, no-transform",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )
    except HTTPException:
        raise
    except Exception as e:
        # Fix P1: Internal exception strings leaked to client
        logger.exception("chat_stream_failed", conversation_id=str(chat_request.conversation_id))
        raise HTTPException(status_code=500, detail="Internal server error")

from pydantic import BaseModel, Field

class CancelRequest(BaseModel):
    request_id: str

class MessageContentUpdate(BaseModel):
    content: str = Field(..., min_length=1, max_length=100_000)

@router.patch("/api/v1/messages/{message_id}")
async def update_message_content(
    message_id: str,
    body: MessageContentUpdate,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
):
    """Persist user edits (e.g., edited Canvas drafts) back to the database so future turns see them."""
    try:
        msg_uuid = uuid.UUID(message_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid message ID format")

    msg = await crud_message.get(db, id=msg_uuid, user_id=current_user.id)
    if not msg:
        raise HTTPException(status_code=404, detail="Message not found")

    msg.content = body.content
    await db.commit()
    await db.refresh(msg)
    return {"id": str(msg.id), "content": msg.content}


@router.delete("/api/v1/conversations/{conversation_id}/messages/from/{message_id}")
async def truncate_messages_from(
    conversation_id: str,
    message_id: str,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
):
    """Delete a user message and all subsequent messages in a conversation before re-submitting an edit."""
    from sqlalchemy import delete as sa_delete, or_
    from backend.db.models.message import Message as MessageModel

    try:
        conv_uuid = uuid.UUID(conversation_id)
        msg_uuid = uuid.UUID(message_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid conversation or message ID format")

    conv = await crud_conversation.get(db, id=conv_uuid, user_id=current_user.id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    target = await crud_message.get(db, id=msg_uuid, user_id=current_user.id)
    if not target or target.conversation_id != conv_uuid:
        raise HTTPException(status_code=404, detail="Message not found")

    stmt = (
        sa_delete(MessageModel)
        .where(
            MessageModel.conversation_id == conv_uuid,
            MessageModel.user_id == current_user.id,
            or_(
                MessageModel.id == msg_uuid,
                MessageModel.created_at > target.created_at,
            ),
        )
    )
    res = await db.execute(stmt)
    await db.commit()
    return {"deleted_count": res.rowcount or 0}

@router.post("/api/v1/chat/cancel")
async def cancel_chat_request(
    cancel_req: CancelRequest,
    current_user: User = Depends(get_current_user)
):
    """
    Phase 48: Cancels an ongoing chat request by setting a Redis flag
    that the Celery worker checks periodically.
    """
    try:
        r = _get_redis_client()
        try:
            # Fix P2: Ownership check on /chat/cancel request_id using user_id namespace
            await r.set(f"cancel:request:{current_user.id}:{cancel_req.request_id}", "1", ex=3600)
        finally:
            await r.aclose()
        return {"status": "success", "message": "Cancellation requested."}
    except Exception as e:
        logger.exception("cancel_chat_failed", request_id=cancel_req.request_id)
        raise HTTPException(status_code=500, detail="Internal server error")


