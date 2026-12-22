from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
import structlog

from backend.auth.dependencies import get_current_user, get_db_session
from backend.config import get_settings
from backend.db.models.preference import UserPreference
from backend.db.models.user import User

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/v1/settings", tags=["settings"])

DEFAULT_SETTINGS: Dict[str, Any] = {
    "default_model": get_settings().OLLAMA_CHAT_MODEL,
    "temperature": 0.4,
    "personality": "executive",
    "response_style": "balanced",
    "language": "en",
    "proactivity_level": "medium",
    "verbosity": 2,
    "expertise_level": "general",
    "preferred_length": "balanced",
    "tone": "executive",
    "default_location": "",
    "custom_instructions": "",
}

_INT_KEYS = {"verbosity"}
_FLOAT_KEYS = {"temperature"}
_ALLOWED_KEYS = set(DEFAULT_SETTINGS.keys())


class SettingsUpdate(BaseModel):
    default_model: Optional[str] = None
    temperature: Optional[float] = Field(default=None, ge=0.0, le=2.0)
    personality: Optional[str] = Field(default=None, max_length=64)
    response_style: Optional[str] = Field(default=None, max_length=64)
    language: Optional[str] = Field(default=None, max_length=16)
    proactivity_level: Optional[str] = Field(default=None, max_length=32)
    verbosity: Optional[int] = Field(default=None, ge=1, le=3)
    expertise_level: Optional[str] = Field(default=None, max_length=64)
    preferred_length: Optional[str] = Field(default=None, max_length=64)
    tone: Optional[str] = Field(default=None, max_length=64)
    default_location: Optional[str] = Field(default=None, max_length=120)
    custom_instructions: Optional[str] = Field(default=None, max_length=2000)


def _coerce_value(key: str, raw: str) -> Any:
    if key in _INT_KEYS:
        try:
            return int(raw)
        except ValueError:
            return DEFAULT_SETTINGS[key]
    if key in _FLOAT_KEYS:
        try:
            return float(raw)
        except ValueError:
            return DEFAULT_SETTINGS[key]
    return raw


async def load_user_settings(db: AsyncSession, user_id) -> Dict[str, Any]:
    merged = dict(DEFAULT_SETTINGS)
    stmt = select(UserPreference).where(
        UserPreference.user_id == user_id,
        UserPreference.source == "user_settings",
    )
    rows = (await db.execute(stmt)).scalars().all()
    for row in rows:
        if row.preference_key in _ALLOWED_KEYS:
            merged[row.preference_key] = _coerce_value(row.preference_key, row.preference_value)
    return merged


@router.get("")
async def get_user_settings(
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
):
    merged = await load_user_settings(db, current_user.id)
    return {"settings": merged}


@router.post("")
async def update_user_settings(
    payload: SettingsUpdate,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
):
    updates = payload.model_dump(exclude_none=True)
    for key, val in updates.items():
        if key not in _ALLOWED_KEYS:
            continue
        str_val = str(val)
        stmt = select(UserPreference).where(
            UserPreference.user_id == current_user.id,
            UserPreference.preference_key == key,
            UserPreference.source == "user_settings",
        )
        existing = (await db.execute(stmt)).scalars().first()
        if existing:
            existing.preference_value = str_val
            existing.confidence = 1.0
        else:
            db.add(
                UserPreference(
                    user_id=current_user.id,
                    preference_key=key,
                    preference_value=str_val,
                    confidence=1.0,
                    source="user_settings",
                )
            )
    await db.commit()
    merged = await load_user_settings(db, current_user.id)

    # Phase 2: Embed profile preferences with nomic-embed-text into pgvector Memory
    # for typo-resilient semantic retrieval on future queries.
    try:
        summary_parts = [
            f"Expertise: {merged.get('expertise_level')}",
            f"Preferred length: {merged.get('preferred_length')}",
            f"Tone: {merged.get('tone')}",
        ]
        if merged.get("custom_instructions"):
            summary_parts.append(f"Custom instructions: {merged.get('custom_instructions')}")
        summary_text = "; ".join(summary_parts)

        from backend.db.models.memory import Memory
        from backend.llm.ollama_provider import OllamaProvider
        from backend.lystra.memory.encryption import MemoryEncryption

        emb = None
        provider = OllamaProvider()
        try:
            emb = await provider.embed(summary_text)
        except Exception:
            emb = None
        finally:
            await provider.aclose()

        enc_content = MemoryEncryption().encrypt(summary_text)
        mem_stmt = select(Memory).where(
            Memory.user_id == current_user.id,
            Memory.canonical_key == "user_profile_preferences",
        )
        mem_row = (await db.execute(mem_stmt)).scalars().first()
        if mem_row:
            mem_row.content = enc_content
            if emb is not None:
                mem_row.embedding = emb
            mem_row.status = "active"
        else:
            db.add(
                Memory(
                    user_id=current_user.id,
                    memory_type="preference",
                    content=enc_content,
                    canonical_key="user_profile_preferences",
                    importance=0.95,
                    confidence=1.0,
                    source="user_explicit",
                    embedding=emb,
                    status="active",
                )
            )
        await db.commit()
    except Exception:
        await db.rollback()
        logger.warning("settings_memory_sync_failed", exc_info=True)

    return {"settings": merged}


@router.delete("/preferences")
async def clear_user_preferences(
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
):
    from backend.db.models.memory import Memory

    await db.execute(
        delete(UserPreference).where(
            UserPreference.user_id == current_user.id,
            UserPreference.source == "user_settings",
        )
    )
    await db.execute(
        delete(Memory).where(
            Memory.user_id == current_user.id,
            Memory.canonical_key == "user_profile_preferences",
        )
    )
    await db.commit()
    return {"status": "cleared", "settings": dict(DEFAULT_SETTINGS)}
