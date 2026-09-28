from typing import Optional
from pydantic import BaseModel, EmailStr, Field
from app.modules.users.models import UserRole


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128, description="Minimum 8 characters")
    full_name: str = Field(..., min_length=2, max_length=128)
    phone: Optional[str] = Field(None, max_length=32)
    role: Optional[UserRole] = Field(default=UserRole.PLAYER)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class RefreshTokenRequest(BaseModel):
    refresh_token: str


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class TokenPayload(BaseModel):
    sub: str
    type: str
    role: Optional[str] = None
    exp: int
