from typing import AsyncGenerator
from uuid import UUID
from fastapi import Depends, HTTPException, status, Request
import jwt
from sqlalchemy.ext.asyncio import AsyncSession

from backend.config import get_settings
from backend.db.session import get_db
from backend.llm.gateway import LLMGateway
from backend.crud.user import user as crud_user
from backend.db.models.user import User

settings = get_settings()


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    async for session in get_db():
        yield session


def get_llm_gateway() -> LLMGateway:
    from backend.main import llm_gateway
    if not llm_gateway:
        raise HTTPException(status_code=500, detail="LLM Gateway not initialized")
    return llm_gateway


async def get_current_user(
    request: Request,
    db: AsyncSession = Depends(get_db_session)
) -> User:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

    # Try cookie first, fallback to Authorization Bearer header (for API clients, scripts)
    token_str = request.cookies.get("access_token")
    if not token_str:
        auth_header = request.headers.get("Authorization")
        if auth_header and auth_header.startswith("Bearer "):
            token_str = auth_header[7:]

    if not token_str:
        raise credentials_exception

    from backend.auth.token_blocklist import is_jti_blocked
    try:
        payload = jwt.decode(token_str, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])

        # Must be an access token, not a refresh token
        if payload.get("type") != "access":
            raise credentials_exception

        # Require jti and check blocklist
        jti = payload.get("jti")
        if not jti or await is_jti_blocked(jti):
            raise credentials_exception

        user_id_str: str = payload.get("sub")
        if user_id_str is None:
            raise credentials_exception
        user_id = UUID(user_id_str)
    except (jwt.PyJWTError, ValueError):
        raise credentials_exception

    db_user = await crud_user.get(db, id=user_id)
    if db_user is None or not db_user.is_active:
        raise credentials_exception

    # Expose authenticated user on request.state for downstream rate limiting
    request.state.user = db_user
    return db_user


async def get_optional_current_user(
    request: Request,
    db: AsyncSession = Depends(get_db_session)
) -> User:
    # Auto-creating a hardcoded-password guest account is disabled; require auth.
    return await get_current_user(request=request, db=db)


async def get_current_active_superuser(
    current_user: User = Depends(get_current_user),
) -> User:
    if not current_user.is_active or not current_user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not enough permissions",
        )
    return current_user


def require_permission(permission: str):
    async def permission_checker(current_user: User = Depends(get_current_user)):
        if not current_user.is_superuser:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Not enough permissions. Requires {permission}"
            )
        return current_user
    return permission_checker
