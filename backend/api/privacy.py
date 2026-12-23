from typing import Any, Dict, Iterable
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
import redis.asyncio as aioredis
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
import structlog

from backend.auth.dependencies import get_current_user, get_db_session
from backend.auth.service import AuthService
from backend.config import get_settings
from backend.db.models.conversation import Conversation
from backend.db.models.file import File
from backend.db.models.memory import Memory
from backend.db.models.message import Message
from backend.db.models.preference import UserPreference
from backend.db.models.task import Task
from backend.db.models.user import User
from backend.lystra.memory.encryption import MemoryEncryption
from backend.workers.tasks import delete_user_data_task

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/v1/privacy", tags=["privacy"])
_auth_service = AuthService()


async def _cleanup_redis_keys(conv_ids: Iterable[str], user_id: str | None = None) -> int:
    settings = get_settings()
    keys_to_delete = [f"stream:conversation:{cid}" for cid in conv_ids]
    deleted = 0
    r = aioredis.from_url(
        settings.REDIS_URL,
        decode_responses=True,
        socket_timeout=2.0,
        socket_connect_timeout=2.0,
    )
    try:
        if keys_to_delete:
            deleted += int(await r.delete(*keys_to_delete))
        if user_id:
            for pattern in (
                f"rate_limit:user:{user_id}:*",
                f"rate_limit:model:{user_id}",
                f"rate_limit:upload:{user_id}",
                f"rate_limit:tool:{user_id}",
                f"rate_limit:task:{user_id}",
                f"cancel:request:{user_id}:*",
            ):
                async for key in r.scan_iter(match=pattern):
                    deleted += int(await r.delete(key))
    except Exception as exc:
        logger.warning("privacy_redis_cleanup_failed", user_id=user_id, error=str(exc))
    finally:
        await r.aclose()
    return deleted


