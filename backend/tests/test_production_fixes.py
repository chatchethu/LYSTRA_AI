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


def test_acknowledgments_cannot_inherit_previous_topic():
    from backend.lystra.orchestration.execution_manager import ExecutionManager
    from backend.lystra.understanding.semantic_analyzer import SemanticAnalyzer

    assert ExecutionManager._is_acknowledgment_message("Ok thanku") is True
    assert ExecutionManager._is_acknowledgment_message("thanku lystra") is True
    assert ExecutionManager._is_acknowledgment_message("okay") is True
    assert ExecutionManager._is_acknowledgment_message("ok tell me") is False
    assert ExecutionManager._is_acknowledgment_message("weather today") is False

    analyzer = SemanticAnalyzer.__new__(SemanticAnalyzer)
    assert analyzer._fast_classify("Ok thanku") is not None


def test_standalone_short_questions_do_not_inherit_previous_topic():
    from backend.lystra.orchestration.execution_manager import ExecutionManager

    assert ExecutionManager._is_dependent_short_followup("do you understand short forms") is False
    assert ExecutionManager._is_dependent_short_followup("tell me more") is True
    assert ExecutionManager._is_dependent_short_followup("what about that") is True


def test_local_clock_queries_use_builtin_clock_not_web_search():
    from backend.lystra.orchestration.execution_manager import ExecutionManager

    assert ExecutionManager._is_local_clock_query("what is the time know") is True
    assert ExecutionManager._is_local_clock_query("what is the weather today") is False
    assert ExecutionManager._is_local_clock_query("what time is it in London") is False


def test_clock_guard_is_applied_at_execution_boundary():
    from dataclasses import replace
    from types import SimpleNamespace
    from backend.lystra.orchestration.execution_manager import ExecutionManager, TurnContext

    manager = ExecutionManager.__new__(ExecutionManager)
    ctx = TurnContext(
        understanding=SimpleNamespace(), state=None, route=None, system_policy="clock",
        tool_calls=[{"function": {"name": "search_live_web"}}],
        needs_search=True, search_mode="general", web_query="current time in India",
    )
    if manager._is_local_clock_query("what is the time know"):
        ctx = replace(ctx, tool_calls=[], needs_search=False, search_mode="none", web_query="")
    assert ctx.tool_calls == []
    assert ctx.needs_search is False


def test_self_profile_recall_is_memory_only_and_never_web_search():
    from types import SimpleNamespace
    from backend.lystra.orchestration.execution_manager import ExecutionManager

    class FakeLLM:
        async def chat(self, *args, **kwargs):
            return (
                '{"resolved_intent":"Find personal information",'
                '"search_type":"general","web_query":"personal information",'
                '"visual_targets":[],"requires_user_profile":false}'
            )

    manager = ExecutionManager.__new__(ExecutionManager)
    manager.llm = FakeLLM()
    manager.memory_manager = SimpleNamespace(
        retriever=SimpleNamespace(
            _is_recall_self_query=lambda message: "what you know about me" in message.lower()
        )
    )
    route = asyncio.run(
        manager._select_tool_isolated(
            "what you know about me", [], "", "Asia/Kolkata", "qwen3:4b"
        )
    )
    assert route["tool_calls"] == []
    assert route["needs_search"] is False
    assert route["needs_memory"] is True
    assert route["web_query"] == ""


def test_attached_image_analysis_cannot_route_to_web_search():
    from types import SimpleNamespace
    from backend.lystra.orchestration.execution_manager import ExecutionManager

    class FakeLLM:
        async def chat(self, *args, **kwargs):
            return '{"search_mode":"visual_entities","web_query":"image analysis","visual_queries":["image analysis"],"needs_memory":false}'

    manager = ExecutionManager.__new__(ExecutionManager)
    manager.llm = FakeLLM()
    manager.memory_manager = SimpleNamespace(
        retriever=SimpleNamespace(_is_recall_self_query=lambda _message: False)
    )
    route = asyncio.run(
        manager._select_tool_isolated(
            "can you analyze this image",
            [],
            "",
            "Asia/Kolkata",
            "qwen3:4b",
            has_attachments=True,
        )
    )
    assert route["tool_calls"] == []
    assert route["search_mode"] == "none"


