import re
from typing import List
from .schemas import MemoryObject
from .memory_ranker import MemoryRanker

import structlog

logger = structlog.get_logger(__name__)

_RECALL_SELF_PATTERNS = (
    re.compile(r"\bwhat\s+(?:all\s+)?(?:do|can)\s+you\s+(?:remember|recall|k?now)\b"),
    re.compile(r"\bwhat\s+you\s+(?:remember|recall|k?now)\s+about\s+me\b"),
    re.compile(r"\b(?:do|can)\s+you\s+(?:remember|recall|k?now)\s+(?:me|my\b|what\b|where\b|who\b|anything\b)"),
    re.compile(r"\bwhat\s+(?:did|have)\s+i\s+(?:tell|told)\s+you\b"),
    re.compile(r"\bwho\s+am\s+i\b"),
    re.compile(r"\b(?:what(?:'s|\s+is)|show(?:\s+me)?|tell\s+me)\s+my\s+profile\b"),
    re.compile(r"\bhow\s+well\s+do\s+you\s+k?now\s+me\b"),
    re.compile(r"\btell\s+me\s+(?:what\s+you\s+k?now\s+)?about\s+(?:me|myself)\b"),
    re.compile(r"\bwhat\s+do\s+you\s+have\s+on\s+me\b"),
    re.compile(r"\b(?:list|show(?:\s+me)?|what\s+are)\s+my\s+memories\b"),
    re.compile(r"\babout\s+(?:me|myself)\b"),
)


class MemoryRetriever:
    """
    Phase 12: Memory Retrieval execution layer.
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

    async def _decide_memory_required(self, request: str, understanding=None) -> bool:
        """
        Decide whether to retrieve personal memory using semantic intent (no hardcoded word lists
        or word-count cutoffs). Non-greeting queries are embedded via nomic-embed-text and filtered
        naturally by cosine similarity threshold (>= 0.55).
        """
        cleaned = (request or "").strip()
        if not cleaned:
            return False

        if self._is_recall_self_query(cleaned):
            return True

        if understanding is not None:
            intent_obj = getattr(understanding, "intent", None)
            sec = str(getattr(intent_obj, "secondary", "") or "").lower()
            if sec in {"greeting", "farewell", "acknowledgment"}:
                return False

        return True

    async def retrieve_useful_context(self, user_id: str, current_request: str, understanding=None) -> List[MemoryObject]:
        """
        Fetch all stored facts on broad self-queries; otherwise embed the query via
        nomic-embed-text, keep only facts with cosine similarity >= 0.55, and rank with MemoryRanker.
        """
        memory_required = await self._decide_memory_required(current_request, understanding)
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
