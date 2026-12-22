"""Regression unit tests covering critical, high, and medium production fixes."""

import asyncio
import os
from enum import Enum
from pathlib import Path

import pytest

os.environ.setdefault("APP_ENV", "development")


def test_ssrf_blocks_ipv4_mapped_and_invalid_ip():
    from backend.tools.web.ssrf_check import is_internal_ip

    assert is_internal_ip("::ffff:127.0.0.1") is True
    assert is_internal_ip("::ffff:169.254.169.254") is True
    assert is_internal_ip("not-an-ip") is True
    assert is_internal_ip("10.0.0.1") is True
    assert is_internal_ip("8.8.8.8") is False


def test_code_sandbox_fails_closed_by_default(monkeypatch):
    monkeypatch.delenv("ENABLE_DOCKER_SANDBOX", raising=False)
    from backend.tools.code_execution import CodeSandboxTool

    tool = CodeSandboxTool()
    res = asyncio.run(tool.execute(user_id="u1", task_id="t1", conversation_id="c1", request_id="r1", code="print(1)"))
    assert res.success is False
    assert res.error is not None


def test_semantic_analyzer_does_not_treat_short_queries_as_greetings():
    from backend.lystra.understanding.semantic_analyzer import SemanticAnalyzer

    sa = SemanticAnalyzer.__new__(SemanticAnalyzer)
    for query in ("news", "rain", "code", "help", "time"):
        assert sa._fast_classify(query) is None, f"'{query}' should not match greeting fast-path"
    assert sa._fast_classify("hi") is not None
    assert sa._fast_classify("hello") is not None


def test_tool_router_handles_enum_intent_values():
    from backend.tools.tool_router import ToolRouter

    class FakeIntent(Enum):
        GREETING = "greeting"

    class FakeSpeechAct(Enum):
        GREETING = "greeting"

    class FakeIntentObj:
        primary = FakeIntent.GREETING

    class FakeUnderstanding:
        intent = FakeIntentObj()
        speech_act = FakeSpeechAct.GREETING
        is_fallback = False

    router = ToolRouter(llm_gateway=None)
    decision = asyncio.run(router.route("hello there", understanding=FakeUnderstanding()))
    assert decision.web_policy.value == "NO_WEB"


def test_logger_redacts_secrets_and_preserves_token_metrics():
    from backend.observability.logger import redact_secrets

    out = redact_secrets(
        None,
        None,
        {
            "prompt_tokens": 120,
            "completion_tokens": 45,
            "total_tokens": 165,
            "cookie": "session=supersecret",
            "authorization": "Bearer eyJhbGciOiJIUzI1NiJ9.secret",
        },
    )
    assert out["prompt_tokens"] == 120
    assert out["completion_tokens"] == 45
    assert out["total_tokens"] == 165
    assert "supersecret" not in str(out["cookie"])
    assert "secret" not in str(out["authorization"])


def test_secret_scanner_detects_common_credentials():
    from backend.security.scanner import SecretScanner

    sample = "url=postgresql://admin:s3cr3tPass@db.example.com/app token=ghp_" + "a" * 36
    sanitized = SecretScanner.sanitize(sample)
    assert "s3cr3tPass" not in sanitized
    assert "ghp_" not in sanitized


def test_calculator_blocks_exponent_dos_and_evaluates_safely():
    from backend.tools.utility.calculator import CalculatorTool

    calc = CalculatorTool()
    ok = asyncio.run(calc.execute(user_id="u", task_id="t", conversation_id="c", request_id="r", expression="2 ** 10 + 5"))
    assert ok.success is True
    assert ok.data["result"] == 1029

    dos = asyncio.run(calc.execute(user_id="u", task_id="t", conversation_id="c", request_id="r", expression="9 ** 9 ** 9"))
    assert dos.success is False


def test_circuit_breaker_release_trial_prevents_half_open_wedge():
    from backend.llm.gateway import CircuitBreaker

    cb = CircuitBreaker(failure_threshold=1, recovery_timeout=-1.0)
    cb.record_failure()
    assert cb.state == "OPEN"
    assert cb.can_execute() is True
    assert cb.state == "HALF_OPEN"
    # While a trial is in flight, a concurrent caller is rejected
    assert cb.can_execute() is False
    # Releasing the trial allows the next caller to retry cleanly
    cb.release_trial()
    assert cb.can_execute() is True


