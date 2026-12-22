import redis.asyncio as redis
import structlog
from backend.config import get_settings

logger = structlog.get_logger(__name__)
settings = get_settings()

redis_client = redis.from_url(
    settings.REDIS_URL,
    decode_responses=True,
    socket_timeout=2.0,
    socket_connect_timeout=2.0,
)


async def block_token_jti(jti: str, expires_in: int):
    if not jti or expires_in <= 0:
        return
    try:
        await redis_client.setex(f"blocklist:{jti}", expires_in, "true")
    except redis.RedisError as exc:
        logger.error("token_blocklist_write_failed", error=str(exc))
        if settings.APP_ENV == "production":
            raise


async def is_jti_blocked(jti: str) -> bool:
    if not jti:
        return True
    try:
        return await redis_client.exists(f"blocklist:{jti}") > 0
    except redis.RedisError as exc:
        if settings.APP_ENV == "production":
            logger.error("token_blocklist_unavailable_fail_closed", error=str(exc))
            return True
        logger.warning("token_blocklist_unavailable_dev_fail_open", error=str(exc))
        return False
