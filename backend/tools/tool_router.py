"""
Tool Routing Engine for LYSTRA.

Architecture:
  - Only two deterministic checks remain:
      1. Empty message → no-op (architecturally safe)
      2. Lystra self-identity phrases → NO_WEB (safe: these are static and never need web)
  - Everything else is evaluated by the LLM using full semantic context.
  - The LLM receives: current timestamp, recent history, the user message, and a rich
    SemanticUnderstanding object already produced by the semantic analyzer.
  - The LLM generates 1–3 optimised search queries when web search is needed.

Design rules:
  - NO hardcoded keyword arrays for routing decisions.
  - NO deterministic heuristics for "casual", "entertainment", "explanations", etc.
  - The AI thinks. We validate and sanitise its output.
"""

import json
import asyncio
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional, List
from pydantic import BaseModel, Field, model_validator
import structlog

from backend.config import get_settings
from backend.lystra.routing.terms import (
    build_search_query as _build_search_query,
    contains_term as _contains_term,
)

logger = structlog.get_logger(__name__)


# ---------------------------------------------------------------------------
# Enums & Data Models
# ---------------------------------------------------------------------------

class RoutePriority(str, Enum):
    IDENTITY = "IDENTITY"
    CONVERSATION = "CONVERSATION"
    PERSONAL = "PERSONAL"
    TASK = "TASK"
    TOOL = "TOOL"


class WebSearchPolicy(str, Enum):
    MANDATORY_WEB = "MANDATORY_WEB"
    DEEP_RESEARCH = "DEEP_RESEARCH"
    OPTIONAL_WEB = "OPTIONAL_WEB"
    NO_WEB = "NO_WEB"


class ToolRoutingDecision(BaseModel):
    web_policy: WebSearchPolicy
    reasoning: str
    route_priority: RoutePriority = RoutePriority.TASK
    confidence: float = Field(default=0.9, ge=0.0, le=1.0)
    is_news: bool = False
    is_weather: bool = False
    weather_city: Optional[str] = None
    search_queries: Optional[List[str]] = None

    @model_validator(mode="after")
    def enforce_consistency(self) -> "ToolRoutingDecision":
        """
        Architectural invariant: IDENTITY, CONVERSATION, PERSONAL never trigger web search.
        If the LLM somehow sets web_policy=MANDATORY_WEB on a greeting, this corrects it.
        """
        if self.route_priority in (
            RoutePriority.IDENTITY,
            RoutePriority.CONVERSATION,
            RoutePriority.PERSONAL,
        ):
            if self.web_policy != WebSearchPolicy.NO_WEB:
                logger.info(
                    "tool_router_policy_override",
                    original_policy=self.web_policy.value,
                    route_priority=self.route_priority.value,
                )
            self.web_policy = WebSearchPolicy.NO_WEB
            self.search_queries = None
        return self


# ---------------------------------------------------------------------------
# LLM Prompt
# ---------------------------------------------------------------------------

_ROUTER_PROMPT = """\
Today's date: {current_time} ({day_of_week}).
User's current location: {user_location}
User Background/Location:
{user_memory}

Analyze the user's message and decide if answering accurately requires live internet search:
1. Set "needs_search": true when the query needs real-world verification or live data:
   - Breaking news, current events, sports scores, elections, or topic updates (set "is_news": true).
   - Checking whether a brand, app, product, company, or domain name already exists or is unused/available.
   - Live prices, exchange rates, stocks, crypto, gold rates, weather, software versions ({current_year}), or local places.
2. Set "needs_search": false ONLY for pure math, coding syntax, grammar/English practice, general conceptual explanations, or casual chat.
3. If "needs_search": true, generate 2-3 distinct, high-precision search engine queries:
   - LOCK THE USER'S TOPIC: Never drop the user's specific subject (e.g., if they ask for "ai news", every query MUST stay focused on Artificial Intelligence news).
   - EXPAND ABBREVIATIONS: Write "Artificial Intelligence" instead of "AI" (so search engines never confuse AI with Air India), "Machine Learning" instead of "ML", "Electric Vehicle" instead of "EV".
   - USE LOCATION WHEN RELEVANT: If location matters and none is stated, use {user_location}.
   - TARGET DIFFERENT ANGLES: Cover distinct angles when helpful (e.g., ["Artificial Intelligence model releases {month_year}", "Artificial Intelligence industry news breakthroughs {month_year}", "Artificial Intelligence research updates {today_short}"]).
   - NEVER output vague queries like "today news" or "latest news". For general un-scoped news, combine {user_location} with global headlines + "{today_short}".

Recent chat context:
<history>
{history}
</history>

User message:
<message>{message}</message>

Output ONLY valid JSON with this exact schema:
{{
  "needs_search": true,
  "is_news": true,
  "search_queries": ["specific query 1", "specific query 2", "specific query 3"],
  "reasoning": "one concise sentence"
}}
Rules: If "needs_search" is false, set "is_news": false and "search_queries": []."""

