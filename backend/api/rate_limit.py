from typing import Callable
from fastapi import Request
import redis.asyncio as redis
import structlog
from backend.config import get_settings
from backend.api.errors import RateLimitError

logger = structlog.get_logger(__name__)
settings = get_settings()

# Initialize async redis pool with bounded timeouts
redis_client = redis.from_url(
    settings.REDIS_URL,
    decode_responses=True,
    socket_timeout=2.0,
    socket_connect_timeout=2.0,
)

# Atomic fixed-window counter: increment and set TTL only when key is first created
_INCR_WITH_EXPIRE_LUA = """
local current = redis.call("INCR", KEYS[1])
if current == 1 then
    redis.call("EXPIRE", KEYS[1], ARGV[1])
end
return current
"""


class RateLimiter:
    def __init__(self, limit: int, window: int, key_func: Callable[[Request], str]):
        self.limit = limit
        self.window = window
        self.key_func = key_func

    async def __call__(self, request: Request):
        key = self.key_func(request)
        if not key:
            return  # Skip if key cannot be determined

        redis_key = f"rate_limit:{key}"

        try:
            current_count = int(await redis_client.eval(_INCR_WITH_EXPIRE_LUA, 1, redis_key, self.window))
        except redis.RedisError as exc:
            logger.warning("rate_limit_redis_unavailable", error=str(exc))
            return  # Degrade gracefully on Redis outage rather than crashing requests

        if current_count > self.limit:
            raise RateLimitError(detail=f"Rate limit exceeded. Limit: {self.limit} per {self.window}s.")


def get_client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def get_anon_session_id(request: Request) -> str:
    # Never trust spoofable client-supplied session_id cookies for rate limiting
    return get_client_ip(request)


def get_user_id(request: Request) -> str:
    user = getattr(request.state, "user", None)
    if user is not None and getattr(user, "id", None) is not None:
        return str(user.id)
    return get_client_ip(request)


# Define common rate limiters
# General IP-based rate limiting for endpoints
ip_rate_limit = RateLimiter(limit=100, window=60, key_func=lambda r: f"ip:{get_client_ip(r)}:{r.url.path}")

# Anonymous rate limiting (keyed by client IP)
anon_session_limit = RateLimiter(limit=50, window=60, key_func=lambda r: f"anon:{get_anon_session_id(r)}:{r.url.path}")

# User-based rate limiting
user_rate_limit = RateLimiter(limit=200, window=60, key_func=lambda r: f"user:{get_user_id(r)}:{r.url.path}")

# Specific limits for expensive operations
model_usage_limit = RateLimiter(limit=10, window=60, key_func=lambda r: f"model:{get_user_id(r)}")
file_upload_limit = RateLimiter(limit=5, window=60, key_func=lambda r: f"upload:{get_user_id(r)}")
tool_usage_limit = RateLimiter(limit=20, window=60, key_func=lambda r: f"tool:{get_user_id(r)}")
task_creation_limit = RateLimiter(limit=10, window=60, key_func=lambda r: f"task:{get_user_id(r)}")


# Helper dependency to combine multiple limiters
class MultiRateLimit:
    def __init__(self, *limiters: RateLimiter):
        self.limiters = limiters

    async def __call__(self, request: Request):
        for limiter in self.limiters:
            await limiter(request)
