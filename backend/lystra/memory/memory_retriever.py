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
        Fetch all stored facts on broad self-queries; otherwise embed the query via
        nomic-embed-text, keep only facts with cosine similarity >= 0.55, and rank with MemoryRanker.
        """
        memory_required = await self._decide_memory_required(
            current_request, understanding, needs_memory=needs_memory
        )
        if not memory_required:
            return []

        limit = 6
        is_recall = self._is_recall_self_query(current_request)
        if is_recall:
            active_memories = await self.storage.fetch_active_memories(user_id)
            if not active_memories:
                return []
            # Return ALL top active facts directly on self-recall (skip LLM ranker so nothing gets dropped or delayed)
            selected = sorted(active_memories, key=lambda m: (m.importance * m.confidence), reverse=True)[:15]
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
                    user_id, query_embedding, limit=limit, threshold=0.55
                )
            except Exception as e:
                logger.warning("rag_search_failed", error=str(e))
                semantic_hits = []

            # Always include core high-importance profile facts (max 6) so short or
            # ambiguous prompts (e.g., "draft an SOP", "write an email") still see
            # the user's background, goals, and context even if embedding similarity is low.
            selected = list(semantic_hits)
            seen_ids = {m.id for m in selected if m.id}
            try:
                if hasattr(self.storage, "fetch_core_memories"):
                    core_facts = await self.storage.fetch_core_memories(user_id, min_importance=0.75, limit=6)
                else:
                    active_all = await self.storage.fetch_active_memories(user_id)
                    core_facts = sorted(
                        (m for m in active_all if (m.importance or 0.0) >= 0.75),
                        key=lambda m: ((m.importance or 0.0) * (m.confidence or 0.0)),
                        reverse=True,
                    )[:6]
                for mem in core_facts:
                    if mem.id and mem.id not in seen_ids:
                        seen_ids.add(mem.id)
                        selected.append(mem)
            except Exception as e:
                logger.warning("core_memory_fetch_failed", error=str(e))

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
