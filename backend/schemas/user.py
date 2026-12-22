from uuid import UUID
from datetime import datetime
from pydantic import BaseModel, EmailStr, Field, field_validator
from typing import Optional


def _validate_bcrypt_byte_length(value: Optional[str]) -> Optional[str]:
    if value is not None and len(value.encode("utf-8")) > 72:
        raise ValueError("Password must not exceed 72 bytes.")
    return value


class UserBase(BaseModel):
    email: EmailStr
    username: str = Field(..., min_length=1, max_length=64)
    display_name: Optional[str] = Field(default=None, max_length=100)
    avatar_url: Optional[str] = Field(default=None, max_length=512)

class UserCreate(UserBase):
    password: str = Field(..., min_length=8, max_length=72)

    @field_validator("password")
    @classmethod
    def check_password_bytes(cls, v: str) -> str:
        return _validate_bcrypt_byte_length(v)  # type: ignore[return-value]

class UserUpdate(BaseModel):
    display_name: Optional[str] = Field(default=None, max_length=100)
    avatar_url: Optional[str] = Field(default=None, max_length=512)
    timezone: Optional[str] = Field(default=None, max_length=64)
    password: Optional[str] = Field(default=None, min_length=8, max_length=72)

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, v: Optional[str]) -> Optional[str]:
        if v is None or v == "":
            return None
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Invalid IANA timezone identifier.")
        return v

    @field_validator("password")
    @classmethod
    def check_password_bytes(cls, v: Optional[str]) -> Optional[str]:
        return _validate_bcrypt_byte_length(v)

class UserResponse(UserBase):
    id: UUID
    timezone: Optional[str] = None
    is_active: bool
    is_superuser: bool
    created_at: datetime
    updated_at: datetime
    
    model_config = {"from_attributes": True}

class UserLogin(BaseModel):
    email: EmailStr
    password: str = Field(..., max_length=72)

    @field_validator("password")
    @classmethod
    def check_password_bytes(cls, v: str) -> str:
        return _validate_bcrypt_byte_length(v)  # type: ignore[return-value]

class Token(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    user: Optional[dict] = None

class TokenRefresh(BaseModel):
    refresh_token: str
