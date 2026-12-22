import json
import re
import base64
import asyncio
from typing import AsyncGenerator
import httpx
from structlog import get_logger

from backend.config import get_settings
from backend.llm.gateway import LLMProvider

logger = get_logger()
settings = get_settings()



class OllamaProvider(LLMProvider):
    def __init__(self):
        self.base_url = settings.OLLAMA_BASE_URL.rstrip("/")
        self._client: httpx.AsyncClient | None = None
        self._client_loop: asyncio.AbstractEventLoop | None = None

    def _get_client(self, timeout: float = 500.0) -> httpx.AsyncClient:
        """Reuse a persistent AsyncClient bound to the current running event loop."""
        loop = asyncio.get_running_loop()
        if (
            self._client is None
            or self._client.is_closed
            or self._client_loop is not loop
            or (self._client_loop is not None and self._client_loop.is_closed())
        ):
            self._client = httpx.AsyncClient(timeout=timeout)
            self._client_loop = loop
        return self._client

    async def aclose(self) -> None:
        if self._client is not None and not self._client.is_closed:
            try:
                await self._client.aclose()
            except Exception:
                pass
        self._client = None
        self._client_loop = None

    def _build_messages(self, messages: list[dict]) -> list[dict]:
        """Pass messages through as-is — system prompt is built by the intelligence layer."""
        return messages

    def _build_options(self, kwargs: dict) -> dict:
        """Extract Ollama options (temperature, top_p, repeat_penalty, etc.) from kwargs."""
        options: dict = {}
        for key in ("temperature", "top_p", "top_k", "num_predict", "stop", "repeat_penalty", "num_ctx"):
            if key in kwargs:
                options[key] = kwargs.pop(key)
        # Keep one uniform context window across calls so Ollama never destroys/reloads the hot runner
        options.setdefault("num_ctx", 4096)
        return options

    async def _retry(self, func, *args, max_attempts: int = 3, **kwargs):
        for attempt in range(max_attempts):
            try:
                return await func(*args, **kwargs)
            except httpx.RequestError as e:
                if attempt == max_attempts - 1:
                    logger.error("ollama_request_failed", error=str(e), attempt=attempt)
                    raise
                wait = 2 ** attempt
                logger.warning("ollama_retry", attempt=attempt, wait=wait, error=str(e))
                await asyncio.sleep(wait)

    async def chat(self, messages: list[dict], model: str | None = None, **kwargs) -> str:
        model = model or settings.OLLAMA_CHAT_MODEL
        think = kwargs.pop("think", False if model.lower().startswith("qwen3") else None)
        options = self._build_options(kwargs)
        full_messages = self._build_messages(messages)

        payload = {
            "model": model,
            "messages": full_messages,
            "stream": False,
            "keep_alive": "30m",
            **({"think": think} if think is not None else {}),
            **({"options": options} if options else {}),
        }
        
        if "format" in kwargs:
            payload["format"] = kwargs["format"]

        async def _make_request():
            logger.info("ollama_chat", model=model, messages_count=len(full_messages))
            client = self._get_client(timeout=500.0)
            response = await client.post(f"{self.base_url}/api/chat", json=payload)
            response.raise_for_status()
            result = response.json()

            # Phase 60: Token Telemetry
            from backend.observability.logger import llm_usage_var
            llm_usage_var.set({
                "prompt_tokens": result.get("prompt_eval_count"),
                "completion_tokens": result.get("eval_count"),
            })

            return result["message"]["content"]

        return await self._retry(_make_request, max_attempts=2)

    async def stream_with_tools(
        self,
        messages: list[dict],
        tools: list[dict],
        model: str | None = None,
        **kwargs,
    ) -> AsyncGenerator[dict, None]:
        """
        Stream a chat turn from Ollama with native function/tool calling enabled.
        Yields structured dicts:
          - {"type": "content", "content": str}
          - {"type": "tool_calls", "tool_calls": list[dict]}
          - {"type": "done"}
        """
        model = model or settings.OLLAMA_CHAT_MODEL
        think = kwargs.pop("think", False if model.lower().startswith("qwen3") else None)
        options = self._build_options(kwargs)
        full_messages = self._build_messages(messages)

        payload = {
            "model": model,
            "messages": full_messages,
            "tools": tools,
            "stream": True,
            "keep_alive": "30m",
            **({"think": think} if think is not None else {}),
            **({"options": options} if options else {}),
        }

        logger.info("ollama_stream_with_tools", model=model, messages_count=len(full_messages), tools_count=len(tools))
        collected_tool_calls: list[dict] = []
        raw_content_parts: list[str] = []

        client = self._get_client(timeout=500.0)
        async with client.stream("POST", f"{self.base_url}/api/chat", json=payload) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.strip():
                    continue
                try:
                    data = json.loads(line)
                except json.JSONDecodeError:
                    continue
                msg = data.get("message") or {}
                tcs = msg.get("tool_calls") or []
                if tcs:
                    collected_tool_calls.extend(tcs)
                content = msg.get("content") or ""
                if content:
                    raw_content_parts.append(content)
                    yield {"type": "content", "content": content}
                if data.get("done"):
                    from backend.observability.logger import llm_usage_var
                    llm_usage_var.set({
                        "prompt_tokens": data.get("prompt_eval_count"),
                        "completion_tokens": data.get("eval_count"),
                    })
                    break

        # Fallback: recover raw <tool_call>{...}</tool_call> blocks if a model emits XML instead of structured tool_calls
        if not collected_tool_calls and raw_content_parts:
            full_text = "".join(raw_content_parts)
            for match in re.finditer(r"<tool_call>\s*(\{[\s\S]*?\})\s*</tool_call>", full_text, flags=re.IGNORECASE):
                try:
                    parsed = json.loads(match.group(1))
                    fn_name = parsed.get("name") or (parsed.get("function") or {}).get("name")
                    fn_args = parsed.get("arguments")
                    if fn_args is None and isinstance(parsed.get("function"), dict):
                        fn_args = parsed["function"].get("arguments")
                    if fn_name:
                        collected_tool_calls.append({"function": {"name": fn_name, "arguments": fn_args or {}}})
                except Exception:
                    continue

        if collected_tool_calls:
            yield {"type": "tool_calls", "tool_calls": collected_tool_calls}
        yield {"type": "done"}

    async def stream(
        self, messages: list[dict], model: str | None = None, **kwargs
    ) -> AsyncGenerator[str, None]:
        model = model or settings.OLLAMA_CHAT_MODEL
        think = kwargs.pop("think", False if model.lower().startswith("qwen3") else None)
        options = self._build_options(kwargs)
        full_messages = self._build_messages(messages)

        payload = {
            "model": model,
            "messages": full_messages,
            "stream": True,
            "keep_alive": "30m",
            **({"think": think} if think is not None else {}),
            **({"options": options} if options else {}),
        }

        # Pass format if specified (e.g., format="json" for structured output)
        if "format" in kwargs:
            payload["format"] = kwargs["format"]

        logger.info("ollama_stream", model=model, messages_count=len(full_messages))
        
        max_attempts = 2
        yielded_any = False
        for attempt in range(max_attempts):
            try:
                client = self._get_client(timeout=500.0)
                async with client.stream(
                    "POST", f"{self.base_url}/api/chat", json=payload
                ) as response:
                    if response.status_code >= 400:
                        err_body = (await response.aread()).decode("utf-8", errors="replace")[:500]
                        logger.warning(
                            "ollama_stream_http_error",
                            model=model,
                            status=response.status_code,
                            body=err_body,
                        )
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        if not line.strip():
                            continue
                        try:
                            data = json.loads(line)
                            content = data.get("message", {}).get("content", "")
                            if content:
                                yielded_any = True
                                yield content
                            if data.get("done"):
                                from backend.observability.logger import llm_usage_var
                                llm_usage_var.set({
                                    "prompt_tokens": data.get("prompt_eval_count"),
                                    "completion_tokens": data.get("eval_count")
                                })
                                break
                        except json.JSONDecodeError:
                            logger.warning("ollama_stream_json_error", line=line)
                            continue
                break
            except httpx.RequestError as e:
                if yielded_any or attempt == max_attempts - 1:
                    logger.error(
                        "ollama_stream_failed",
                        error=str(e),
                        attempt=attempt,
                        yielded_any=yielded_any,
                    )
                    raise
                wait = 2 ** attempt
                logger.warning("ollama_retry_stream", attempt=attempt, wait=wait, error=str(e))
                await asyncio.sleep(wait)

    async def embed(self, text: str, model: str | None = None, **kwargs) -> list[float]:
        model = model or settings.OLLAMA_EMBEDDING_MODEL
        payload = {"model": model, "prompt": text, "keep_alive": "30m"}

        async def _make_request():
            client = self._get_client(timeout=500.0)
            response = await client.post(f"{self.base_url}/api/embeddings", json=payload)
            response.raise_for_status()
            return response.json()["embedding"]

        return await self._retry(_make_request, max_attempts=2)

    async def vision(self, prompt: str, image_data: bytes, model: str | None = None, **kwargs) -> str:
        model = model or settings.OLLAMA_VISION_MODEL
        base64_image = base64.b64encode(image_data).decode("utf-8")

        payload = {
            "model": model,
            "messages": [
                {"role": "user", "content": prompt, "images": [base64_image]}
            ],
            "stream": False,
            "keep_alive": "30m",
        }

        async def _make_request():
            client = self._get_client(timeout=500.0)
            response = await client.post(f"{self.base_url}/api/chat", json=payload)
            response.raise_for_status()
            return response.json()["message"]["content"]

        return await self._retry(_make_request, max_attempts=2)

    async def health_check(self) -> bool:
        try:
            client = self._get_client(timeout=5.0)
            response = await client.get(f"{self.base_url}/api/tags", timeout=5.0)
            return response.status_code == 200
        except Exception:
            return False