def test_model_registry_excludes_embedding_model_from_chat():
    from backend.config import get_settings
    from backend.llm.model_router import ModelRegistry, ModelRouter, TaskType

    router = ModelRouter(ModelRegistry())
    embed_model = get_settings().OLLAMA_EMBEDDING_MODEL
    selected = router.select_model(TaskType.CHAT)
    fallback = router.get_fallback_model(selected)
    assert selected != embed_model
    assert fallback != embed_model


def test_requirements_txt_is_valid_utf8_without_null_bytes():
    raw = Path("backend/requirements.txt").read_bytes()
    assert b"\x00" not in raw
    text = raw.decode("utf-8")
    assert "passlib" not in text
    assert "python-magic-bin" not in text


def test_lystra_error_handler_and_config_cookie_flag():
    from backend.config import get_settings

    settings = get_settings()
    assert isinstance(settings.COOKIE_SECURE, bool)
    assert hasattr(settings, "MEMORY_ENCRYPTION_KEY")


def test_output_sanitizer_cleans_emoji_encoding_without_corrupting_urls_or_code():
    from backend.lystra.generation.output_sanitizer import sanitize_output_text

    sample = (
        "Forecast: 🌤%EF%B8%8F sunny.\n"
        "Rationale:* Clear skies.\n"
        "Link: https://example.com/a?x=%EF%B8%8F\n"
        "```python\ns = '%EF%B8%8F'\n```"
    )
    out = sanitize_output_text(sample)
    assert "🌤\ufe0f" in out
    assert "**Rationale:**" in out
    assert "https://example.com/a?x=%EF%B8%8F" in out
    assert "s = '%EF%B8%8F'" in out


def test_streaming_emoji_limiter_enforces_exact_budget():
    from backend.lystra.generation.emoji_controller import StreamingEmojiLimiter

    zero = StreamingEmojiLimiter(max_emojis=0)
    assert zero.filter_chunk("Hello! 😊🌤️") == "Hello! "

    two = StreamingEmojiLimiter(max_emojis=2)
    out = two.filter_chunk("Congrats! 🎉🚀") + two.filter_chunk(" Keep going! 🔥💯")
    assert "🎉" in out and "🚀" in out
    assert "🔥" not in out and "💯" not in out


def test_memory_pii_detector_blocks_sensitive_data_and_allows_normal_facts():
    from backend.lystra.memory.memory_extractor import MemoryExtractor

    ext = MemoryExtractor(llm_gateway=None)
    assert ext._contains_pii("Contact me at alice@example.com") is True
    assert ext._contains_pii("My PAN is ABCDE1234F") is True
    assert ext._contains_pii("My Aadhaar is 1234 5678 9012") is True
    assert ext._contains_pii("My API key is sk-abcdefghijklmnopqrstuvwx") is True
    assert ext._contains_pii("password=mySuperSecret123") is True
    assert ext._contains_pii("Use card 4111 1111 1111 1111") is True
    assert ext._contains_pii("I am a backend developer graduating in 2026.") is False
    assert ext._contains_pii("User is planning to pursue a Master's in Ireland.") is False


def test_ssrf_blocks_credentials_and_internal_ports():
    from backend.tools.web.ssrf_check import is_internal_ip, validate_url, InvalidURLError, SSRFBlockedError

    with pytest.raises(InvalidURLError):
        asyncio.run(validate_url("https://user:pass@example.com/"))
    with pytest.raises(SSRFBlockedError):
        asyncio.run(validate_url("http://example.com:6379/"))
    # NAT64 (64:ff9b::/96): allow public embedded IPv4, block loopback/metadata/private
    assert is_internal_ip("64:ff9b::75ef:4d4a") is False
    assert is_internal_ip("64:ff9b::127.0.0.1") is True
    assert is_internal_ip("64:ff9b::169.254.169.254") is True


