import uuid
from pathlib import Path
import structlog
from contextlib import asynccontextmanager
from sqlalchemy import select
from backend.db.session import get_session_factory
from backend.db.models.file import File, FileChunk
from backend.llm.gateway import LLMGateway

logger = structlog.get_logger(__name__)

_SUMMARY_WORDS = (
    "summarize", "summary", "overview", "what is this file",
    "explain this", "key points", "action items", "explain simply",
)


class FileRetriever:
    def __init__(self, llm_gateway: LLMGateway):
        self.llm = llm_gateway

    @asynccontextmanager
    async def _db_session(self):
        """Use the loop-local session factory override if set, else shared AsyncSessionLocal."""
        async with get_session_factory()() as db:
            yield db

    async def has_ready_files(self, user_id: str) -> bool:
        """Fast DB check for whether the user has any ready uploaded documents."""
        try:
            async with self._db_session() as db:
                stmt = (
                    select(File.id)
                    .where(File.user_id == uuid.UUID(str(user_id)), File.status == "ready")
                    .limit(1)
                )
                return (await db.execute(stmt)).scalar_one_or_none() is not None
        except Exception as e:
            logger.warning("has_ready_files_check_failed", error=str(e), user_id=user_id)
            return False

    async def get_attached_image_paths(self, user_id: str, file_ids: list[str] | None = None) -> list[str]:
        """Return only ready image paths explicitly attached to this turn."""
        if not file_ids:
            return []
        parsed_file_ids: list[uuid.UUID] = []
        for fid in file_ids:
            try:
                parsed_file_ids.append(uuid.UUID(str(fid)))
            except ValueError:
                continue
        if not parsed_file_ids:
            return []

        try:
            async with self._db_session() as db:
                stmt = (
                    select(File)
                    .where(
                        File.user_id == uuid.UUID(str(user_id)),
                        File.status == "ready",
                        File.id.in_(parsed_file_ids),
                    )
                )
                rows = (await db.execute(stmt)).scalars().all()
                paths: list[str] = []
                for file in rows:
                    if not (file.mime_type or "").lower().startswith("image/"):
                        continue
                    storage_key = str(file.storage_key or "")
                    if not storage_key.startswith("local://"):
                        continue
                    path = Path(storage_key.removeprefix("local://")).resolve()
                    if path.is_file():
                        paths.append(str(path))
                return paths
        except Exception as e:
            logger.warning("attached_image_lookup_failed", error=str(e), user_id=user_id)
            return []

    async def search_files(
        self,
        user_id: str,
        query: str,
        limit: int = 5,
        file_ids: list[str] | None = None,
    ) -> list[dict]:
        """
        Retrieve opening chunks for summary requests or top semantic matches via
        nomic-embed-text + pgvector strictly within the explicitly attached file_ids.
        """
        if not file_ids:
            return []

        parsed_file_ids: list[uuid.UUID] = []
        for fid in file_ids:
            try:
                parsed_file_ids.append(uuid.UUID(str(fid)))
            except ValueError:
                continue
        if not parsed_file_ids:
            return []

        try:
            q_lower = (query or "").lower()
            is_summary = any(w in q_lower for w in _SUMMARY_WORDS)

            async with self._db_session() as db:
                if is_summary:
                    stmt = (
                        select(FileChunk, File.filename)
                        .join(File, FileChunk.file_id == File.id)
                        .where(
                            File.user_id == uuid.UUID(str(user_id)),
                            File.status == "ready",
                            File.id.in_(parsed_file_ids),
                        )
                        .order_by(File.created_at.desc(), FileChunk.chunk_index.asc())
                        .limit(limit)
                    )
                    rows = (await db.execute(stmt)).all()
                    return [
                        {
                            "filename": filename,
                            "content": chunk.content,
                            "chunk_index": chunk.chunk_index,
                            "page": (chunk.metadata_ or {}).get("page", 1),
                            "score": 1.0,
                        }
                        for chunk, filename in rows
                    ]

                query_embedding = await self.llm.embed(query)
                candidate_limit = limit * 3
                distance_col = FileChunk.embedding.cosine_distance(query_embedding).label("distance")
                stmt = (
                    select(FileChunk, File.filename, distance_col)
                    .join(File, FileChunk.file_id == File.id)
                    .where(
                        File.user_id == uuid.UUID(str(user_id)),
                        File.status == "ready",
                        File.id.in_(parsed_file_ids),
                        FileChunk.embedding.is_not(None),
                    )
                    .order_by(distance_col)
                    .limit(candidate_limit)
                )
                rows = (await db.execute(stmt)).all()

                candidates = []
                for chunk, filename, distance in rows:
                    # Preserve actual pgvector cosine similarity (1 - cosine_distance).
                    base_similarity = max(0.0, min(1.0, 1.0 - float(distance))) if distance is not None else 0.0
                    score = base_similarity
                    content_lower = chunk.content.lower()
                    if any(word in content_lower for word in q_lower.split() if len(word) > 4):
                        score += 0.08
                    if "[TABLE]" in chunk.content or "Section:" in chunk.content or "Sheet:" in chunk.content:
                        score += 0.05
                    candidates.append(
                        {
                            "filename": filename,
                            "content": chunk.content,
                            "chunk_index": chunk.chunk_index,
                            "page": (chunk.metadata_ or {}).get("page", 1),
                            "score": round(min(1.0, score), 4),
                        }
                    )

                candidates.sort(key=lambda x: x["score"], reverse=True)
                return candidates[:limit]
        except Exception as e:
            logger.error("file_retrieval_failed", error=str(e), user_id=user_id)
            return []
