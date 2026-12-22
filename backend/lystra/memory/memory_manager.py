import uuid
import asyncio
import structlog
from typing import List, Optional
from datetime import datetime, timezone
from contextlib import asynccontextmanager
from sqlalchemy import select, or_
from backend.db.session import get_session_factory

from .schemas import MemoryObject, MemoryType, MemoryStatus, MemorySource
from .memory_extractor import MemoryExtractor
from .memory_updater import MemoryUpdater
from .memory_retriever import MemoryRetriever
from .memory_formatter import MemoryFormatter

from backend.config import get_settings
from backend.lystra.memory.encryption import MemoryEncryption
from backend.crud.memory import memory as crud_memory
from backend.db.models.memory import Memory

logger = structlog.get_logger(__name__)

class DBMemoryStorage:
    """
    Database storage backed by the active session factory (loop-local override
    inside Celery workers, or the shared application AsyncSessionLocal).
    """

    def __init__(self):
        self.encryption = MemoryEncryption()

    async def dispose(self):
        """No-op when using the shared application engine (closed during app shutdown)."""
        return None

    @asynccontextmanager
    async def _session(self):
        async with get_session_factory()() as session:
            yield session

    def _map_db_to_objects(self, mems: List[Memory]) -> List[MemoryObject]:
        LEGACY_TYPE_MAP = {
            "statement":    MemoryType.CONTEXT.value,
            "fact":         MemoryType.CONTEXT.value,
            "task":         MemoryType.RECURRING_TASK.value,
            "emotion":      MemoryType.CONTEXT.value,
            "constraint":   MemoryType.PREFERENCE.value,
            "decision":     MemoryType.CONTEXT.value,
            "communication": MemoryType.COMMUNICATION.value,
        }

        objs = []
        for m in mems:
            try:
                raw_type = m.memory_type or ""
                remapped_type = LEGACY_TYPE_MAP.get(raw_type, raw_type)
                mem_type = MemoryType(remapped_type) if remapped_type else MemoryType.PREFERENCE
                
                # RAG: Safely transfer the embedding vector if it exists
                # In newer async pgvector, it might be an ndarray or list, converting to list
                emb = m.embedding.tolist() if hasattr(m.embedding, "tolist") else m.embedding
                
                try:
                    mem_status = MemoryStatus(m.status) if m.status else MemoryStatus.ACTIVE
                except ValueError:
                    mem_status = MemoryStatus.ACTIVE

                try:
                    mem_source = MemorySource(m.source) if m.source else MemorySource.EXPLICIT
                except ValueError:
                    mem_source = MemorySource.EXPLICIT

                decrypted_value = self.encryption.decrypt(m.content)

                obj = MemoryObject(
                    id=str(m.id),
                    user_id=str(m.user_id),
                    type=mem_type,
                    key=m.canonical_key or (decrypted_value[:50] if decrypted_value else ""),
                    value=decrypted_value,
                    confidence=m.confidence,
                    importance=m.importance,
                    source=mem_source,
                    status=mem_status,
                    metadata=dict(m.metadata_ or {}),
                    expires_at=m.expires_at,
                    created_at=m.created_at or datetime.now(timezone.utc),
                    updated_at=m.updated_at or datetime.now(timezone.utc),
                    last_used_at=m.last_used_at,
                    embedding=emb
                )
                objs.append(obj)
            except Exception as e:
                logger.warning("memory_conversion_failed", memory_id=str(m.id), error=str(e))
        return objs

    async def search_by_embedding(self, user_id: str, embedding: list[float], limit: int = 20, threshold: float = 0.55):
        async with self._session() as db:
            mems = await crud_memory.search_by_embedding(
                db, 
                user_id=uuid.UUID(str(user_id)), 
                query_embedding=embedding, 
                limit=limit, 
                threshold=threshold
            )
            return self._map_db_to_objects(mems)

    async def has_active_memories(self, user_id) -> bool:
        """Lightweight existence check without fetching or decrypting all rows."""
        async with self._session() as db:
            now = datetime.now(timezone.utc)
            stmt = (
                select(Memory.id)
                .where(
                    Memory.user_id == uuid.UUID(str(user_id)),
                    Memory.status.in_(["active", "validated", "updated"]),
                    or_(Memory.expires_at.is_(None), Memory.expires_at > now),
                )
                .limit(1)
            )
            return (await db.execute(stmt)).scalar_one_or_none() is not None

    async def fetch_active_memories(self, user_id):
        async with self._session() as db:
            now = datetime.now(timezone.utc)
            stmt = select(Memory).where(
                Memory.user_id == uuid.UUID(str(user_id)),
                Memory.status.in_(["active", "validated", "updated"]),
                or_(Memory.expires_at.is_(None), Memory.expires_at > now)
            )
            result = await db.execute(stmt)
            mems = result.scalars().all()
            return self._map_db_to_objects(mems)

    async def fetch_core_memories(self, user_id, min_importance: float = 0.75, limit: int = 6):
        """Fetch only the top core high-importance active memories without loading/decrypting the full table."""
        async with self._session() as db:
            now = datetime.now(timezone.utc)
            stmt = (
                select(Memory)
                .where(
                    Memory.user_id == uuid.UUID(str(user_id)),
                    Memory.status.in_(["active", "validated", "updated"]),
                    Memory.importance >= min_importance,
                    or_(Memory.expires_at.is_(None), Memory.expires_at > now),
                )
                .order_by((Memory.importance * Memory.confidence).desc())
                .limit(limit)
            )
            result = await db.execute(stmt)
            mems = result.scalars().all()
            return self._map_db_to_objects(mems)

    async def _audit(self, db, user_id, action, memory_id=None, details=None):
        """Phase 39: Audit Logging"""
        from backend.db.models.audit_log import AuditLog
        try:
            log = AuditLog(
                user_id=uuid.UUID(str(user_id)),
                action=action,
                resource_type="memory",
                resource_id=str(memory_id) if memory_id else None,
                # Fix #7: Dynamic details parameter
                details=details or {"status": "success"} 
            )
            db.add(log)
        except Exception as e:
            # Fix #7: Do not silently swallow audit failures
            logger.error("audit_log_failed", user_id=str(user_id), action=action, error=str(e))

    async def update_memory(self, memory: MemoryObject):
        # Fix #1: Actually UPDATE the memory instead of creating a duplicate
        if not memory.id:
            logger.error("update_memory_called_without_id", user_id=str(memory.user_id))
            return
        plain_val = str(memory.value)[:10000]
        if MemoryExtractor._contains_pii(plain_val):
            logger.warning("memory_write_blocked_pii", action="update", user_id=str(memory.user_id), memory_id=str(memory.id))
            raise ValueError("Memory content rejected: contains sensitive personal data or credentials.")
            
        async with self._session() as db:
            content_str = self.encryption.encrypt(plain_val) # Length cap and encryption
            status_val = memory.status.value if hasattr(memory.status, "value") else memory.status
            update_data = {
                "content": content_str,
                "importance": memory.importance,
                "confidence": memory.confidence,
                "status": status_val,
                "canonical_key": memory.key,
                "memory_type": memory.type.value if hasattr(memory.type, "value") else memory.type,
                "source": memory.source.value if hasattr(memory.source, "value") else str(memory.source),
                "metadata_": memory.metadata if isinstance(memory.metadata, dict) else {},
                "expires_at": memory.expires_at,
            }
            if memory.embedding is not None:
                update_data["embedding"] = memory.embedding
            await crud_memory.update_memory_row(
                db, uuid.UUID(str(memory.id)), update_data, user_id=uuid.UUID(str(memory.user_id))
            )
            await self._audit(db, memory.user_id, "memory_updated", memory.id)
            await db.commit()
            
    async def deactivate_memory(self, memory: MemoryObject):
        # Fix #2: Actually deactivate the memory in DB
        if not memory.id:
            logger.warning("deactivate_memory_called_without_id", user_id=str(memory.user_id))
            return
            
        async with self._session() as db:
            await crud_memory.update_status(
                db,
                uuid.UUID(str(memory.id)),
                MemoryStatus.DELETED.value,
                user_id=uuid.UUID(str(memory.user_id)),
            )
            await self._audit(db, memory.user_id, "memory_deleted", memory.id)
            await db.commit()

    async def add_memory(self, memory: MemoryObject):
        plain_val = str(memory.value)[:10000]
        if MemoryExtractor._contains_pii(plain_val):
            logger.warning("memory_write_blocked_pii", action="add", user_id=str(memory.user_id))
            raise ValueError("Memory content rejected: contains sensitive personal data or credentials.")
        content_str = self.encryption.encrypt(plain_val) # Standardize encryption in DBMemoryStorage
        async with self._session() as db:
            from backend.schemas.memory import MemoryCreate
            obj_in = MemoryCreate(
                user_id=uuid.UUID(str(memory.user_id)),
                memory_type=memory.type.value if hasattr(memory.type, "value") else memory.type,
                content=content_str,
                importance=memory.importance,
                confidence=memory.confidence,
                source=memory.source.value if hasattr(memory.source, "value") else str(memory.source),
                status=memory.status.value if hasattr(memory.status, "value") else str(memory.status),
                canonical_key=memory.key,
                expires_at=memory.expires_at,
                metadata_=memory.metadata if isinstance(memory.metadata, dict) else {},
                embedding=memory.embedding
            )
            mem = await crud_memory.create(db, obj_in=obj_in)
            await self._audit(db, memory.user_id, "memory_created", mem.id)
            await db.commit()
            
    async def find_similar_memory(self, user_id: str, embedding: list[float], threshold: float = 0.85) -> Optional[MemoryObject]:
        """Find an existing active memory whose cosine similarity exceeds threshold."""
        if not embedding:
            return None
        async with self._session() as db:
            match = await crud_memory.find_most_similar_by_embedding(
                db, user_id=uuid.UUID(str(user_id)), query_embedding=embedding
            )
            if not match:
                return None
            mem, similarity = match
            if similarity >= threshold:
                objs = self._map_db_to_objects([mem])
                return objs[0] if objs else None
            return None

    async def touch_last_used(self, memory_ids: List[str]):
        # Fix #4: Batch last_used_at updates
        if not memory_ids:
            return
        async with self._session() as db:
            now = datetime.now(timezone.utc)
            uuids = [uuid.UUID(m_id) for m_id in memory_ids]
            await crud_memory.touch_last_used(db, uuids, now)
            await db.commit()

    async def bulk_supersede_memories(self, user_id: str, memory_ids: List[str]):
        """Mark multiple consolidated memories as superseded in a single DB transaction."""
        if not memory_ids:
            return
        from sqlalchemy import update as sa_update
        uuids = [uuid.UUID(str(m_id)) for m_id in memory_ids if m_id]
        if not uuids:
            return
        async with self._session() as db:
            now = datetime.now(timezone.utc)
            await db.execute(
                sa_update(Memory)
                .where(Memory.user_id == uuid.UUID(str(user_id)), Memory.id.in_(uuids))
                .values(status=MemoryStatus.SUPERSEDED.value, updated_at=now)
            )
            await self._audit(db, user_id, "memories_consolidated_superseded", details={"count": len(uuids)})
            await db.commit()