_HISTORY_WINDOW = 5  # slightly wider window for better contextual decisions


# ---------------------------------------------------------------------------
# Query Validation
# ---------------------------------------------------------------------------

# These markers detect when the LLM accidentally copied prompt template text
# into a query. Detected queries are dropped; if all are dropped, we fall back.
_QUERY_TEMPLATE_MARKERS = frozenset([
    "query 1", "query 2", "query 3",
    "search string here", "optimized google search",
    "actual search query", "the actual search query",
    "if needed else null", "search query string",
    "insert query here",
])


def _validate_search_queries(queries: List[str], max_len: int = 250) -> List[str]:
    """
    Validate and sanitise a list of LLM-generated search queries.
    Drops empty strings, over-long strings, and obvious template placeholders.
    Raises ValueError if nothing survives, so the caller can fall back gracefully.
    """
    valid: List[str] = []
    for raw in queries:
        if not isinstance(raw, str):
            continue
        q = raw.strip()
        if not q or len(q) > max_len:
            continue
        q_lower = q.lower()
        if any(marker in q_lower for marker in _QUERY_TEMPLATE_MARKERS):
            logger.debug("tool_router_query_placeholder_dropped", query=q)
            continue
        valid.append(q)

    if not valid:
        raise ValueError("All generated search queries were empty or invalid placeholders.")
    return valid


# ---------------------------------------------------------------------------
# Lystra self-identity check — the only static keyword guard remaining.
# This is architecturally safe: these phrases unambiguously refer to Lystra itself
# and will NEVER need a web search regardless of context.
# ---------------------------------------------------------------------------

_LYSTRA_SELF_IDENTITY_PHRASES = [
    "who are you", "what are you", "tell me about yourself",
    "are you an ai", "are you ai", "are you human", "are you a robot",
    "are you alive", "what can you do", "who made you", "who created you",
    "who built you", "your name", "introduce yourself", "what is lystra",
    "what is your name", "are you lystra",
]

_USER_SELF_IDENTITY_PHRASES = [
    "who am i", "what is my name", "do you know me", "what do you know about me",
    "my details", "remember me", "my preferences", "about me", "know me",
    "know about me", "about myself",
]


# ---------------------------------------------------------------------------
# ToolRouter
# ---------------------------------------------------------------------------

