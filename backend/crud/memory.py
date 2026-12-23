from typing import List, Optional
from uuid import UUID
from datetime import datetime, timezone
from sqlalchemy import select, or_
from sqlalchemy.ext.asyncio import AsyncSession
from .base import CRUDBase
from backend.db.models.memory import Memory
from backend.schemas.memory import MemoryCreate, MemoryUpdate

class CRUDMemory(CRUDBase[Memory, MemoryCreate, MemoryUpdate]):
    async def get_user_memories(
        self,
        db: AsyncSession,
        user_id: UUID,
        memory_type: str = None,
        skip: int = 0,
        limit: int = 100,
        include_inactive: bool = False,
    ) -> List[Memory]:
        query = select(Memory).filter(Memory.user_id == user_id)
        if not include_inactive:
            query = query.filter(Memory.status.in_(["active", "validated", "updated"]))
        if memory_type:
            query = query.filter(Memory.memory_type == memory_type)
        result = await db.execute(query.order_by(Memory.importance.desc()).offset(skip).limit(limit))
        return list(result.scalars().all())

    async def search_by_embedding(self, db: AsyncSession, user_id: UUID, query_embedding: list[float], limit: int = 5, threshold: float = 0.55) -> List[Memory]:
        """Return active, non-expired memories whose cosine similarity (1 - cosine_distance) >= threshold."""
        now = datetime.now(timezone.utc)
        dist_col = Memory.embedding.cosine_distance(query_embedding)
        query = (
            select(Memory)
            .filter(
                Memory.user_id == user_id,
                Memory.embedding.is_not(None),
                Memory.status.in_(["active", "validated", "updated"]),
                or_(Memory.expires_at.is_(None), Memory.expires_at > now),
                (1.0 - dist_col) >= threshold,
            )
            .order_by(dist_col)
            .limit(limit)
        )
        result = await db.execute(query)
        return list(result.scalars().all())

    async def find_most_similar_by_embedding(
        self,
        db: AsyncSession,
        user_id: UUID,
        query_embedding: list[float],
        memory_type: Optional[str] = None,
        exclude_sources: Optional[list[str]] = None,
    ) -> Optional[tuple[Memory, float]]:
        """Return the closest active, non-expired memory and its cosine similarity (1 - cosine_distance)."""
        now = datetime.now(timezone.utc)
        dist_col = Memory.embedding.cosine_distance(query_embedding).label("distance")
        query = (
            select(Memory, dist_col)
            .filter(
                Memory.user_id == user_id,
                Memory.embedding.is_not(None),
                Memory.status.in_(["active", "validated", "updated"]),
                or_(Memory.expires_at.is_(None), Memory.expires_at > now),
            )
            .order_by(dist_col)
            .limit(1)
        )
        if memory_type:
            query = query.filter(Memory.memory_type == memory_type)
        if exclude_sources:
            query = query.filter(Memory.source.not_in(exclude_sources))
        result = await db.execute(query)
        row = result.first()
        if not row:
            return None
        mem, dist = row
        similarity = max(0.0, 1.0 - float(dist))
        return mem, similarity

    async def update_access(self, db: AsyncSession, memory_id: UUID, user_id: UUID) -> Optional[Memory]:
        mem = await self.get(db, id=memory_id)
        if mem and mem.user_id == user_id:
            mem.updated_at = datetime.now(timezone.utc)
            await db.commit()
            await db.refresh(mem)
            return mem
        return None

    async def update_status(
        self,
        db: AsyncSession,
        memory_id: UUID,
        status: str,
        last_used_at: Optional[datetime] = None,
        user_id: Optional[UUID] = None,
    ) -> None:
        from sqlalchemy import update
        values = {"status": status, "updated_at": datetime.now(timezone.utc)}
        if last_used_at:
            values["last_used_at"] = last_used_at
        stmt = update(Memory).where(Memory.id == memory_id)
        if user_id is not None:
            stmt = stmt.where(Memory.user_id == user_id)
        stmt = stmt.values(**values)
        await db.execute(stmt)

    async def touch_last_used(
        self,
        db: AsyncSession,
        memory_ids: List[UUID],
        ts: datetime,
        user_id: Optional[UUID] = None,
    ) -> None:
        from sqlalchemy import update
        stmt = update(Memory).where(Memory.id.in_(memory_ids))
        if user_id is not None:
            stmt = stmt.where(Memory.user_id == user_id)
        stmt = stmt.values(last_used_at=ts)
        await db.execute(stmt)

    async def update_memory_row(
        self,
        db: AsyncSession,
        memory_id: UUID,
        update_data: dict,
        user_id: Optional[UUID] = None,
    ) -> None:
        from sqlalchemy import update
        if "updated_at" not in update_data:
            update_data["updated_at"] = datetime.now(timezone.utc)
        stmt = update(Memory).where(Memory.id == memory_id)
        if user_id is not None:
            stmt = stmt.where(Memory.user_id == user_id)
        stmt = stmt.values(**update_data)
        await db.execute(stmt)

memory = CRUDMemory(Memory)