def test_web_search_domain_normalization_and_shared_research_agent():
    from backend.tools.web.web_search import _normalize_domain
    from backend.tools.web.web_research_agent import WebResearchAgent

    assert _normalize_domain("https://www.bbc.com/news/world") == "bbc.com"
    assert _normalize_domain("https://reuters.com/tech") == "reuters.com"

    class DummyTool:
        def __init__(self):
            self.closed = False
        async def aclose(self):
            self.closed = True

    shared = DummyTool()
    agent = WebResearchAgent(llm_gateway=None, search_tool=shared)
    asyncio.run(agent.aclose())
    assert shared.closed is False


def test_pricing_geo_context_and_firecrawl_payloads():
    from backend.tools.web.web_search import (
        WebSearchTool,
        _extract_price_window,
        _has_price_signal,
        resolve_geo_context,
    )

    in_geo = resolve_geo_context(user_tz="Asia/Kolkata", user_location="Bengaluru, Karnataka, India")
    assert in_geo["country"] == "in"
    assert in_geo["country_upper"] == "IN"
    assert in_geo["lang_locale"] == "en-IN"
    assert in_geo["currency"] == "INR"
    assert in_geo["ddgs_region"] == "in-en"
    assert in_geo["location"] == "Bengaluru, Karnataka, India"

    ie_geo = resolve_geo_context(user_tz="Europe/Dublin")
    assert ie_geo["country"] == "ie"
    assert ie_geo["currency"] == "EUR"

    fc_search = WebSearchTool._build_firecrawl_search_payload("Sample product price India", 3, in_geo, wait_ms=2500)
    assert fc_search["country"] == "IN"
    assert fc_search["scrapeOptions"]["waitFor"] == 2500
    assert fc_search["scrapeOptions"]["onlyMainContent"] is True
    assert fc_search["scrapeOptions"]["location"] == {"country": "IN", "languages": ["en-IN"]}

    fc_extract = WebSearchTool._build_firecrawl_price_extract_payload("https://example.com/item", in_geo, wait_ms=2500)
    assert fc_extract["formats"][0]["type"] == "json"
    assert fc_extract["waitFor"] == 2500
    assert "current_price" in fc_extract["formats"][0]["schema"]["properties"]

    assert _has_price_signal("Now ₹79,900 inclusive of taxes") is True
    assert _has_price_signal("Buy at best price online") is False
    window = _extract_price_window("Intro\n" + ("Filler line\n" * 200) + "Offer: ₹1,299 only\nIn Stock", max_chars=200)
    assert "₹1,299" in window


def test_jina_reader_blocks_ssrf_targets():
    from backend.tools.web.web_search import WebSearchTool

    tool = WebSearchTool.__new__(WebSearchTool)
    tool.settings = type("S", (), {"JINA_API_KEY": None})()
    tool.http_client = None
    assert asyncio.run(tool._fetch_jina_reader("http://127.0.0.1:8000/secret")) == ""
    assert asyncio.run(tool._fetch_jina_reader("http://169.254.169.254/latest/meta-data/")) == ""


def test_blocked_login_wall_domains_filter():
    from backend.tools.web.web_search import _is_blocked_domain

    for url in (
        "https://www.facebook.com/groups/bengaluru-milk-prices",
        "https://m.facebook.com/page",
        "https://instagram.com/p/abc",
        "https://x.com/user/status/123",
        "https://twitter.com/user",
        "https://www.linkedin.com/posts/abc",
        "https://in.pinterest.com/pin/123",
    ):
        assert _is_blocked_domain(url) is True, f"Expected blocked: {url}"

    for url in (
        "https://askbengaluru.com/ksrtc-fares",
        "https://www.bighaat.com/nandini-milk-price",
        "https://example.com/about-x.com-history",
    ):
        assert _is_blocked_domain(url) is False, f"Expected allowed: {url}"