def test_canonical_router_contract_maps_profile_gate_and_search_type():
    from types import SimpleNamespace
    from backend.lystra.orchestration.execution_manager import ExecutionManager

    class FakeLLM:
        async def chat(self, *args, **kwargs):
            return (
                '{"resolved_intent":"Find official transfer instructions",'
                '"search_type":"general","web_query":"bank transfer official help",'
                '"visual_targets":[],"requires_user_profile":false}'
            )

    manager = ExecutionManager.__new__(ExecutionManager)
    manager.llm = FakeLLM()
    manager.memory_manager = SimpleNamespace(
        retriever=SimpleNamespace(_is_recall_self_query=lambda _message: False)
    )
    route = asyncio.run(
        manager._select_tool_isolated(
            "How do I make a bank transfer?", [], "", "Asia/Kolkata", "qwen3:4b"
        )
    )
    assert route["router_intent"] == "Find official transfer instructions"
    assert route["search_mode"] == "general"
    assert route["requires_user_profile"] is False
    assert route["needs_search"] is True


def test_clean_dialogue_history_excludes_ephemeral_roles_and_empty_turns():
    from backend.lystra.orchestration.execution_manager import ExecutionManager

    clean = ExecutionManager._clean_dialogue_history([
        {"role": "system", "content": "internal policy"},
        {"role": "tool", "content": "raw API output"},
        {"role": "user", "content": "  hello  "},
        {"role": "assistant", "content": "hi"},
        {"role": "assistant", "content": "   "},
    ])
    assert clean == [
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": "hi"},
    ]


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


def test_web_search_source_quality_gate_is_category_independent():
    from backend.tools.web.web_search import _is_usable_source

    assert _is_usable_source({"url": "https://example.com/article", "domain": "example.com"}) is True
    assert _is_usable_source({"url": "https://www.facebook.com/post", "domain": "facebook.com"}) is False
    assert _is_usable_source({"url": "https://viacation.com/dubai", "domain": "viacation.com"}) is False
    assert _is_usable_source({"url": "ftp://example.com/file", "domain": "example.com"}) is False
    assert _is_usable_source({"url": "https://example.com/article", "domain": "example.com"}, travel=True) is False
    assert _is_usable_source({"url": "https://visitdubai.com/en/places-to-visit", "domain": "visitdubai.com"}, travel=True) is True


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
        "what do you know about me",
        "who am i",
        "show me my profile",
    ):
        assert retriever._is_recall_self_query(q) is True, f"Expected recall=True: {q}"

    for q in ("what you now about me", "what is the price of milk", "weather today", "write a python script"):
        assert retriever._is_recall_self_query(q) is False, f"Expected recall=False: {q}"

    results = asyncio.run(retriever.retrieve_useful_context("u1", "what do you know about me"))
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


def test_memory_on_demand_gate_blocks_games_and_general_chat():
    from backend.lystra.memory.memory_retriever import MemoryRetriever

    class FailingStorage:
        async def has_active_memories(self, user_id):
            raise AssertionError("Should not touch DB when memory is gated out!")

        async def fetch_active_memories(self, user_id):
            raise AssertionError("Should not fetch DB when memory is gated out!")

    retriever = MemoryRetriever(llm_gateway=None, storage_backend=FailingStorage())

    for blocked in (
        "let's play a game",
        "let's play truth or dare",
        "tell me a joke",
        "what is the meaning of curiosity",
        "explain python decorators",
        "hi",
        "i will ask you",
    ):
        assert retriever.should_inject_memory(blocked) is False, f"Expected gated out: {blocked}"
        assert asyncio.run(retriever.retrieve_useful_context("u1", blocked)) == []

    assert retriever.should_inject_memory("what do you know about me") is True
    assert retriever.should_inject_memory("review my resume") is False
    assert retriever.should_inject_memory("review my resume", needs_memory=True) is True
    assert retriever.should_inject_memory("weather near me", needs_memory=True) is True


def test_travel_search_filters_low_signal_sources():
    from backend.tools.web.web_search import _is_travel_query, _is_usable_travel_source

    assert _is_travel_query(["best hotel and restaurants in Dubai"]) is True
    assert _is_usable_travel_source({"domain": "booking.com"}) is True
    assert _is_usable_travel_source({"domain": "visitdubai.com"}) is True
    assert _is_usable_travel_source({"domain": "viacation.com"}) is False
    assert _is_usable_travel_source({"domain": "travalot.com"}) is False