class ToolRouter:
    """
    Routes each turn to the appropriate handling strategy.

    Fast-path (deterministic):
      - Empty message → CONVERSATION / NO_WEB
      - Lystra self-identity → IDENTITY / NO_WEB   (architecturally certain)
      - User self-identity → PERSONAL / NO_WEB     (architecturally certain)
      - Semantic understanding already signals casual/personal → NO_WEB

    Slow-path (LLM):
      - Everything else is evaluated by the LLM with full context.
    """

    def __init__(self, llm_gateway: Any):
        self.llm = llm_gateway

    # ------------------------------------------------------------------
    # Deterministic fast-path
    # ------------------------------------------------------------------

    def _deterministic_route(
        self,
        message: str,
        understanding: Any = None,
    ) -> Optional[ToolRoutingDecision]:
        """
        Returns a ToolRoutingDecision only when the correct answer is
        architecturally certain regardless of content. Returns None otherwise,
        deferring to the LLM.
        """
        if not message or not message.strip():
            return ToolRoutingDecision(
                web_policy=WebSearchPolicy.NO_WEB,
                reasoning="Empty message — nothing to route.",
                route_priority=RoutePriority.CONVERSATION,
                confidence=1.0,
            )

        text = message.lower().strip()

        # Lystra self-identity — always NO_WEB, always IDENTITY
        if _contains_term(text, _LYSTRA_SELF_IDENTITY_PHRASES):
            logger.info("tool_router_decision", intent="lystra_identity", web_policy="NO_WEB", confidence=1.0)
            return ToolRoutingDecision(
                web_policy=WebSearchPolicy.NO_WEB,
                reasoning="Message refers to Lystra's own identity — answered internally.",
                route_priority=RoutePriority.IDENTITY,
                confidence=1.0,
            )

        # User self-identity — always NO_WEB, answered from DB memory
        if _contains_term(text, _USER_SELF_IDENTITY_PHRASES):
            logger.info("tool_router_decision", intent="user_identity", web_policy="NO_WEB", confidence=1.0)
            return ToolRoutingDecision(
                web_policy=WebSearchPolicy.NO_WEB,
                reasoning="Message refers to the user's own stored identity — answered from memory.",
                route_priority=RoutePriority.PERSONAL,
                confidence=1.0,
            )

        # SemanticUnderstanding already classified this as casual or personal — trust it
        if understanding is not None and not getattr(understanding, "is_fallback", False):
            raw_intent = getattr(understanding, "intent", "") or ""
            primary_intent = getattr(raw_intent, "primary", raw_intent)
            intent = str(getattr(primary_intent, "value", primary_intent) or "").lower()
            raw_speech_act = getattr(understanding, "speech_act", "") or ""
            speech_act = str(getattr(raw_speech_act, "value", raw_speech_act) or "").lower()

            _casual = {"greeting", "casual_conversation", "small_talk", "farewell", "social", "conversation", "chitchat"}
            _personal = {"emotional_support", "venting", "complaint", "personal_sharing", "mental_health"}

            if intent in _casual or speech_act in {"greeting", "farewell", "small_talk", "chitchat"}:
                logger.info("tool_router_decision", intent=intent, web_policy="NO_WEB", confidence=1.0)
                return ToolRoutingDecision(
                    web_policy=WebSearchPolicy.NO_WEB,
                    reasoning=f"Semantic analysis classified intent as casual ({intent}) — no web search needed.",
                    route_priority=RoutePriority.CONVERSATION,
                    confidence=1.0,
                )

            if intent in _personal:
                logger.info("tool_router_decision", intent=intent, web_policy="NO_WEB", confidence=1.0)
                return ToolRoutingDecision(
                    web_policy=WebSearchPolicy.NO_WEB,
                    reasoning=f"Semantic analysis classified intent as personal/emotional ({intent}) — no web search needed.",
                    route_priority=RoutePriority.PERSONAL,
                    confidence=1.0,
                )

        # Deterministic NO_WEB fast-path ONLY for pure self-contained arithmetic expressions.
        # Everything else is evaluated by llama3.2:latest so real-world verification
        # (such as checking brand/app name availability, versions, prices, or live facts)
        # is never silently suppressed.
        import re as _re
        math_candidate = text.rstrip("?!= ")
        for prefix in ("what is ", "whats ", "what's ", "calculate ", "compute ", "solve ", "eval "):
            if math_candidate.startswith(prefix):
                math_candidate = math_candidate[len(prefix):].strip()
                break
        if math_candidate and _re.fullmatch(r"[\d\s\+\-\*\/\%\^\(\)\.,]+", math_candidate):
            logger.info("tool_router_decision", intent="pure_math_fast_path", web_policy="NO_WEB", confidence=1.0)
            return ToolRoutingDecision(
                web_policy=WebSearchPolicy.NO_WEB,
                reasoning="Pure arithmetic expression — answered directly without web search.",
                route_priority=RoutePriority.TASK,
                confidence=1.0,
            )

        return None  # Defer to llama3.2:latest

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _sanitize_for_prompt(self, text: str) -> str:
        """Escape < and > to prevent prompt injection via untrusted content."""
        if not text:
            return ""
        return text.replace("<", "&lt;").replace(">", "&gt;")

    # ------------------------------------------------------------------
    # Main entry point
    # ------------------------------------------------------------------

    async def _extract_weather_location(self, message: str, default_location: str) -> str:
        """Extract explicit city from a weather query, or resolve 'here'/'outside'/today to default_location."""
        import re as _re
        text_clean = (message or "").strip()
        # If the user asks about weather "here", "outside", or "my city", skip LLM extraction immediately
        if _re.search(r"\b(here|outside|my city|my area|current location)\b", text_clean, _re.IGNORECASE):
            return default_location

        # Fast regex check for explicit "in <City>" / "for <City>" / "at <City>"
        m = _re.search(r"\b(?:in|at|for|of)\s+([A-Za-z][A-Za-z\s,.-]{1,40})$", text_clean.rstrip("?!. "))
        if m:
            candidate = m.group(1).strip(" ,.-")
            if candidate.lower() not in {"my area", "my city", "here", "today", "now", "this week", "outside"}:
                return candidate

        tokens = [t for t in _re.findall(r"[A-Za-z]+", text_clean.lower()) if t not in {
            "does", "will", "is", "it", "tell", "me", "the", "weather", "report", "today", "now",
            "forecast", "temperature", "temp", "raining", "rain", "rainy", "rainfall", "climate",
            "humidity", "humid", "storm", "thunderstorm", "sunny", "cloudy", "monsoon", "umbrella",
            "cold", "hot", "whats", "what", "how", "here", "outside", "need", "an"
        }]
        if not tokens:
            return default_location

        try:
            settings = get_settings()
            model = getattr(settings, "TOOL_ROUTING_MODEL", "qwen3:4b")
            loc_prompt = (
                f'Extract ONLY the city name from this weather question. If no specific city name is written, reply ONLY with: DEFAULT\n'
                f'Question: "{text_clean[:300]}"'
            )
            extracted = await asyncio.wait_for(
                self.llm.chat(
                    messages=[{"role": "user", "content": loc_prompt}],
                    model=model,
                    temperature=0.0,
                    num_ctx=512,
                    num_predict=24,
                ),
                timeout=8.0,
            )
            cleaned = (extracted or "").strip().strip('."\'')
            if not cleaned or "DEFAULT" in cleaned.upper() or len(cleaned) > 40 or "not mentioned" in cleaned.lower():
                return default_location
            return cleaned
        except Exception as e:
            logger.debug("weather_location_extract_fallback", error=str(e))
        return default_location

    async def route(
        self,
        message: str,
        history: Optional[list] = None,
        understanding: Any = None,
        user_memory: Optional[str] = None,
        user_location: Optional[str] = None,
    ) -> ToolRoutingDecision:
        import re as _re
        import os as _os
        resolved_loc = (user_location or "").strip() or _os.getenv("DEFAULT_LOCATION", "").strip()
        today_str = datetime.now().strftime("%B %d, %Y")

        # 0. Deterministic Weather Fast-Path using regex word boundaries (100% guaranteed for "does rain here today", etc.)
        text_lower = (message or "").lower().strip()
        _weather_re = _re.compile(
            r"\b(weather|rain|raining|rainy|rainfall|forecast|temperature|humidity|humid|storm|thunderstorm|sunny|cloudy|monsoon|umbrella)\b"
            r"|\b(?:is it|how)\s+(?:cold|hot)\b"
            r"|\b(?:cold|hot|temp)\b.*\b(?:today|outside|here|city|weather|forecast|climate|degrees?)\b",
            _re.IGNORECASE,
        )
        if text_lower and _weather_re.search(message):
            target_loc = await self._extract_weather_location(message, resolved_loc)
            logger.info("tool_router_decision", intent="weather_fast_path", location=target_loc, web_policy="MANDATORY_WEB")
            return ToolRoutingDecision(
                web_policy=WebSearchPolicy.MANDATORY_WEB,
                reasoning=f"Weather query detected — fetching live weather for {target_loc}.",
                route_priority=RoutePriority.TOOL,
                confidence=1.0,
                is_news=False,
                is_weather=True,
                weather_city=target_loc,
                search_queries=[f"current weather temperature forecast {target_loc} {today_str}"],
            )

        # 1. Fast-path: architecturally certain decisions
        decision = self._deterministic_route(message, understanding)
        if decision:
            return decision

        # 2. Slow-path: LLM evaluation
        settings = get_settings()
        try:
            model = settings.TOOL_ROUTING_MODEL
            timeout = settings.TOOL_ROUTING_TIMEOUT_S
        except AttributeError:
            logger.warning("tool_router_settings_missing", fallback_model="qwen3:4b")
            model = "qwen3:4b"
            timeout = 500.0

        history = history or []
        history_text = "\n".join(str(h) for h in history[-_HISTORY_WINDOW:])

        # Cap message length to avoid context bloat
        capped_message = message[:2000]
        if len(message) > 2000:
            logger.debug("tool_router_message_truncated", original_len=len(message))

        # Sanitize untrusted inputs before prompt injection
        safe_history = self._sanitize_for_prompt(history_text)
        safe_message = self._sanitize_for_prompt(capped_message)

        if understanding is not None:
            try:
                understanding_json = (
                    understanding.model_dump_json()
                    if hasattr(understanding, "model_dump_json")
                    else str(understanding)
                )
            except Exception:
                understanding_json = "{}"
        else:
            understanding_json = "{}"
        understanding_json = self._sanitize_for_prompt(understanding_json)

        now = datetime.now(timezone.utc)
        today_str = datetime.now().strftime("%B %d, %Y")
        month_year_str = datetime.now().strftime("%B %Y")
        safe_memory = self._sanitize_for_prompt((user_memory or "").strip()[:600]) or "Unknown / General"
        safe_loc = self._sanitize_for_prompt(resolved_loc[:120])
        prompt = _ROUTER_PROMPT.format(
            current_time=f"{today_str} ({now.strftime('%Y-%m-%d %H:%M:%S UTC')})",
            today_short=today_str,
            month_year=month_year_str,
            day_of_week=now.strftime("%A"),
            current_year=str(now.year),
            user_location=safe_loc,
            user_memory=safe_memory,
            history=safe_history,
            message=safe_message,
        )

        # LLM call with fast timeout (llama3.2:latest)
        res: Optional[str] = None
        llm_timeout = min(float(timeout), 30.0)
        for attempt in range(1, 3):
            try:
                res = await asyncio.wait_for(
                    self.llm.chat(
                        messages=[{"role": "user", "content": prompt}],
                        model=model,
                        format="json",
                        temperature=0.0,
                        num_ctx=1024,
                        num_predict=160,
                    ),
                    timeout=llm_timeout,
                )
                break
            except asyncio.TimeoutError:
                logger.warning("tool_router_llm_timeout", attempt=attempt)
                if attempt == 2:
                    logger.info("tool_router_fallback_triggered", reason="timeout")
                    return ToolRoutingDecision(
                        web_policy=WebSearchPolicy.NO_WEB,
                        reasoning="Routing engine timed out — skipping web search to preserve speed.",
                        route_priority=RoutePriority.TASK,
                        confidence=0.3,
                    )
                await asyncio.sleep(0.3)
            except Exception as e:
                logger.warning("tool_router_llm_error", error=str(e), attempt=attempt)
                if attempt == 2:
                    logger.info("tool_router_fallback_triggered", reason="llm_error")
                    return ToolRoutingDecision(
                        web_policy=WebSearchPolicy.NO_WEB,
                        reasoning="Routing engine error — skipping web search.",
                        route_priority=RoutePriority.TASK,
                        confidence=0.3,
                    )
                await asyncio.sleep(0.3)

        # Parse and normalize JSON response
        try:
            data = json.loads(res)
            if not isinstance(data, dict):
                raise TypeError("Router JSON output must be an object")

            if "needs_search" in data and "web_policy" not in data:
                needs = bool(data.get("needs_search"))
                is_news = bool(data.get("is_news", False))
                raw_queries = data.get("search_queries") or data.get("queries") or (
                    [data.get("search_query") or data.get("query")]
                    if (data.get("search_query") or data.get("query"))
                    else []
                )
                if isinstance(raw_queries, str):
                    raw_queries = [raw_queries]
                queries_clean = [str(q).strip() for q in raw_queries if q and str(q).strip()]
                if needs and is_news:
                    expanded = []
                    for q in queries_clean:
                        if q.lower() in {"today news", "news today", "latest news", "news"} or len(q.split()) <= 2:
                            expanded.append(f"top breaking news headlines {today_str}")
                        else:
                            expanded.append(q)
                    queries_clean = expanded or [
                        f"top breaking news headlines {today_str}",
                        f"major world news updates {today_str}",
                    ]
                # Ensure "AI" abbreviation is expanded to "Artificial Intelligence" so search doesn't return Air India
                import re as _re
                if needs and _re.search(r"\bai\b", message, flags=_re.IGNORECASE):
                    normalized_queries = []
                    for q in queries_clean:
                        if _re.search(r"\bai\b", q, flags=_re.IGNORECASE) and "artificial intelligence" not in q.lower():
                            q = _re.sub(r"\bai\b", "Artificial Intelligence", q, flags=_re.IGNORECASE)
                        elif "artificial intelligence" not in q.lower() and "ai" not in q.lower():
                            q = f"Artificial Intelligence {q}"
                        normalized_queries.append(q)
                    queries_clean = normalized_queries
                # Deterministic safety net: if llama3.2 accidentally skips clear news queries, force news search
                if not needs and any(nw in text_lower for nw in ("news", "headlines", "breaking")):
                    needs = True
                    is_news = True
                    queries_clean = [
                        f"top breaking news {resolved_loc} {today_str}",
                        f"major world news headlines {today_str}",
                    ]
                data = {
                    "web_policy": "MANDATORY_WEB" if needs else "NO_WEB",
                    "route_priority": "TOOL" if needs else "TASK",
                    "is_news": is_news,
                    "search_queries": queries_clean or ([message.strip()[:120]] if needs else None),
                    "reasoning": str(data.get("reasoning") or "Classified by llama3.2 intent router."),
                    "confidence": float(data.get("confidence", 0.9)),
                }
            else:
                wp = str(data.get("web_policy") or "NO_WEB").upper().strip()
                if wp not in {"MANDATORY_WEB", "OPTIONAL_WEB", "NO_WEB", "DEEP_RESEARCH"}:
                    wp = "MANDATORY_WEB" if data.get("search_queries") else "NO_WEB"
                rp = str(data.get("route_priority") or "").upper().strip()
                if rp not in {"IDENTITY", "CONVERSATION", "PERSONAL", "TASK", "TOOL"}:
                    rp = "TOOL" if wp != "NO_WEB" else "TASK"
                data["web_policy"] = wp
                data["route_priority"] = rp
                data["is_news"] = bool(data.get("is_news", False))
        except (json.JSONDecodeError, TypeError, ValueError):
            logger.warning("tool_router_invalid_json", raw=str(res)[:500])
            return ToolRoutingDecision(
                web_policy=WebSearchPolicy.NO_WEB,
                reasoning="Routing engine returned unparseable output — skipping web search.",
                route_priority=RoutePriority.TASK,
                confidence=0.3,
            )

        # Validate and build decision
        try:
            decision = ToolRoutingDecision(**data)

            if decision.search_queries:
                try:
                    decision.search_queries = _validate_search_queries(decision.search_queries)
                except ValueError as ve:
                    logger.warning("tool_router_search_queries_rejected", reason=str(ve))
                    # Fallback: generate a single clean query from the raw message
                    fallback_q = _build_search_query(message)
                    decision.search_queries = [fallback_q] if fallback_q else None

            logger.info(
                "tool_router_decision",
                intent="llm_evaluated",
                route=decision.route_priority.value,
                web_policy=decision.web_policy.value,
                confidence=decision.confidence,
            )
            return decision

        except Exception as e:
            logger.warning("tool_router_schema_error", error=str(e), raw=str(data)[:500])
            return ToolRoutingDecision(
                web_policy=WebSearchPolicy.OPTIONAL_WEB,
                reasoning="Routing engine schema error — defaulting to optional web.",
                route_priority=RoutePriority.TASK,
                confidence=0.3,
            )
