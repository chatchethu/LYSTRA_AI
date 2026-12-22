from fastapi import APIRouter, Response, status
import httpx
from sqlalchemy import text
import redis.asyncio as aioredis
import structlog
from backend.db.session import AsyncSessionLocal
from backend.config import get_settings

logger = structlog.get_logger(__name__)
router = APIRouter(tags=["health"])


@router.get("/live")
async def liveness_probe():
    """Phase 77: Basic liveness check. Proves the event loop is responsive."""
    return {"status": "alive"}


@router.get("/ready")
async def readiness_probe(response: Response):
    """Phase 77: Deep readiness check. Proves dependencies are available."""
    settings = get_settings()
    health_status = {
        "status": "ready",
        "database": "unknown",
        "redis": "unknown",
        "ollama": "unknown",
    }

    is_ready = True

    # 1. Check PostgreSQL
    try:
        async with AsyncSessionLocal() as db:
            await db.execute(text("SELECT 1"))
            health_status["database"] = "ok"
    except Exception as e:
        logger.warning("readiness_db_failed", error=str(e))
        health_status["database"] = "unavailable"
        is_ready = False

    # 2. Check Redis
    r = aioredis.from_url(
        settings.REDIS_URL,
        decode_responses=True,
        socket_timeout=2.0,
        socket_connect_timeout=2.0,
    )
    try:
        await r.ping()
        health_status["redis"] = "ok"
    except Exception as e:
        logger.warning("readiness_redis_failed", error=str(e))
        health_status["redis"] = "unavailable"
        is_ready = False
    finally:
        await r.aclose()

    # 3. Check Ollama
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            res = await client.get(f"{settings.OLLAMA_BASE_URL}/api/version")
            if res.status_code == 200:
                health_status["ollama"] = "ok"
            else:
                logger.warning("readiness_ollama_status", status_code=res.status_code)
                health_status["ollama"] = "unavailable"
                is_ready = False
    except Exception as e:
        logger.warning("readiness_ollama_failed", error=str(e))
        health_status["ollama"] = "unavailable"
        is_ready = False

    if not is_ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        health_status["status"] = "not_ready"

    return health_status

