from typing import Optional
from pydantic import BaseModel, EmailStr, Field, field_validator

from app.core.security import BCRYPT_MAX_PASSWORD_BYTES


def _password_fits_bcrypt(v: str) -> str:
    # Characters such as emoji take several bytes, so check bytes as well as length
    if len(v.encode("utf-8")) > BCRYPT_MAX_PASSWORD_BYTES:
        raise ValueError(f"Password is too long (maximum {BCRYPT_MAX_PASSWORD_BYTES} bytes)")
    return v


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=72, description="8 to 72 characters")
    full_name: str = Field(..., min_length=2, max_length=128)
    phone: Optional[str] = Field(None, max_length=32)

    @field_validator("password")
    @classmethod
    def password_fits_bcrypt(cls, v: str) -> str:
        return _password_fits_bcrypt(v)


class ClaimGuestRequest(BaseModel):
    """Turns a guest account into a full account by giving it a real email and password."""

    email: EmailStr
    password: str = Field(..., min_length=8, max_length=72, description="8 to 72 characters")

    @field_validator("password")
    @classmethod
    def password_fits_bcrypt(cls, v: str) -> str:
        return _password_fits_bcrypt(v)


class ClaimProfileRequest(ClaimGuestRequest):
    """Claim an unclaimed profile (e.g. a player a captain added to a roster) using a link's token."""

    token: str = Field(..., min_length=10, max_length=2048)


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
