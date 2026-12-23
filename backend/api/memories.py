from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, func, or_
from sqlalchemy.ext.asyncio import AsyncSession
from uuid import UUID
from datetime import datetime, timezone
from typing import List, Optional
from pydantic import BaseModel, Field
import structlog

from backend.auth.dependencies import get_db_session, get_current_user, get_llm_gateway
from backend.db.models.user import User
from backend.db.models.memory import Memory
from backend.db.models.preference import UserPreference
from backend.db.models.audit_log import AuditLog
from backend.crud.memory import memory as crud_memory
from backend.schemas.memory import MemoryResponse, MemoryCreate
from backend.lystra.memory.encryption import MemoryEncryption
from backend.lystra.memory.memory_extractor import MemoryExtractor

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/v1/memory", tags=["memory"])

ALLOWED_MEMORY_TYPES = {
    "identity",
    "identity_name",
    "identity_other",
    "preference",
    "communication_preference",
    "ongoing_project",
    "recurring_task",
    "useful_context",
    "temporary_information",
    "fact",
    "goal",
    "decision",
}
ALLOWED_MEMORY_STATUSES = {
    "candidate",
    "validated",
    "active",
    "updated",
    "superseded",
    "stale",
    "expired",
    "disabled",
    "deleted",
}


async def _log_audit(db: AsyncSession, user_id: UUID, action: str, memory_id: Optional[UUID] = None, details: Optional[dict] = None) -> None:
    try:
        db.add(AuditLog(
            user_id=user_id,
            action=action,
            resource_type="memory",
            resource_id=str(memory_id) if memory_id else None,
            details=details or {"status": "success"},
        ))
    except Exception as e:
        logger.error("memory_audit_log_failed", user_id=str(user_id), action=action, error=str(e))


def _to_decrypted_response(row, enc: MemoryEncryption) -> MemoryResponse:
    """Serialize a Memory ORM row with decrypted content WITHOUT mutating the tracked SQLAlchemy object."""
    resp = MemoryResponse.model_validate(row)
    if resp.content:
        try:
            decrypted = enc.decrypt(resp.content)
        except Exception as e:
            logger.warning("memory_decrypt_failed", memory_id=str(getattr(row, "id", "")), error=str(e))
            decrypted = "[unreadable memory]"
        resp = resp.model_copy(update={"content": decrypted})
    return resp


class MemoryCreateInput(BaseModel):
    content: str = Field(..., min_length=1, max_length=10000)
    memory_type: str = "useful_context"
    importance: float = Field(default=0.5, ge=0.0, le=1.0)
    source: str = "manual"

class MemoryUpdateInput(BaseModel):
    content: Optional[str] = Field(default=None, min_length=1, max_length=10000)
    memory_type: Optional[str] = None
    importance: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    status: Optional[str] = None

class SearchQuery(BaseModel):
    query: str
    limit: int = Field(default=10, ge=1, le=20)

@router.get("", response_model=List[MemoryResponse])
async def list_memories(
    memory_type: Optional[str] = None, 
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session)
):
    """List user memories with decrypted content"""
    enc = MemoryEncryption()
    rows = await crud_memory.get_user_memories(db, user_id=user.id, memory_type=memory_type, skip=skip, limit=limit)
    return [_to_decrypted_response(row, enc) for row in rows]

