from uuid import UUID as _UUID
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
import jwt
import structlog

from backend.config import get_settings
from backend.schemas.user import UserCreate, UserUpdate, UserResponse, Token
from backend.crud import user
from backend.auth.dependencies import get_db_session, get_current_user
from backend.auth.service import AuthService

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
auth_service = AuthService()


def _set_auth_cookies(response: Response, access_token: str, refresh_token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        key="access_token",
        value=access_token,
        httponly=True,
        secure=bool(settings.COOKIE_SECURE),
        samesite="lax",
        max_age=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,
        secure=bool(settings.COOKIE_SECURE),
        samesite="lax",
        max_age=settings.JWT_REFRESH_TOKEN_EXPIRE_DAYS * 86400,
    )


def _extract_access_token(request: Request) -> str | None:
    token = request.cookies.get("access_token")
    if token:
        return token
    auth_header = request.headers.get("Authorization")
    if auth_header and auth_header.startswith("Bearer "):
        return auth_header[7:]
    return None


@router.post("/register", response_model=Token)
async def register(
    user_in: UserCreate,
    response: Response,
    db: AsyncSession = Depends(get_db_session)
):
    existing_user = await user.get_by_email(db, email=user_in.email)
    if existing_user:
        raise HTTPException(status_code=409, detail="Email already registered")

    existing_username = await user.get_by_username(db, username=user_in.username)
    if existing_username:
        raise HTTPException(status_code=409, detail="Username already taken")

    try:
        new_user = await user.create_with_password(db, obj_in=user_in)
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Email or username already registered")

    access_token = auth_service.create_access_token(new_user.id, new_user.email)
    refresh_token = auth_service.create_refresh_token(new_user.id)
    _set_auth_cookies(response, access_token, refresh_token)

    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "user": {
            "id": str(new_user.id),
            "email": new_user.email,
            "username": new_user.username,
        },
    }


@router.post("/login", response_model=Token)
async def login(
    response: Response,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db_session)
):
    auth_user = await user.authenticate(db, email=form_data.username, password=form_data.password)
    if not auth_user:
        raise HTTPException(status_code=401, detail="Incorrect email or password")

    access_token = auth_service.create_access_token(auth_user.id, auth_user.email)
    refresh_token = auth_service.create_refresh_token(auth_user.id)
    _set_auth_cookies(response, access_token, refresh_token)

    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "user": {
            "id": str(auth_user.id),
            "email": auth_user.email,
            "username": auth_user.username,
        },
    }


@router.post("/refresh", response_model=UserResponse)
async def refresh_token(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db_session)
):
    refresh_tok = request.cookies.get("refresh_token")
    if not refresh_tok:
        raise HTTPException(status_code=401, detail="No refresh token cookie found")

    new_access, new_refresh = await auth_service.refresh_tokens(refresh_tok, db)
    _set_auth_cookies(response, new_access, new_refresh)

    try:
        payload = auth_service.decode_token(new_access)
        user_id = _UUID(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid refresh token")

    db_user = await user.get(db, id=user_id)
    if not db_user or not db_user.is_active:
        raise HTTPException(status_code=401, detail="User not found or inactive")
    return db_user


@router.post("/logout")
async def logout(request: Request, response: Response):
    settings = get_settings()
    access_tok = _extract_access_token(request)
    if access_tok:
        try:
            await auth_service.revoke_token(access_tok)
        except HTTPException:
            pass
        except Exception as exc:
            logger.warning("logout_access_revoke_failed", error=str(exc))

    refresh_tok = request.cookies.get("refresh_token")
    if refresh_tok:
        try:
            await auth_service.revoke_refresh_token(refresh_tok)
        except HTTPException:
            pass
        except Exception as exc:
            logger.warning("logout_refresh_revoke_failed", error=str(exc))

    cookie_kwargs = {
        "httponly": True,
        "secure": bool(settings.COOKIE_SECURE),
        "samesite": "lax",
    }
    response.delete_cookie("access_token", **cookie_kwargs)
    response.delete_cookie("refresh_token", **cookie_kwargs)
    return {"msg": "Successfully logged out"}


@router.get("/me", response_model=UserResponse)
async def get_me(current_user: UserResponse = Depends(get_current_user)):
    if not current_user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return current_user


@router.patch("/me", response_model=UserResponse)
async def update_me(
    user_update: UserUpdate,
    db: AsyncSession = Depends(get_db_session),
    current_user: UserResponse = Depends(get_current_user)
):
    if not current_user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return await user.update(db, db_obj=current_user, obj_in=user_update)