@router.get("/export")
async def export_data(
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """
    User-Controlled Data Export (GDPR / DPDPA):
    Fetches user profile, conversations, messages, decrypted memories, files metadata, tasks, and preferences.
    """
    convs = (
        await db.execute(select(Conversation).where(Conversation.user_id == current_user.id))
    ).scalars().all()
    msgs = (
        await db.execute(select(Message).where(Message.user_id == current_user.id).order_by(Message.created_at.asc()))
    ).scalars().all()
    mems = (
        await db.execute(select(Memory).where(Memory.user_id == current_user.id))
    ).scalars().all()
    files = (
        await db.execute(select(File).where(File.user_id == current_user.id))
    ).scalars().all()
    tasks = (
        await db.execute(select(Task).where(Task.user_id == current_user.id).order_by(Task.created_at.asc()))
    ).scalars().all()
    prefs = (
        await db.execute(select(UserPreference).where(UserPreference.user_id == current_user.id))
    ).scalars().all()

    enc = MemoryEncryption()

    def _safe_decrypt(mem: Memory) -> str:
        if not mem.content:
            return ""
        try:
            return enc.decrypt(mem.content)
        except Exception as e:
            logger.warning("privacy_export_memory_decrypt_failed", memory_id=str(mem.id), error=str(e))
            return "[unreadable memory]"

    return {
        "user": {
            "id": str(current_user.id),
            "email": current_user.email,
            "username": current_user.username,
        },
        "conversations": [
            {
                "id": str(c.id),
                "title": c.title,
                "created_at": c.created_at.isoformat() if c.created_at else None,
            }
            for c in convs
        ],
        "messages": [
            {
                "id": str(m.id),
                "conversation_id": str(m.conversation_id),
                "role": m.role,
                "content": m.content,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in msgs
        ],
        "memories": [
            {
                "id": str(m.id),
                "type": m.memory_type,
                "content": _safe_decrypt(m),
                "source": m.source,
                "status": m.status,
            }
            for m in mems
        ],
        "files": [
            {
                "id": str(f.id),
                "filename": f.filename,
                "mime_type": f.mime_type,
                "size": f.size,
                "status": f.status,
                "created_at": f.created_at.isoformat() if f.created_at else None,
            }
            for f in files
        ],
        "tasks": [
            {
                "id": str(t.id),
                "title": t.title,
                "status": t.status,
                "created_at": t.created_at.isoformat() if t.created_at else None,
                "completed_at": t.completed_at.isoformat() if t.completed_at else None,
            }
            for t in tasks
        ],
        "preferences": {p.preference_key: p.preference_value for p in prefs},
    }


@router.delete("/conversations")
async def delete_chat_history(
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
):
    """Deletes all conversations and messages owned by the authenticated user."""
    conv_ids = [
        str(cid)
        for cid in (
            await db.execute(select(Conversation.id).where(Conversation.user_id == current_user.id))
        ).scalars().all()
    ]
    result = await db.execute(
        delete(Conversation).where(Conversation.user_id == current_user.id)
    )
    await db.commit()
    await _cleanup_redis_keys(conv_ids)
    return {"status": "deleted", "deleted_conversations": result.rowcount or 0}


@router.delete("/memories")
async def reset_memories(
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
):
    """Wipes all vector memories owned by the authenticated user while keeping chat history intact."""
    result = await db.execute(
        delete(Memory).where(Memory.user_id == current_user.id)
    )
    await db.commit()
    return {"status": "deleted", "deleted_memories": result.rowcount or 0}


@router.delete("/preferences")
async def clear_preferences(
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
):
    """Clears all saved custom instructions and profile preferences for the authenticated user."""
    result = await db.execute(
        delete(UserPreference).where(UserPreference.user_id == current_user.id)
    )
    await db.execute(
        delete(Memory).where(
            Memory.user_id == current_user.id,
            Memory.canonical_key == "user_profile_preferences",
        )
    )
    await db.commit()
    return {"status": "cleared", "deleted_preferences": result.rowcount or 0}


@router.delete("/account")
async def delete_account(
    request: Request,
    response: Response,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
):
    """Full Account Deletion (Cascading) with immediate session revocation and Redis cleanup."""
    settings = get_settings()
    conv_ids = [
        str(cid)
        for cid in (
            await db.execute(select(Conversation.id).where(Conversation.user_id == current_user.id))
        ).scalars().all()
    ]

    # Immediately deactivate account so existing tokens cannot be reused or refreshed
    current_user.is_active = False
    db.add(current_user)
    await db.commit()

    # Revoke current access and refresh tokens best-effort
    revoked_tokens = False
    access_tok = request.cookies.get("access_token")
    if not access_tok:
        auth_header = request.headers.get("Authorization")
        if auth_header and auth_header.startswith("Bearer "):
            access_tok = auth_header[7:]
    for tok in (access_tok, request.cookies.get("refresh_token")):
        if not tok:
            continue
        try:
            await _auth_service.revoke_token(tok)
            revoked_tokens = True
        except HTTPException:
            pass
        except Exception as exc:
            logger.warning("privacy_token_revoke_failed", user_id=str(current_user.id), error=str(exc))

    await _cleanup_redis_keys(conv_ids, user_id=str(current_user.id))

    cookie_kwargs = {
        "httponly": True,
        "secure": bool(settings.COOKIE_SECURE),
        "samesite": "lax",
    }
    response.delete_cookie("access_token", **cookie_kwargs)
    response.delete_cookie("refresh_token", **cookie_kwargs)

    queued = False
    try:
        delete_user_data_task.delay(str(current_user.id))
        queued = True
    except Exception as exc:
        logger.warning("privacy_delete_task_enqueue_failed", user_id=str(current_user.id), error=str(exc))

    return {
        "status": "deletion_queued" if queued else "account_deactivated",
        "tokens_revoked": revoked_tokens,
        "message": "Account deactivated and active session revoked. Remaining data purge queued within 24 hours.",
    }


@router.get("/dashboard")
async def privacy_dashboard(
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
):
    """Provides transparency into stored conversations, memories, files, and preferences."""
    doc_count = (
        await db.execute(select(func.count(File.id)).where(File.user_id == current_user.id))
    ).scalar() or 0
    from datetime import datetime, timezone
    from sqlalchemy import or_
    now_utc = datetime.now(timezone.utc)
    mem_count = (
        await db.execute(
            select(func.count(Memory.id)).where(
                Memory.user_id == current_user.id,
                Memory.status.in_(["active", "validated", "updated"]),
                or_(Memory.expires_at.is_(None), Memory.expires_at > now_utc),
            )
        )
    ).scalar() or 0
    conv_count = (
        await db.execute(select(func.count(Conversation.id)).where(Conversation.user_id == current_user.id))
    ).scalar() or 0
    pref_count = (
        await db.execute(select(func.count(UserPreference.id)).where(UserPreference.user_id == current_user.id))
    ).scalar() or 0

    return {
        "indexed_documents_count": doc_count,
        "active_memory_vectors": mem_count,
        "conversations_count": conv_count,
        "saved_preferences_count": pref_count,
        "authorized_tools": ["web_search", "calculator"],
    }
