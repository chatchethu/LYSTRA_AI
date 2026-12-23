from typing import Any, Dict, Optional
from fastapi import APIRouter, BackgroundTasks, Depends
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


async def _sync_profile_preference_memory(user_id, summary_text: str) -> None:
    """Refresh the encrypted semantic profile after returning the settings save."""
    from backend.db.models.memory import Memory
    from backend.db.session import get_session_factory
    from backend.llm.ollama_provider import OllamaProvider
    from backend.lystra.memory.encryption import MemoryEncryption

    provider = OllamaProvider()
    embedding = None
    try:
        try:
            embedding = await provider.embed(summary_text)
        except Exception as exc:
            logger.warning("settings_memory_embedding_failed", error=str(exc))

        async with get_session_factory()() as session:
            stmt = select(Memory).where(
                Memory.user_id == user_id,
                Memory.canonical_key == "user_profile_preferences",
            )
            row = (await session.execute(stmt)).scalars().first()
            if row:
                row.content = MemoryEncryption().encrypt(summary_text)
                if embedding is not None:
                    row.embedding = embedding
                row.status = "active"
            else:
                session.add(Memory(
                    user_id=user_id,
                    memory_type="preference",
                    content=MemoryEncryption().encrypt(summary_text),
                    canonical_key="user_profile_preferences",
                    importance=0.95,
                    confidence=1.0,
                    source="user_explicit",
                    embedding=embedding,
                    status="active",
                ))
            await session.commit()
    except Exception:
        logger.warning("settings_memory_sync_failed", user_id=str(user_id), exc_info=True)
    finally:
        await provider.aclose()

DEFAULT_SETTINGS: Dict[str, Any] = {
    "tone": "balanced",
    "length": "standard",
    "custom_instructions": "",
    "default_location": "",
    "follow_up_suggestions": True,
    "web_search_enabled": True,
    "memory_auto_learn": True,
}

_LEGACY_TONE_MAP = {
    "direct": "concise",
    "concise": "concise",
    "balanced": "balanced",
    "executive": "balanced",
    "formal": "balanced",
    "analytical": "balanced",
    "casual": "casual",
}

_LEGACY_LENGTH_MAP = {
    "short": "short",
    "concise": "short",
    "standard": "standard",
    "balanced": "standard",
    "detailed": "detailed",
}

_AI_PREF_KEYS = {
    "tone",
    "length",
    "preferred_length",
    "expertise_level",
    "custom_instructions",
    "follow_up_suggestions",
    "web_search_enabled",
    "temperature",
    "default_model",
    "personality",
    "response_style",
    "verbosity",
    "proactivity_level",
    "language",
}

_BOOL_KEYS = {"memory_auto_learn", "follow_up_suggestions", "web_search_enabled"}
_ALLOWED_KEYS = set(DEFAULT_SETTINGS.keys())


class SettingsUpdate(BaseModel):
    tone: Optional[str] = Field(default=None, pattern=r"^(concise|balanced|casual|direct|executive|formal|analytical)$")
    length: Optional[str] = Field(default=None, pattern=r"^(short|standard|detailed|concise|balanced)$")
    preferred_length: Optional[str] = Field(default=None, max_length=32)
    custom_instructions: Optional[str] = Field(default=None, max_length=500)
    default_location: Optional[str] = Field(default=None, max_length=120)
    follow_up_suggestions: Optional[bool] = Field(default=None)
    web_search_enabled: Optional[bool] = Field(default=None)
    memory_auto_learn: Optional[bool] = Field(default=None)


def _coerce_value(key: str, raw: str) -> Any:
    if key in _BOOL_KEYS:
        return str(raw).strip().lower() not in {"false", "0", "no", "off"}
    if key == "tone":
        return _LEGACY_TONE_MAP.get(str(raw).strip().lower(), "balanced")
    if key == "length":
        return _LEGACY_LENGTH_MAP.get(str(raw).strip().lower(), "standard")
    if key == "custom_instructions":
        return str(raw or "")[:500]
    return raw


async def load_user_settings(db: AsyncSession, user_id) -> Dict[str, Any]:
    merged = dict(DEFAULT_SETTINGS)
    stmt = select(UserPreference).where(
        UserPreference.user_id == user_id,
        UserPreference.source == "user_settings",
    )
    rows = (await db.execute(stmt)).scalars().all()
    raw_map = {row.preference_key: row.preference_value for row in rows}
    if "length" not in raw_map and "preferred_length" in raw_map:
        merged["length"] = _coerce_value("length", raw_map["preferred_length"])
    for key, val in raw_map.items():
        if key in _ALLOWED_KEYS:
            merged[key] = _coerce_value(key, val)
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
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
):
    updates = payload.model_dump(exclude_none=True)
    if "preferred_length" in updates and "length" not in updates:
        updates["length"] = updates.pop("preferred_length")
    else:
        updates.pop("preferred_length", None)

    if "tone" in updates:
        updates["tone"] = _coerce_value("tone", str(updates["tone"]))
    if "length" in updates:
        updates["length"] = _coerce_value("length", str(updates["length"]))
    if "custom_instructions" in updates:
        updates["custom_instructions"] = str(updates["custom_instructions"]).strip()[:500]

    for key, val in updates.items():
        if key not in _ALLOWED_KEYS:
            continue
        str_val = ("true" if val else "false") if isinstance(val, bool) else str(val)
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

    if set(updates) & {"length", "tone", "custom_instructions", "follow_up_suggestions", "web_search_enabled"}:
        summary_parts = [
            f"Tone: {merged.get('tone')}",
            f"Length: {merged.get('length')}",
        ]
        if merged.get("custom_instructions"):
            summary_parts.append(f"Custom instructions: {merged.get('custom_instructions')}")
        background_tasks.add_task(
            _sync_profile_preference_memory,
            current_user.id,
            "; ".join(summary_parts),
        )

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
            UserPreference.preference_key.in_(_AI_PREF_KEYS),
        )
    )
    await db.execute(
        delete(Memory).where(
            Memory.user_id == current_user.id,
            Memory.canonical_key == "user_profile_preferences",
        )
    )
    await db.commit()
    merged = await load_user_settings(db, current_user.id)
    return {"status": "cleared", "settings": merged}