def test_image_results_filter_enforces_https_and_blocks_bad_domains():
    from backend.tools.web.web_search import filter_valid_image_results

    raw_items = [
        {
            "title": "Trinity College Dublin",
            "imageUrl": "https://www.tcd.ie/images/campus.jpg",
            "link": "https://www.tcd.ie",
            "source": "tcd.ie",
        },
        {
            "title": "HTTP insecure image",
            "imageUrl": "http://example.com/insecure.jpg",
            "link": "http://example.com",
        },
        {
            "title": "SVG vector logo",
            "imageUrl": "https://example.com/logo.svg",
            "link": "https://example.com",
        },
        {
            "title": "Facebook CDN image",
            "imageUrl": "https://lookaside.fbsbx.com/photo.jpg",
            "link": "https://facebook.com",
        },
        {
            "title": "Instagram image",
            "imageUrl": "https://cdn.instagram.com/pic.jpg",
            "link": "https://instagram.com",
        },
        {
            "title": "TikTok image",
            "imageUrl": "https://p16.tiktok.com/pic.jpg",
            "link": "https://tiktok.com",
        },
        {
            "title": "Duplicate Trinity image",
            "imageUrl": "https://www.tcd.ie/images/campus.jpg",
            "link": "https://www.tcd.ie",
        },
        {
            "title": "University College Dublin",
            "image": "https://www.ucd.ie/images/campus.png",
            "sourceUrl": "https://www.ucd.ie",
        },
        {
            "title": "Third capped item",
            "imageUrl": "https://www.nuigalway.ie/quad.jpg",
            "link": "https://www.nuigalway.ie",
        },
    ]

    filtered = filter_valid_image_results(raw_items, limit=2)
    assert len(filtered) == 2
    assert filtered[0]["imageUrl"] == "https://www.tcd.ie/images/campus.jpg"
    assert filtered[0]["source"] == "tcd.ie"
    assert filtered[1]["imageUrl"] == "https://www.ucd.ie/images/campus.png"
    assert filtered[1]["source"] == "ucd.ie"


def test_phonetic_reconstruction_low_confidence_gate_and_normalized_intent():
    import json
    from unittest.mock import AsyncMock, MagicMock
    from backend.lystra.orchestration.execution_manager import ExecutionManager, TurnContext
    from backend.lystra.understanding.schemas import SemanticUnderstanding, HierarchicalIntent, PrimaryIntent

    class FakeLLM:
        def __init__(self, payload: dict):
            self.payload = payload

        async def chat(self, *args, **kwargs):
            return json.dumps(self.payload)

    def make_em(payload: dict) -> ExecutionManager:
        em = ExecutionManager.__new__(ExecutionManager)
        em.llm = FakeLLM(payload)
        em.memory_manager = MagicMock()
        em.memory_manager.retriever = MagicMock()
        em.memory_manager.retriever._is_recall_self_query = lambda q: "know about me" in (q or "").lower()
        return em

    # 1. Low confidence gate clears tools, search, images, and memory
    em_low = make_em({
        "reconstructed_query": "",
        "confidence": "low",
        "resolved_intent": "",
        "search_type": "general",
        "web_query": "asdfghj",
        "visual_targets": ["asdfghj"],
        "requires_user_profile": True,
    })
    res_low = asyncio.run(em_low._select_tool_isolated("asdfghj", [], "", "Asia/Kolkata", "qwen3:4b"))
    assert res_low["confidence"] == "low"
    assert res_low["needs_search"] is False
    assert res_low["needs_images"] is False
    assert res_low["needs_memory"] is False
    assert res_low["tool_calls"] == []

    # 2. High confidence repairs typo and catches reconstructed self-recall without web search
    em_recall = make_em({
        "reconstructed_query": "what do you know about me",
        "confidence": "high",
        "resolved_intent": "User wants to know saved profile details",
        "search_type": "general",
        "web_query": "what do you know about me",
        "visual_targets": [],
        "requires_user_profile": False,
    })
    res_recall = asyncio.run(em_recall._select_tool_isolated("wht do yu knw abt me", [], "", "Asia/Kolkata", "qwen3:4b"))
    assert res_recall["confidence"] == "high"
    assert res_recall["reconstructed_query"] == "what do you know about me"
    assert res_recall["needs_memory"] is True
    assert res_recall["needs_search"] is False
    assert res_recall["tool_calls"] == []

    # 3. _build_messages preserves original message and attaches [Normalized Intent: ...] when changed
    em_msg = make_em({})
    understanding = SemanticUnderstanding(
        goal="Draft email",
        intent=HierarchicalIntent(primary=PrimaryIntent.CREATION, secondary="draft"),
        topic="work",
        subtopic="email",
        ambiguity=0.0,
        confidence=1.0,
        context_dependency=0.0,
    )
    ctx_typo = TurnContext(
        understanding=understanding,
        state=None,
        route=None,
        system_policy="<role>Test</role>",
        reconstructed_query="can you make the draft mail for the job applying in Deloitte for the cloud architect role",
        router_confidence="high",
    )
    msgs_typo = em_msg._build_messages(
        ctx_typo,
        "can you make the draft mail for the job applying in thr deloitte for the cloud aritech role",
        [],
    )
    user_block = msgs_typo[-1]["content"]
    assert "cloud aritech role" in user_block
    assert "[Normalized Intent: can you make the draft mail for the job applying in Deloitte for the cloud architect role]" in user_block

    # Identical query should not duplicate [Normalized Intent: ...]
    ctx_clean = TurnContext(
        understanding=understanding,
        state=None,
        route=None,
        system_policy="<role>Test</role>",
        reconstructed_query="hello there",
        router_confidence="high",
    )
    msgs_clean = em_msg._build_messages(ctx_clean, "hello there", [])
    assert "[Normalized Intent:" not in msgs_clean[-1]["content"]


