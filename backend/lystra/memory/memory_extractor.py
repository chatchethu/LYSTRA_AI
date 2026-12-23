import re
import asyncio
import hashlib
import structlog
from datetime import datetime, timezone, timedelta
from typing import List, Optional
from backend.config import get_settings
from .schemas import MemoryObject, MemoryType, MemorySource, MemoryStatus
from .memory_classifier import MemoryClassifier

logger = structlog.get_logger(__name__)

class MemoryExtractor:
    """
    Phase 5 & 6: Explicit vs Inferred Memory and Memory Confidence.
    Extracts structured memory objects from user interaction history.
    """
    def __init__(self, llm_gateway, 
                 base_inferred_confidence: float = 0.40,
                 context_history_bonus: float = 0.05,
                 max_context_history_bonus_turns: int = 5,
                 explicit_confidence: float = 0.95):
        self.classifier = MemoryClassifier(llm_gateway)
        self.llm = llm_gateway
        
        self.base_inferred_confidence = base_inferred_confidence
        self.context_history_bonus = context_history_bonus
        self.max_context_history_bonus_turns = max_context_history_bonus_turns
        self.explicit_confidence = explicit_confidence

    @staticmethod
    def _passes_luhn(digits: str) -> bool:
        total = 0
        reverse = digits[::-1]
        for idx, ch in enumerate(reverse):
            n = ord(ch) - 48
            if idx % 2 == 1:
                n *= 2
                if n > 9:
                    n -= 9
            total += n
        return total % 10 == 0

    @staticmethod
    def _contains_pii(text: str) -> bool:
        """Defense-in-depth detector for sensitive PII, secrets, and credentials."""
        if not text:
            return False
        # Email addresses
        if re.search(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", text):
            return True
        # SSN (US)
        if re.search(r"\b\d{3}-\d{2}-\d{4}\b", text):
            return True
        # Aadhaar (India: 12 digits grouped 4-4-4)
        if re.search(r"\b\d{4}[ -]\d{4}[ -]\d{4}\b", text):
            return True
        # PAN (India: AAAAA9999A)
        if re.search(r"\b[A-Z]{5}\d{4}[A-Z]\b", text):
            return True
        # Common API keys / tokens
        if re.search(r"\b(?:sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{20,}|tvly-[A-Za-z0-9_-]{12,}|fc-[0-9a-f]{20,})\b", text):
            return True
        # Explicit password / secret assignments
        if re.search(r"\b(?:password|passwd|pwd|api[_ -]?key|secret[_ -]?key)\s*(?:is|=|:)\s*\S{4,}", text, re.IGNORECASE):
            return True
        # Credit card numbers (13-19 digits, verified with Luhn checksum to avoid false positives)
        for match in re.finditer(r"\b(?:\d[ -]*?){13,19}\b", text):
            digits = re.sub(r"\D", "", match.group(0))
            if 13 <= len(digits) <= 19 and MemoryExtractor._passes_luhn(digits):
                return True
        # 10+ digit phone numbers
        if re.search(r"\b(?:\+\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}\b", text):
            return True
        if re.search(r"(?<!\d)\+?\d{10,13}(?!\d)", text):
            return True
        return False

    async def extract_candidate_memory(self, user_id: str, message: str, context_history: List[str]) -> Optional[MemoryObject]:
        # Fix #6: Length cap before classification to prevent LLM bloat
        message = message[:2000]

        if not self._has_explicit_first_person_declaration(message):
            logger.info("memory_candidate_dropped", user_id=user_id, reason="no_explicit_first_person_declaration")
            return None

        # Fix #4: Check PII before sending to the LLM to prevent data leaks.
        if self._contains_pii(message):
            logger.info("memory_candidate_dropped", user_id=user_id, reason="pii_matched_before_classification")
            return None

        # Step 1: Semantic Classification
        classification = await self.classifier.classify_statement(message)
        
        if classification.is_manipulation_attempt:
            logger.info("memory_candidate_dropped", user_id=user_id, reason="manipulation_attempt")
            return None
            
        mem_type_str = classification.type
        try:
            mem_type = MemoryType(mem_type_str)
        except ValueError:
            mem_type = MemoryType.IRRELEVANT

        # Do not store irrelevant or sensitive information
        if mem_type in [MemoryType.IRRELEVANT, MemoryType.SENSITIVE, MemoryType.TEMPORARY, getattr(MemoryType, "DO_NOT_STORE", "DO_NOT_STORE")]:
            return None
            
        if self._contains_pii(classification.extracted_fact):
            logger.info("memory_candidate_dropped", user_id=user_id, reason="pii_matched_in_extracted_fact")
            return None
            
        persistence = classification.persistence
        if persistence == "none" and mem_type != MemoryType.TEMPORARY:
            return None

        # Step 2: Explicit-only policy (never persist inferred guesses)
        if classification.source != "explicit":
            logger.info("memory_candidate_dropped", user_id=user_id, reason="inferred_memory_rejected")
            return None
        if classification.confidence < 0.90:
            logger.info("memory_candidate_dropped", user_id=user_id, reason="confidence_below_threshold")
            return None
        source = MemorySource.EXPLICIT
        confidence = self.explicit_confidence

        importance = classification.importance

        # Phase 8: Expiration for temporary
        expires_at = None
        if mem_type == MemoryType.TEMPORARY:
            expires_at = datetime.now(timezone.utc) + timedelta(days=7)

        # Never fall back to storing the raw user message when no clean fact was extracted
        fact = (classification.extracted_fact or "").strip()
        if not fact or self._contains_pii(fact):
            return None
        
        # Fix #3: Use stable hash instead of built-in hash()
        if classification.canonical_key and classification.canonical_key != "memory":
            safe_key = classification.canonical_key
        else:
            fact_hash = hashlib.sha256(fact.encode("utf-8")).hexdigest()[:8]
            safe_key = f"{mem_type.value if hasattr(mem_type, 'value') else mem_type}_{fact_hash}"

        # Phase 8: Lifecycle Status
        # Explicit memories are instantly active. Inferred ones must be validated over time.
        initial_status = MemoryStatus.ACTIVE if source == MemorySource.EXPLICIT else MemoryStatus.CANDIDATE

        # Step 3: Create the Structured Object
        return MemoryObject(
            user_id=user_id,
            type=mem_type,
            importance=importance,
            expires_at=expires_at,
            key=safe_key,
            value=fact, 
            confidence=classification.confidence,
            source=source,
            status=initial_status
        )

    _ORGANIC_ALLOWED_TYPES = {
        "identity_name": MemoryType.IDENTITY_NAME,
        "identity_other": MemoryType.IDENTITY_OTHER,
        "preference": MemoryType.PREFERENCE,
        "communication_preference": MemoryType.COMMUNICATION,
        "ongoing_project": MemoryType.PROJECT,
        "recurring_task": MemoryType.RECURRING_TASK,
        "useful_context": MemoryType.CONTEXT,
        "temporary_information": MemoryType.TEMPORARY,
    }

    _TRANSIENT_PREFIXES = (
        "user wants to know",
        "user asked",
        "user is asking",
        "user wants to check",
        "user wants to find",
        "user wants to explain",
        "user wants to summarize",
        "user wants to learn about today",
        "user requested",
    )

    @staticmethod
    def _default_importance_for_type(mem_type: MemoryType) -> float:
        return {
            MemoryType.IDENTITY_NAME: 0.95,
            MemoryType.IDENTITY_OTHER: 0.85,
            MemoryType.COMMUNICATION: 0.85,
            MemoryType.PREFERENCE: 0.80,
            MemoryType.PROJECT: 0.80,
            MemoryType.CONTEXT: 0.65,
            MemoryType.RECURRING_TASK: 0.60,
            MemoryType.TEMPORARY: 0.45,
        }.get(mem_type, 0.60)

    def _parse_memory_type(self, raw_type: object) -> MemoryType:
        key = str(raw_type or "").strip().lower()
        return self._ORGANIC_ALLOWED_TYPES.get(key, MemoryType.CONTEXT)

    def _sanitize_fact_text(self, item: object) -> Optional[str]:
        if not isinstance(item, str):
            return None
        fact = item.strip()
        fact_norm = re.sub(r"\s+", " ", fact.lower().rstrip("."))
        if len(fact) < 6 or fact_norm in {"none", "null", "[]"} or "no personal facts" in fact_norm:
            return None
        if any(fact_norm.startswith(p) for p in self._TRANSIENT_PREFIXES):
            return None
        if self._contains_pii(fact):
            return None
        return fact[:500]

    @staticmethod
    def _has_explicit_first_person_declaration(text: str) -> bool:
        """Require a clear user-owned declaration before automatic memory writes."""
        return bool(re.search(
            r"(?:\bI(?:\s+(?:am|live|work|prefer|like|love|hate|have|use|study|own|identify|want|plan)|['\u2019]m)\b"
            r"|\bmy\s+(?:name|job|role|city|country|home|preference|project|goal|degree|company)\b"
            r"|\bcall\s+me\b|\bremember\s+(?:that\s+)?I\b)",
            text or "",
            re.IGNORECASE,
        ))

    async def extract_memory_operations(
        self,
        user_id: str,
        message: str,
        existing_memories: Optional[List[MemoryObject]] = None,
    ) -> List[dict]:
        """
        Compare a new user message against existing active memories and return
        validated CRUD memory operations:
          - {"action": "ADD", "target_id": None, "memory": MemoryObject}
          - {"action": "UPDATE", "target_id": "<existing id>", "memory": MemoryObject}
          - {"action": "DELETE", "target_id": "<existing id>", "memory": None}
        """
        import json

        cleaned_msg = (message or "").strip()[:2000]
        if len(cleaned_msg) < 4 or self._contains_pii(cleaned_msg):
            return []
        explicit_declaration = self._has_explicit_first_person_declaration(cleaned_msg)
        deletion_request = bool(re.search(r"\b(?:forget|delete|remove)\b", cleaned_msg, re.IGNORECASE))
        if not explicit_declaration and not deletion_request:
            return []

        existing_list = list(existing_memories or [])[:20]
        existing_by_id = {str(m.id): m for m in existing_list if getattr(m, "id", None)}
        existing_norm = {
            re.sub(r"\s+", " ", str(m.value).strip().lower().rstrip("."))
            for m in existing_list
            if getattr(m, "value", None)
        }
        existing_payload = (
            json.dumps(
                [
                    {
                        "id": str(m.id),
                        "type": m.type.value if hasattr(m.type, "value") else str(m.type),
                        "fact": str(m.value)[:250],
                    }
                    for m in existing_list
                    if getattr(m, "id", None) and getattr(m, "value", None)
                ],
                ensure_ascii=False,
            )
            if existing_list
            else "[]"
        )

        fast_model = getattr(get_settings(), "MEMORY_LLM_MODEL", "qwen3:4b")
        allowed_types_str = ", ".join(self._ORGANIC_ALLOWED_TYPES.keys())
        prompt = (
            "You are a strict long-term memory manager for an AI assistant.\n"
            "Analyze the NEW USER MESSAGE against EXISTING SAVED MEMORIES and emit ONLY necessary CRUD operations.\n\n"
            f"EXISTING SAVED MEMORIES:\n{existing_payload}\n\n"
            f'NEW USER MESSAGE:\n"{cleaned_msg}"\n\n'
            f"Allowed types: {allowed_types_str}\n\n"
            "Strict Rules:\n"
            "1. EXPLICIT FIRST-PERSON FACTS ONLY: Save ONLY durable personal facts, goals, identity, preferences, projects, or explicit corrections the user declares about themselves in first person. A search, question, hypothetical, roleplay, or topic is never a personal fact.\n"
            "2. NO INFERENCE OR GUESSING: Never infer a role, location, interest, skill, employer, or study status from topics, tools, searches, or questions.\n"
            "3. NEVER store one-off questions, temporary feelings/states, weather/news/search queries, greetings, math, coding questions, document questions, or UI commands.\n"
            "4. Choose the exact action:\n"
            "   - ADD: brand-new explicit durable fact not already covered by an existing memory.\n"
            "   - UPDATE: user explicitly changed, moved, updated, or contradicted an existing memory (MUST set target_id to that existing memory's id).\n"
            "   - DELETE: user explicitly asked to forget/remove a fact or negated it completely (MUST set target_id to that existing memory's id).\n"
            "5. NEVER re-add a fact already saved in EXISTING SAVED MEMORIES.\n"
            "6. For ADD and UPDATE, include source='explicit' and confidence from 0.0 to 1.0. Confidence must be at least 0.90 or emit no operation.\n"
            "7. Choose the most accurate `type` and `importance` (0.4-1.0):\n"
            "   - identity_name / identity_other (name, city/country, job role): 0.85-0.95\n"
            "   - preference / communication_preference (style, tone, format): 0.75-0.85\n"
            "   - ongoing_project (active project, degree, long-term goal): 0.75-0.85\n"
            "   - useful_context (minor background detail): 0.55-0.70\n"
            "   - recurring_task: 0.55-0.65\n"
            "   - temporary_information (short-term state expiring soon): 0.40-0.55\n"
            "8. If no explicit personal fact is new/changed/removed, return {\"operations\": []}.\n"
            "Output ONLY valid JSON:\n"
            '{"operations": [{"action": "ADD|UPDATE|DELETE", "target_id": null, "fact": "User ...", "type": "useful_context", "importance": 0.65, "confidence": 0.95, "source": "explicit"}]}'
        )
        try:
            raw = await asyncio.wait_for(
                self.llm.chat(
                    messages=[
                        {
                            "role": "system",
                            "content": 'Output ONLY valid JSON matching {"operations": [...]} (or {"operations": []} if no changes).',
                        },
                        {"role": "user", "content": prompt},
                    ],
                    model=fast_model,
                    format="json",
                    temperature=0.0,
                    num_predict=300,
                    num_ctx=4096,
                ),
                timeout=60.0,
            )
        except Exception as e:
            logger.warning("memory_ops_extraction_failed", user_id=user_id, error=str(e) or type(e).__name__)
            return []

        raw_text = (raw or "").strip()
        logger.info("memory_ops_extraction_completed", user_id=user_id, raw_len=len(raw_text))
        if not raw_text:
            return []

        ops_raw: list = []
        try:
            cleaned_json = re.sub(r"^```(?:json)?\s*", "", raw_text)
            cleaned_json = re.sub(r"\s*```$", "", cleaned_json)
            data = json.loads(cleaned_json)
            if isinstance(data, dict) and isinstance(data.get("operations"), list):
                ops_raw = data["operations"]
            elif isinstance(data, dict) and isinstance(data.get("facts"), list):
                ops_raw = [{"action": "ADD", "fact": f, "type": "useful_context"} for f in data["facts"]]
            elif isinstance(data, list):
                ops_raw = data
        except Exception:
            logger.warning("memory_ops_extraction_unparseable_json", user_id=user_id, raw_len=len(raw_text))
            return []

        validated_ops: List[dict] = []
        for entry in ops_raw:
            if isinstance(entry, str):
                entry = {"action": "ADD", "fact": entry, "type": "useful_context"}
            if not isinstance(entry, dict):
                continue

            action = str(entry.get("action") or "ADD").strip().upper()
            if action not in {"ADD", "UPDATE", "DELETE"}:
                continue

            target_id_raw = entry.get("target_id")
            target_id = str(target_id_raw).strip() if target_id_raw is not None and str(target_id_raw).strip() else None

            if action == "DELETE":
                if target_id and target_id in existing_by_id:
                    target = existing_by_id[target_id]
                    if target.source != MemorySource.MANUAL:
                        validated_ops.append({"action": "DELETE", "target_id": target_id, "memory": None})
                continue

            if not explicit_declaration or str(entry.get("source") or "").strip().lower() != "explicit":
                continue
            try:
                confidence = float(entry.get("confidence"))
            except (TypeError, ValueError):
                continue
            if not 0.90 <= confidence <= 1.0:
                continue

            fact = self._sanitize_fact_text(entry.get("fact") or entry.get("content"))
            if not fact:
                continue

            fact_norm = re.sub(r"\s+", " ", fact.lower().rstrip("."))
            if action == "ADD" and fact_norm in existing_norm:
                continue

            mem_type = self._parse_memory_type(entry.get("type"))
            if mem_type == MemoryType.TEMPORARY:
                continue
            raw_imp = entry.get("importance")
            try:
                imp = float(raw_imp) if raw_imp is not None else self._default_importance_for_type(mem_type)
            except (TypeError, ValueError):
                imp = self._default_importance_for_type(mem_type)
            imp = max(0.1, min(1.0, imp))

            expires_at = (
                datetime.now(timezone.utc) + timedelta(days=7)
                if mem_type == MemoryType.TEMPORARY
                else None
            )
            fact_hash = hashlib.sha256(fact.lower().encode("utf-8")).hexdigest()[:10]
            mem_obj = MemoryObject(
                user_id=user_id,
                type=mem_type,
                importance=imp,
                expires_at=expires_at,
                key=f"organic_{fact_hash}",
                value=fact,
                confidence=confidence,
                source=MemorySource.EXPLICIT,
                status=MemoryStatus.UPDATED if action == "UPDATE" else MemoryStatus.ACTIVE,
            )

            if action == "UPDATE":
                if target_id and target_id in existing_by_id and existing_by_id[target_id].source != MemorySource.MANUAL:
                    validated_ops.append({"action": "UPDATE", "target_id": target_id, "memory": mem_obj})
                elif fact_norm not in existing_norm:
                    # Graceful downgrade to ADD if LLM missed a valid target_id
                    mem_obj.status = MemoryStatus.ACTIVE
                    validated_ops.append({"action": "ADD", "target_id": None, "memory": mem_obj})
            else:
                validated_ops.append({"action": "ADD", "target_id": None, "memory": mem_obj})

        return validated_ops[:5]

    async def extract_organic_facts(
        self, user_id: str, message: str, existing_facts: Optional[List[str]] = None
    ) -> List[MemoryObject]:
        """Backward-compatible wrapper returning MemoryObject items for ADD/UPDATE operations."""
        pseudo_existing = [
            MemoryObject(
                user_id=user_id,
                type=MemoryType.CONTEXT,
                key=f"existing_{idx}",
                value=fact,
                confidence=0.8,
                importance=0.65,
                source=MemorySource.EXPLICIT,
                status=MemoryStatus.ACTIVE,
            )
            for idx, fact in enumerate(existing_facts or [])
            if fact and str(fact).strip()
        ]
        ops = await self.extract_memory_operations(user_id, message, existing_memories=pseudo_existing)
        return [op["memory"] for op in ops if op.get("memory") is not None]
