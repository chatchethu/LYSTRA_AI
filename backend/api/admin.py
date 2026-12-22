import uuid
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from backend.auth.dependencies import get_current_active_superuser
from backend.db.session import get_db
from backend.db.models.audit_log import AuditLog
from backend.db.models.conversation import Conversation
from backend.db.models.file import File
from backend.db.models.memory import Memory
from backend.db.models.task import Task
from backend.db.models.user import User

router = APIRouter(tags=["admin"])


@router.get("/api/v1/metrics/audit-logs")
async def view_audit_logs(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    admin: User = Depends(get_current_active_superuser),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    stmt = (
        select(AuditLog)
        .order_by(AuditLog.created_at.desc())
        .offset(offset)
        .limit(limit)
    )
    rows = (await db.execute(stmt)).scalars().all()
    return [
        {
            "id": str(row.id),
            "user_id": str(row.user_id) if row.user_id else None,
            "action": row.action,
            "resource_type": row.resource_type,
            "resource_id": row.resource_id,
            "details": row.details,
            "ip_address": row.ip_address,
            "request_id": row.request_id,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
        for row in rows
    ]


@router.get("/api/v1/users")
async def list_users(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    admin: User = Depends(get_current_active_superuser),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    stmt = select(User).order_by(User.created_at.desc()).offset(offset).limit(limit)
    rows = (await db.execute(stmt)).scalars().all()
    return [
        {
            "id": str(u.id),
            "email": u.email,
            "username": u.username,
            "display_name": u.display_name,
            "is_active": u.is_active,
            "is_superuser": u.is_superuser,
            "timezone": u.timezone,
            "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
            "created_at": u.created_at.isoformat() if u.created_at else None,
        }
        for u in rows
    ]


@router.get("/api/v1/metrics")
async def get_system_metrics(
    admin: User = Depends(get_current_active_superuser),
    db: AsyncSession = Depends(get_db),
) -> dict:
    users_count = (await db.execute(select(func.count(User.id)))).scalar_one()
    active_users = (
        await db.execute(select(func.count(User.id)).where(User.is_active.is_(True)))
    ).scalar_one()
    conversations_count = (await db.execute(select(func.count(Conversation.id)))).scalar_one()
    memories_count = (await db.execute(select(func.count(Memory.id)))).scalar_one()
    files_count = (await db.execute(select(func.count(File.id)))).scalar_one()
    active_tasks = (
        await db.execute(
            select(func.count(Task.id)).where(Task.status.in_(["pending", "running", "in_progress"]))
        )
    ).scalar_one()
    return {
        "status": "ok",
        "users_total": users_count,
        "users_active": active_users,
        "conversations_total": conversations_count,
        "memories_total": memories_count,
        "files_total": files_count,
        "active_tasks": active_tasks,
    }


@router.get("/api/v1/agent/tasks/admin")
async def list_all_tasks(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    admin: User = Depends(get_current_active_superuser),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    stmt = select(Task).order_by(Task.created_at.desc()).offset(offset).limit(limit)
    rows = (await db.execute(stmt)).scalars().all()
    return [
        {
            "id": str(t.id),
            "user_id": str(t.user_id),
            "conversation_id": str(t.conversation_id) if t.conversation_id else None,
            "title": t.title,
            "status": t.status,
            "current_step": t.current_step,
            "total_steps": t.total_steps,
            "error": t.error,
            "started_at": t.started_at.isoformat() if t.started_at else None,
            "completed_at": t.completed_at.isoformat() if t.completed_at else None,
            "created_at": t.created_at.isoformat() if t.created_at else None,
        }
        for t in rows
    ]


@router.post("/api/v1/users/{id}/deactivate")
async def deactivate_user(
    id: str,
    admin: User = Depends(get_current_active_superuser),
    db: AsyncSession = Depends(get_db),
) -> dict:
    try:
        target_id = uuid.UUID(id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid user ID format")

    if target_id == admin.id:
        raise HTTPException(status_code=400, detail="Admins cannot deactivate their own account")

    target = (await db.execute(select(User).where(User.id == target_id))).scalar_one_or_none()
    if target is None:
        raise HTTPException(status_code=404, detail="User not found")

    target.is_active = False
    db.add(
        AuditLog(
            user_id=admin.id,
            action="user.deactivate",
            resource_type="user",
            resource_id=str(target.id),
            details={"deactivated_by": str(admin.id)},
        )
    )
    await db.commit()
    return {"status": "success", "user_id": str(target.id), "is_active": False}


@router.get("/api/v1/metrics/evaluation/run")
async def run_evaluation_suite(admin: User = Depends(get_current_active_superuser)) -> dict:
    from backend.evaluation.evaluator import AgentEvaluator
    from backend.evaluation.test_runner import TestRunner

    runner = TestRunner(AgentEvaluator(), None)
    results = await runner.run_all()
    return results
