import asyncio
import json
import structlog
from typing import AsyncGenerator
import redis.asyncio as redis

logger = structlog.get_logger(__name__)


async def stream_events(
    redis_client: redis.Redis,
    stream_key: str,
    last_event_id: str = "0-0",
    timeout_ms: int = 15000,
    request_id: str = None,
    max_idle_seconds: int = 180,
) -> AsyncGenerator[str, None]:
    """
    Reads from a Redis Stream and yields SSE formatted strings.
    Phase 44: Redis Streams with Last-Event-ID support and bounded idle timeout.
    """
    current_id = last_event_id if last_event_id else "0-0"
    idle_seconds = 0.0
    block_seconds = max(1.0, timeout_ms / 1000.0)

    while True:
        try:
            # XREAD block for events
            # Format: [[stream_key, [(msg_id, {fields}), ...]]]
            response = await redis_client.xread(
                streams={stream_key: current_id},
                count=10,
                block=timeout_ms,
            )

            if not response:
                idle_seconds += block_seconds
                if idle_seconds >= max_idle_seconds:
                    logger.warning(
                        "sse_stream_idle_timeout",
                        stream_key=stream_key,
                        request_id=request_id,
                        idle_seconds=idle_seconds,
                    )
                    payload = {"error": "Stream timed out waiting for response."}
                    yield f"event: run.failed\ndata: {json.dumps(payload)}\n\n"
                    yield "data: [DONE]\n\n"
                    return
                # Send keep-alive comment while waiting
                yield ": keepalive\n\n"
                continue

            matched_event = False
            for stream_name, messages in response:
                for msg_id, fields in messages:
                    current_id = msg_id

                    event_type = fields.get("event_type", "unknown")
                    payload_str = fields.get("payload", "{}")
                    msg_request_id = fields.get("request_id")
                    conv_id = fields.get("conversation_id")

                    if request_id and msg_request_id and request_id != msg_request_id:
                        continue

                    matched_event = True
                    idle_seconds = 0.0

                    try:
                        payload = json.loads(payload_str)
                        if isinstance(payload, dict) and conv_id:
                            payload["conversation_id"] = conv_id
                    except (json.JSONDecodeError, TypeError):
                        payload = {}

                    # Reconstruct CanonicalEvent to output SSE
                    # Use the Redis stream msg_id as the SSE id
                    sse_lines = [
                        f"id: {msg_id}",
                        f"event: {event_type}",
                        f"data: {json.dumps(payload)}\n\n",
                    ]
                    yield "\n".join(sse_lines)

                    if event_type in ["run.completed", "run.failed", "run.cancelled"]:
                        # Also send [DONE] standard
                        yield "data: [DONE]\n\n"
                        return

            if not matched_event:
                yield ": keepalive\n\n"

        except asyncio.CancelledError:
            break
        except Exception:
            logger.exception("sse_stream_read_failed", stream_key=stream_key, request_id=request_id)
            yield f"event: error\ndata: {json.dumps({'detail': 'Stream interrupted due to an internal error.'})}\n\n"
            yield "data: [DONE]\n\n"
            break