def test_memory_recall_typo_and_ranker_bypass():
    from backend.lystra.memory.memory_retriever import MemoryRetriever
    from backend.lystra.memory.schemas import MemoryObject, MemoryStatus, MemorySource, MemoryType

    class FakeStorage:
        async def fetch_active_memories(self, user_id):
            return [
                MemoryObject(
                    id="m1",
                    user_id=user_id,
                    type=MemoryType.IDENTITY_NAME,
                    key="name",
                    value="User's name is Alex.",
                    importance=0.95,
                    confidence=0.95,
                    source=MemorySource.EXPLICIT,
                    status=MemoryStatus.ACTIVE,
                )
            ]

        async def touch_last_used(self, ids):
            return None

    class CountingRanker:
        def __init__(self):
            self.calls = 0

        async def rank_for_context(self, req, candidates):
            self.calls += 1
            return candidates

    retriever = MemoryRetriever(llm_gateway=None, storage_backend=FakeStorage())
    ranker = CountingRanker()
    retriever.ranker = ranker

    for q in (
        "what you now about me",
        "what do you know about me",
        "do you now my name",
        "who am i",
        "tell me about myself",
    ):
        assert retriever._is_recall_self_query(q) is True, f"Expected recall=True: {q}"

    for q in ("what is the price of milk", "weather today", "write a python script"):
        assert retriever._is_recall_self_query(q) is False, f"Expected recall=False: {q}"

    results = asyncio.run(retriever.retrieve_useful_context("u1", "what you now about me"))
    assert len(results) == 1
    assert ranker.calls == 0


def test_memory_storage_pii_gate_and_formatter_no_double_prefix():
    from backend.lystra.memory.memory_manager import DBMemoryStorage
    from backend.lystra.memory.memory_formatter import MemoryFormatter
    from backend.lystra.memory.schemas import MemoryObject, MemorySource, MemoryStatus, MemoryType

    storage = DBMemoryStorage.__new__(DBMemoryStorage)
    for bad in (
        "User's email is alice@example.com",
        "User key is tvly-abcdefghijklmnop",
        "User key is fc-0123456789abcdef01234567",
        "User phone is +91 9876543210",
    ):
        mem = MemoryObject(
            id="m1",
            user_id="u1",
            type=MemoryType.CONTEXT,
            key="k",
            value=bad,
            importance=0.8,
            confidence=0.9,
            source=MemorySource.EXPLICIT,
            status=MemoryStatus.ACTIVE,
        )
        with pytest.raises(ValueError):
            asyncio.run(storage.add_memory(mem))
        with pytest.raises(ValueError):
            asyncio.run(storage.update_memory(mem))

    fmt = MemoryFormatter().format_memories_for_prompt([
        MemoryObject(
            id="m2",
            user_id="u1",
            type=MemoryType.IDENTITY_NAME,
            key="name",
            value="User's name is Alex.",
            importance=0.95,
            confidence=0.95,
            source=MemorySource.EXPLICIT,
            status=MemoryStatus.ACTIVE,
        )
    ])
    assert fmt == "- User's name is Alex."


def test_memory_consolidation_preserves_explicit_and_blocks_pii():
    from backend.lystra.memory.memory_updater import MemoryUpdater
    from backend.lystra.memory.schemas import MemoryObject, MemorySource, MemoryStatus, MemoryType

    class FakeLLM:
        def __init__(self, reply):
            self.reply = reply

        async def chat(self, *args, **kwargs):
            return self.reply

        async def embed(self, text):
            return [0.1, 0.2]

    class FakeStorage:
        def __init__(self):
            self.added = []
            self.superseded = []

        async def add_memory(self, mem):
            self.added.append(mem)

        async def bulk_supersede_memories(self, user_id, ids):
            self.superseded.append((user_id, list(ids)))

    mems = [
        MemoryObject(
            id=f"m{i}",
            user_id="u1",
            type=MemoryType.PREFERENCE,
            key=f"k{i}",
            value=f"User prefers option {i}.",
            importance=0.8,
            confidence=0.9,
            source=MemorySource.EXPLICIT,
            status=MemoryStatus.ACTIVE,
        )
        for i in range(3)
    ]

    updater = MemoryUpdater()
    store_ok = FakeStorage()
    asyncio.run(updater.consolidate_memories(mems, store_ok, FakeLLM('{"consolidated": "User prefers concise options."}')))
    assert len(store_ok.added) == 1
    assert store_ok.added[0].source == MemorySource.EXPLICIT
    assert store_ok.superseded == [("u1", ["m0", "m1", "m2"])]

    # Reset statuses and confirm PII consolidated text is blocked
    for m in mems:
        m.status = MemoryStatus.ACTIVE
    store_pii = FakeStorage()
    asyncio.run(updater.consolidate_memories(mems, store_pii, FakeLLM('{"consolidated": "Contact user at secret@example.com"}')))
    assert store_pii.added == []
    assert store_pii.superseded == []




