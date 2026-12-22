from fastapi import APIRouter
import httpx
from backend.config import get_settings

router = APIRouter(prefix="/api/v1/models", tags=["models"])


@router.get("")
async def get_models():
    settings = get_settings()
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            resp = await client.get(f"{settings.OLLAMA_BASE_URL.rstrip('/')}/api/tags")
            if resp.status_code == 200:
                raw_models = resp.json().get("models", [])
                models = [
                    {"id": m["name"], "name": m["name"], "size": m.get("size")}
                    for m in raw_models
                    if m.get("name")
                ]
                if models:
                    return {"models": models}
    except Exception:
        pass
    return {"models": [{"id": settings.OLLAMA_CHAT_MODEL, "name": settings.OLLAMA_CHAT_MODEL}]}