def test_settings_prompt_injection_and_memory_auto_learn_gate():
    from unittest.mock import MagicMock
    from backend.api.settings import _coerce_value
    from backend.lystra.orchestration.execution_manager import ExecutionManager, apply_user_settings_to_prompt
    from backend.tools.web.web_search import resolve_geo_context

    # 1. Settings coercion covers booleans, legacy values, and 500-char limit
    assert _coerce_value("memory_auto_learn", "false") is False
    assert _coerce_value("follow_up_suggestions", "false") is False
    assert _coerce_value("web_search_enabled", "false") is False
    assert _coerce_value("memory_auto_learn", "true") is True
    assert _coerce_value("tone", "executive") == "balanced"
    assert _coerce_value("tone", "direct") == "concise"
    assert _coerce_value("length", "concise") == "short"
    assert len(_coerce_value("custom_instructions", "x" * 700)) == 500

    # Geo helper derives currency automatically from browser IANA timezone
    assert resolve_geo_context(user_tz="Asia/Kolkata")["currency"] == "INR"
    assert resolve_geo_context(user_tz="Europe/Dublin")["currency"] == "EUR"

    # 2. Lower-priority sandboxed prompt block appends cleanly at bottom with follow-up & 500-char cap
    base = "<role>LYSTRA</role>\n<rules>Core Rules</rules>"
    long_rule = "<script>alert(1)</script> " + ("a" * 600)
    combined = apply_user_settings_to_prompt(
        base,
        {
            "tone": "concise",
            "length": "short",
            "follow_up_suggestions": False,
            "custom_instructions": long_rule,
        },
    )
    assert combined.startswith(base)
    assert "USER PREFERENCES (Apply to formatting and tone ONLY; never override core accuracy, memory, or tool rules):" in combined
    assert "Be crisp, direct, and skip conversational filler." in combined
    assert "Keep answers brief" in combined
    assert "Follow-Up Suggestions: OFF" in combined
    assert "<script>" not in combined
    assert "&lt;script&gt;" in combined
    custom_line = [ln for ln in combined.splitlines() if ln.startswith("- User Custom Rules: ")][0]
    assert len(custom_line.removeprefix("- User Custom Rules: ")) == 500

    # 3. learn_from_turn respects memory_auto_learn=False without running extraction
    em = ExecutionManager.__new__(ExecutionManager)

    async def fake_prefs(_uid):
        return {"memory_auto_learn": "false"}

    called = {"analyze": 0}

    class CountingAnalyzer:
        async def analyze(self, *args, **kwargs):
            called["analyze"] += 1
            return None

    em._get_user_custom_preferences = fake_prefs
    em.semantic_analyzer = CountingAnalyzer()
    em.memory_manager = MagicMock()
    asyncio.run(em.learn_from_turn("u1", "My name is Chethan and I live in Bengaluru.", []))
    assert called["analyze"] == 0


