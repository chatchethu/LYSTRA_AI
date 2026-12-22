import asyncio
from typing import Any, Dict, Optional, Union
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from .base import CRUDBase
from backend.db.models.user import User
from backend.schemas.user import UserCreate, UserUpdate
from backend.auth.service import get_password_hash, verify_password

# Precomputed dummy bcrypt hash to equalize timing when email does not exist
_DUMMY_HASH = get_password_hash("dummy-timing-equalizer-password")


class CRUDUser(CRUDBase[User, UserCreate, UserUpdate]):
    async def get_by_email(self, db: AsyncSession, email: str) -> Optional[User]:
        result = await db.execute(select(User).filter(User.email == email))
        return result.scalars().first()

    async def get_by_username(self, db: AsyncSession, username: str) -> Optional[User]:
        result = await db.execute(select(User).filter(User.username == username))
        return result.scalars().first()

    async def authenticate(self, db: AsyncSession, email: str, password: str) -> Optional[User]:
        user = await self.get_by_email(db, email=email)
        if not user:
            await asyncio.to_thread(verify_password, password, _DUMMY_HASH)
            return None
        password_ok = await asyncio.to_thread(verify_password, password, user.hashed_password)
        if not password_ok or not user.is_active:
            return None
        return user

    async def create_with_password(self, db: AsyncSession, obj_in: UserCreate) -> User:
        hashed_password = await asyncio.to_thread(get_password_hash, obj_in.password)
        db_obj = User(
            email=obj_in.email,
            username=obj_in.username,
            hashed_password=hashed_password,
            display_name=obj_in.display_name,
        )
        db.add(db_obj)
        await db.commit()
        await db.refresh(db_obj)
        return db_obj

    async def update(
        self,
        db: AsyncSession,
        *,
        db_obj: User,
        obj_in: Union[UserUpdate, Dict[str, Any]],
    ) -> User:
        if isinstance(obj_in, dict):
            update_data = dict(obj_in)
        else:
            update_data = obj_in.model_dump(exclude_unset=True)

        raw_password = update_data.pop("password", None)
        if raw_password is not None:
            update_data["hashed_password"] = await asyncio.to_thread(get_password_hash, raw_password)

        return await super().update(db, db_obj=db_obj, obj_in=update_data)


user = CRUDUser(User)
