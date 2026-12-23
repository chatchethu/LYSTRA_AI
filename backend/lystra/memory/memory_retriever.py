import re
from typing import List
from .schemas import MemoryObject
from .memory_ranker import MemoryRanker

import structlog

logger = structlog.get_logger(__name__)

_RECALL_SELF_PATTERNS = (
    re.compile(r"\bwhat\s+do\s+you\s+know\s+about\s+me\b"),
    re.compile(r"\bwho\s+am\s+i\b"),
    re.compile(r"\bmy\s+profile\b"),
)


class MemoryRetriever:
    """
    Phase 12: Memory Retrieval execution layer with On-Demand Memory Gating.
    """
    def __init__(self, llm_gateway, storage_backend):
        self.llm = llm_gateway
        self.ranker = MemoryRanker(llm_gateway)
        self.storage = storage_backend

    def _is_recall_self_query(self, request: str) -> bool:
        lower = (request or "").strip().lower()
        if not lower:
            return False
        return any(pattern.search(lower) for pattern in _RECALL_SELF_PATTERNS)

    def should_inject_memory(self, request: str, understanding=None, needs_memory: bool = False) -> bool:
        """
        On-Demand Memory Gate. The semantic router owns the general decision;
        this method only preserves the tiny explicit self-recall safety net.
        """
        cleaned = (request or "").strip()
        if not cleaned:
            return False

        if self._is_recall_self_query(cleaned):
            return True

        return bool(needs_memory)

    async def _decide_memory_required(self, request: str, understanding=None, needs_memory: bool = False) -> bool:
        return self.should_inject_memory(request, understanding, needs_memory=needs_memory)

    async def retrieve_useful_context(
        self,
        user_id: str,
        current_request: str,
        understanding=None,
        needs_memory: bool = False,
    ) -> List[MemoryObject]:
        """
        Fetch all stored facts on broad self-queries; otherwise keep the five closest
        facts whose cosine similarity is at least 0.45.
        """
        memory_required = await self._decide_memory_required(
            current_request, understanding, needs_memory=needs_memory
        )
        if not memory_required:
            return []

        limit = 5
        is_recall = self._is_recall_self_query(current_request)
        if is_recall:
            active_memories = await self.storage.fetch_active_memories(user_id)
            if not active_memories:
                return []
            # Return ALL top active facts directly on self-recall (skip LLM ranker so nothing gets dropped or delayed)
            selected = sorted(
                active_memories,
                key=lambda m: (
                    m.type.value if hasattr(m.type, "value") else str(m.type),
                    -(m.importance * m.confidence),
                ),
            )
        else:
            if hasattr(self.storage, "has_active_memories"):
                if not await self.storage.has_active_memories(user_id):
                    return []
            else:
                active_memories = await self.storage.fetch_active_memories(user_id)
                if not active_memories:
                    return []
            try:
                query_embedding = await self.llm.embed(current_request)
                semantic_hits = await self.storage.search_by_embedding(
                    user_id, query_embedding, limit=limit, threshold=0.45
                )
            except Exception as e:
                logger.warning("rag_search_failed", error=str(e))
                semantic_hits = []

            # Core importance never bypasses the router or similarity threshold.
            selected = list(semantic_hits)
            if selected:
                selected = await self.ranker.rank_for_context(current_request, selected)

        if selected:
            memory_ids = [m.id for m in selected if m.id]
            if memory_ids:
                try:
                    await self.storage.touch_last_used(memory_ids)
                except Exception as e:
                    logger.warning("memory_touch_last_used_failed", error=str(e), user_id=user_id)

        return selected