@router.get("/profile")
async def get_user_profile(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    """Return real active memory summary and saved preference profile for the current user."""
    now = datetime.now(timezone.utc)
    active_count = (
        await db.execute(
            select(func.count(Memory.id)).where(
                Memory.user_id == user.id,
                Memory.status.in_(["active", "validated", "updated"]),
                or_(Memory.expires_at.is_(None), Memory.expires_at > now),
            )
        )
    ).scalar() or 0
    by_type_rows = (
        await db.execute(
            select(Memory.memory_type, func.count(Memory.id))
            .where(
                Memory.user_id == user.id,
                Memory.status.in_(["active", "validated", "updated"]),
                or_(Memory.expires_at.is_(None), Memory.expires_at > now),
            )
            .group_by(Memory.memory_type)
        )
    ).all()
    prefs_rows = (
        await db.execute(
            select(UserPreference).where(UserPreference.user_id == user.id)
        )
    ).scalars().all()
    prefs = {p.preference_key: p.preference_value for p in prefs_rows}
    return {
        "profile": {
            "active_memories_count": active_count,
            "by_type": {str(t): int(c) for t, c in by_type_rows},
            "preferences": prefs,
        }
    }

@router.post("/search", response_model=List[MemoryResponse])
async def search_memories(
    body: SearchQuery,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
    llm=Depends(get_llm_gateway),
):
    """Semantically search the current user's active, non-expired memories."""
    query_text = (body.query or "").strip()
    if not query_text:
        raise HTTPException(status_code=400, detail="Search query cannot be empty")
    try:
        embedding = await llm.embed(query_text)
    except Exception as e:
        logger.warning("memory_search_embed_failed", user_id=str(user.id), error=str(e))
        raise HTTPException(status_code=503, detail="Embedding service temporarily unavailable")
    rows = await crud_memory.search_by_embedding(
        db, user_id=user.id, query_embedding=embedding, limit=body.limit, threshold=0.55
    )
    enc = MemoryEncryption()
    return [_to_decrypted_response(row, enc) for row in rows]

@router.post("", response_model=MemoryResponse)
async def add_memory(
    memory_in: MemoryCreateInput,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
    llm=Depends(get_llm_gateway),
):
    """Manually add an encrypted, embedded memory"""
    plain_content = (memory_in.content or "").strip()[:10000]
    if not plain_content:
        raise HTTPException(status_code=400, detail="Memory content cannot be empty")
    if MemoryExtractor._contains_pii(plain_content):
        raise HTTPException(status_code=400, detail="Memory cannot contain sensitive personal data (email, phone, ID numbers, or API keys).")
    norm_type = (memory_in.memory_type or "").strip().lower()
    if norm_type not in ALLOWED_MEMORY_TYPES:
        raise HTTPException(status_code=400, detail=f"Invalid memory_type: {memory_in.memory_type}")

    embedding = None
    try:
        embedding = await llm.embed(plain_content)
    except Exception as e:
        logger.warning("manual_memory_embed_failed", user_id=str(user.id), error=str(e))

    enc = MemoryEncryption()
    if embedding:
        match = await crud_memory.find_most_similar_by_embedding(
            db,
            user_id=user.id,
            query_embedding=embedding,
            memory_type=norm_type,
        )
        if match and match[1] >= 0.85:
            existing = match[0]
            existing.content = enc.encrypt(plain_content)
            existing.importance = max(0.0, min(1.0, float(memory_in.importance)))
            existing.confidence = 1.0
            existing.source = "manual"
            existing.embedding = embedding
            existing.status = "active"
            existing.updated_at = datetime.now(timezone.utc)
            await _log_audit(db, user.id, "memory_updated", existing.id, {"source": "manual", "deduplicated": True})
            await db.commit()
            await db.refresh(existing)
            return _to_decrypted_response(existing, enc)

    obj_in = MemoryCreate(
        user_id=user.id,
        content=enc.encrypt(plain_content),
        memory_type=norm_type,
        importance=max(0.0, min(1.0, float(memory_in.importance))),
        # This endpoint is the user's manual teach action. Never accept a
        # client-provided source that could disguise or weaken manual entries.
        source="manual",
        confidence=1.0,
        status="active",
        embedding=embedding,
    )
    mem = await crud_memory.create(db, obj_in=obj_in)
    await _log_audit(db, user.id, "memory_created", mem.id, {"memory_type": norm_type})
    await db.commit()
    return _to_decrypted_response(mem, enc)

@router.delete("/all/clear", status_code=204)
async def clear_all_memories(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session)
):
    """Phase 25: Clear all user memories"""
    from sqlalchemy import delete
    res = await db.execute(delete(Memory).where(Memory.user_id == user.id))
    await _log_audit(db, user.id, "memories_cleared", None, {"deleted_count": int(res.rowcount or 0)})
    await db.commit()
    return None

@router.patch("/{id}", response_model=MemoryResponse)
async def update_memory(
    id: UUID,
    memory_in: MemoryUpdateInput,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
    llm=Depends(get_llm_gateway),
):
    """Phase 25: Update memory with consistent encryption, validation, and re-embedding"""
    mem = await crud_memory.get(db, id=id)
    if not mem or mem.user_id != user.id:
        raise HTTPException(status_code=404, detail="Memory not found")

    enc = MemoryEncryption()
    update_data = memory_in.model_dump(exclude_unset=True)
    if "memory_type" in update_data and update_data["memory_type"] is not None:
        norm_type = update_data["memory_type"].strip().lower()
        if norm_type not in ALLOWED_MEMORY_TYPES:
            raise HTTPException(status_code=400, detail=f"Invalid memory_type: {update_data['memory_type']}")
        update_data["memory_type"] = norm_type
    if "status" in update_data and update_data["status"] is not None:
        norm_status = update_data["status"].strip().lower()
        if norm_status not in ALLOWED_MEMORY_STATUSES:
            raise HTTPException(status_code=400, detail=f"Invalid status: {update_data['status']}")
        update_data["status"] = norm_status
    if "content" in update_data and update_data["content"] is not None:
        plain_content = update_data["content"].strip()[:10000]
        if not plain_content:
            raise HTTPException(status_code=400, detail="Memory content cannot be empty")
        if MemoryExtractor._contains_pii(plain_content):
            raise HTTPException(status_code=400, detail="Memory cannot contain sensitive personal data (email, phone, ID numbers, or API keys).")
        update_data["content"] = enc.encrypt(plain_content)
        try:
            update_data["embedding"] = await llm.embed(plain_content)
        except Exception as e:
            logger.warning("manual_memory_reembed_failed", memory_id=str(id), error=str(e))
            update_data["embedding"] = None
    if "importance" in update_data and update_data["importance"] is not None:
        update_data["importance"] = max(0.0, min(1.0, float(update_data["importance"])))

    mem = await crud_memory.update(db, db_obj=mem, obj_in=update_data)
    await _log_audit(db, user.id, "memory_updated", mem.id, {"fields": sorted(update_data.keys())})
    await db.commit()
    return _to_decrypted_response(mem, enc)

@router.post("/{id}/disable", response_model=MemoryResponse)
async def disable_memory(
    id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session)
):
    """Phase 25: Disable memory explicitly without deleting"""
    mem = await crud_memory.get(db, id=id)
    if not mem or mem.user_id != user.id:
        raise HTTPException(status_code=404, detail="Memory not found")

    enc = MemoryEncryption()
    mem = await crud_memory.update(db, db_obj=mem, obj_in={"status": "disabled"})
    await _log_audit(db, user.id, "memory_disabled", mem.id)
    await db.commit()
    return _to_decrypted_response(mem, enc)


@router.delete("/{id}", status_code=204)
async def forget_memory(
    id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session)
):
    """Forget a memory"""
    mem = await crud_memory.get(db, id=id, user_id=user.id)
    if not mem:
        raise HTTPException(status_code=404, detail="Memory not found")
    await crud_memory.delete(db, id=id, user_id=user.id)
    await _log_audit(db, user.id, "memory_deleted", id)
    await db.commit()
    return None