class MemoryManager:
    """
    Central orchestrator for the Lystra Memory Subsystem.
    Hooks into the ExecutionManager.
    """
    def __init__(self, llm_gateway):
        self.extractor = MemoryExtractor(llm_gateway)
        self.updater = MemoryUpdater()
        self.storage = DBMemoryStorage()
        self.retriever = MemoryRetriever(llm_gateway, self.storage)
        self.formatter = MemoryFormatter()
        self.encryption = MemoryEncryption()
        from backend.lystra.evaluation.telemetry_logger import TelemetryPipeline
        self.telemetry = TelemetryPipeline(llm_gateway)

    async def process_user_message(self, user_id: str, message: str, context_history: List[str], intent: str = "conversation", understanding=None):
        """
        Phase 1-9 & 20-30: Analyzes incoming messages, explicit feedback, and implicit signals to build memory.
        """
        telemetry_tasks: List[asyncio.Task] = []
        # Phases 28, 29, 30: User Feedback & Learning
        if understanding:
            if getattr(understanding, "explicit_feedback", None):
                for fb in understanding.explicit_feedback:
                    telemetry_tasks.append(
                        asyncio.create_task(self.telemetry.classify_and_log_feedback(user_id, fb, "explicit"))
                    )
            if getattr(understanding, "implicit_feedback", None):
                for fb in understanding.implicit_feedback:
                    telemetry_tasks.append(
                        asyncio.create_task(self.telemetry.classify_and_log_feedback(user_id, fb, "implicit"))
                    )

        try:
            await self._process_user_message_body(user_id, message, context_history, intent, understanding)
        finally:
            if telemetry_tasks:
                await asyncio.gather(*telemetry_tasks, return_exceptions=True)

    async def _process_user_message_body(self, user_id: str, message: str, context_history: List[str], intent: str = "conversation", understanding=None):
        if understanding:
            existing_memories_fallback = None
            
            async def get_memories():
                nonlocal existing_memories_fallback
                if existing_memories_fallback is None:
                    try:
                        emb = await self.extractor.llm.embed(message)
                        existing_memories_fallback = await self.storage.search_by_embedding(user_id, emb, limit=20)
                    except Exception:
                        existing_memories_fallback = await self.storage.fetch_active_memories(user_id)
                return existing_memories_fallback

            if getattr(understanding, "explicit_feedback", None):
                for feedback in understanding.explicit_feedback:
                    candidate = MemoryObject(
                        user_id=user_id, type=MemoryType.PREFERENCE, key="explicit_feedback",
                        value=feedback, status=MemoryStatus.ACTIVE, confidence=0.9, importance=0.8,
                        source=MemorySource.EXPLICIT
                    )
                    try:
                        candidate.embedding = await self.extractor.llm.embed(str(candidate.value))
                    except Exception:
                        pass
                    
                    mems = await get_memories()
                    conflict = await self.updater.find_semantic_conflict(candidate, mems, self.extractor.llm)
                    try:
                        if conflict:
                            resolved = self.updater.resolve_conflict(conflict, candidate)
                            if not resolved.id: resolved.id = conflict.id
                            await self.storage.update_memory(resolved)
                        else:
                            await self.storage.add_memory(candidate)
                    except ValueError as pii_err:
                        logger.warning("explicit_feedback_memory_blocked", user_id=user_id, reason=str(pii_err))
                        
            if getattr(understanding, "implicit_feedback", None):
                for feedback in understanding.implicit_feedback:
                    candidate = MemoryObject(
                        user_id=user_id, type=MemoryType.PREFERENCE, key="implicit_feedback",
                        value=feedback, status=MemoryStatus.CANDIDATE, confidence=0.4, importance=0.5,
                        source=MemorySource.INFERRED
                    )
                    try:
                        candidate.embedding = await self.extractor.llm.embed(str(candidate.value))
                    except Exception:
                        pass
                        
                    mems = await get_memories()
                    conflict = await self.updater.find_semantic_conflict(candidate, mems, self.extractor.llm)
                    try:
                        if conflict:
                            resolved = self.updater.resolve_conflict(conflict, candidate)
                            if not resolved.id: resolved.id = conflict.id
                            await self.storage.update_memory(resolved)
                        else:
                            await self.storage.add_memory(candidate)
                    except ValueError as pii_err:
                        logger.warning("implicit_feedback_memory_blocked", user_id=user_id, reason=str(pii_err))

        # Skip greetings, farewells, acknowledgments, and self-recall questions
        if intent in ["greeting", "farewell", "acknowledgment"]:
            return
        if understanding is not None:
            intent_obj = getattr(understanding, "intent", None)
            sec = str(getattr(intent_obj, "secondary", "") or "").lower()
            if sec in {"greeting", "farewell", "acknowledgment"}:
                return
        if self.retriever._is_recall_self_query(message):
            return

        # Fetch existing active memories so qwen3:4b can ADD, UPDATE, or DELETE cleanly
        existing_objs = await self.storage.fetch_active_memories(user_id)
        existing_by_id = {str(m.id): m for m in existing_objs if getattr(m, "id", None)}

        # Structured CRUD memory operations (ADD / UPDATE / DELETE) with real types & importance
        ops = await self.extractor.extract_memory_operations(user_id, message, existing_memories=existing_objs)
        if not ops:
            return

        for op in ops:
            action = op.get("action")
            target_id = op.get("target_id")
            fact: Optional[MemoryObject] = op.get("memory")

            if action == "DELETE" and target_id and target_id in existing_by_id:
                target = existing_by_id[target_id]
                await self.storage.deactivate_memory(target)
                logger.info("organic_memory_deleted", user_id=user_id, memory_id=target.id)
                continue

            if fact is None:
                continue

            try:
                fact.embedding = await self.extractor.llm.embed(str(fact.value))
            except Exception as e:
                logger.warning("memory_embedding_failed", error=str(e))
                fact.embedding = None

            if action == "UPDATE" and target_id and target_id in existing_by_id:
                target = existing_by_id[target_id]
                old_norm = str(target.value or "").strip().lower().rstrip(".")
                new_norm = str(fact.value or "").strip().lower().rstrip(".")
                if old_norm == new_norm and target.type == fact.type:
                    continue
                history = list(target.metadata.get("history", [])) if isinstance(target.metadata, dict) else []
                history.append({
                    "previous_len": len(str(target.value)) if target.value is not None else 0,
                    "source": target.source.value if hasattr(target.source, "value") else str(target.source),
                    "confidence": target.confidence,
                    "replaced_at": datetime.now(timezone.utc).isoformat(),
                })
                if not isinstance(target.metadata, dict):
                    target.metadata = {}
                target.metadata["history"] = history[-10:]
                target.value = fact.value
                target.type = fact.type
                target.embedding = fact.embedding
                target.confidence = max(target.confidence, fact.confidence)
                target.importance = fact.importance
                target.expires_at = fact.expires_at
                target.status = MemoryStatus.UPDATED
                target.updated_at = datetime.now(timezone.utc)
                try:
                    await self.storage.update_memory(target)
                    logger.info("organic_memory_updated", user_id=user_id, memory_id=target.id, action="llm_update", type=target.type.value)
                except ValueError as pii_err:
                    logger.warning("organic_memory_update_blocked", user_id=user_id, reason=str(pii_err))
                continue

            # ADD path: deduplicate high-similarity near-duplicates (>= 0.88)
            similar = None
            if fact.embedding:
                try:
                    similar = await self.storage.find_similar_memory(user_id, fact.embedding, threshold=0.88)
                except Exception as e:
                    logger.warning("memory_similarity_check_failed", error=str(e))

            if similar and similar.id:
                old_norm = str(similar.value or "").strip().lower().rstrip(".")
                new_norm = str(fact.value or "").strip().lower().rstrip(".")
                if old_norm == new_norm:
                    continue
                similar.value = fact.value
                similar.type = fact.type
                similar.embedding = fact.embedding
                similar.confidence = max(similar.confidence, fact.confidence)
                similar.importance = max(similar.importance, fact.importance)
                similar.status = MemoryStatus.UPDATED
                similar.expires_at = fact.expires_at
                similar.updated_at = datetime.now(timezone.utc)
                try:
                    await self.storage.update_memory(similar)
                    logger.info("organic_memory_updated", user_id=user_id, memory_id=similar.id, action="dedup_update", type=similar.type.value)
                except ValueError as pii_err:
                    logger.warning("organic_memory_dedup_blocked", user_id=user_id, reason=str(pii_err))
            else:
                try:
                    await self.storage.add_memory(fact)
                    logger.info("organic_memory_saved", user_id=user_id, type=fact.type.value, importance=fact.importance, fact_len=len(str(fact.value)))
                except ValueError as pii_err:
                    logger.warning("organic_memory_add_blocked", user_id=user_id, reason=str(pii_err))

    async def get_contextual_prompt_injection(
        self,
        user_id: str,
        current_request: str,
        understanding=None,
        verified_name: str = "",
        needs_memory: bool = False,
    ) -> str:
        """
        Phase 10-12: Retrieves relevant memories and formats them for natural personalization.

        verified_name: if set (from DB account record), keeps IDENTITY memories and explicitly
        stated preferred names (IDENTITY_NAME); only deduplicates non-explicit IDENTITY_NAME
        entries that exactly match verified_name.
        """
        relevant_memories = await self.retriever.retrieve_useful_context(
            user_id,
            current_request,
            understanding,
            needs_memory=needs_memory,
        )

        if verified_name:
            # Preserve IDENTITY facts (role, city, etc.) and explicitly stated preferred names;
            # only drop non-explicit IDENTITY_NAME entries that merely repeat the verified DB name.
            norm_verified = verified_name.strip().lower()
            kept_memories = []
            suppressed = 0
            for m in relevant_memories:
                if (
                    m.type == MemoryType.IDENTITY_NAME
                    and m.source != MemorySource.EXPLICIT
                    and str(getattr(m, "value", "") or "").strip().lower() == norm_verified
                ):
                    suppressed += 1
                    continue
                kept_memories.append(m)
            relevant_memories = kept_memories
            if suppressed:
                logger.debug(
                    "identity_memories_suppressed",
                    user_id=user_id,
                    reason="duplicate_of_verified_db_name",
                    suppressed_count=suppressed,
                )

        return self.formatter.format_memories_for_prompt(relevant_memories)
