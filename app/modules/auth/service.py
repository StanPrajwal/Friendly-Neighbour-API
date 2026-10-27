import secrets
import uuid
from typing import Optional
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import settings
from app.core.exceptions import AppException, EntityAlreadyExistsException, UnauthorizedException
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.modules.auth.schemas import (
    ClaimGuestRequest,
    ClaimProfileRequest,
    LoginRequest,
    RegisterRequest,
    TokenResponse,
)
from app.modules.users.models import User, UserRole
from app.modules.users.repository import UserRepository

# Placeholder address for guest accounts. Nobody can log in with it: the password
# is random and never shown to anyone.
GUEST_EMAIL_DOMAIN = "guests.friendlyneighbour.com"


def issue_tokens(user: User) -> TokenResponse:
    return TokenResponse(
        access_token=create_access_token(subject=user.id, role=user.role.value),
        refresh_token=create_refresh_token(subject=user.id),
        token_type="bearer",
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )


class AuthService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.user_repo = UserRepository(session)

    async def register(self, payload: RegisterRequest) -> TokenResponse:
        existing = await self.user_repo.get_by_email(payload.email)
        if existing:
            raise EntityAlreadyExistsException("User", "email", payload.email)

        hashed = hash_password(payload.password)
        user = await self.user_repo.create(
            email=payload.email,
            hashed_password=hashed,
            full_name=payload.full_name,
            phone=payload.phone,
            # Self-registration always yields a PLAYER; CAPTAIN is earned by creating a team
            # and ADMIN is only granted out-of-band (seed script / DB).
            role=UserRole.PLAYER,
        )
        await self.session.commit()

        access_token = create_access_token(subject=user.id, role=user.role.value)
        refresh_token = create_refresh_token(subject=user.id)

        return TokenResponse(
            access_token=access_token,
            refresh_token=refresh_token,
            token_type="bearer",
            expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        )

    async def create_guest(self, full_name: str, phone: Optional[str] = None) -> User:
        """Create a guest account. Flushes but does not commit, so the caller's
        transaction decides whether the guest is kept."""
        return await self.user_repo.create(
            email=f"guest-{uuid.uuid4().hex}@{GUEST_EMAIL_DOMAIN}",
            hashed_password=hash_password(secrets.token_urlsafe(32)),
            full_name=full_name,
            phone=phone,
            role=UserRole.PLAYER,
            is_guest=True,
        )

    async def claim_guest(self, user: User, payload: ClaimGuestRequest) -> TokenResponse:
        if not user.is_guest:
            raise AppException(400, "NOT_A_GUEST", "This account already has an email and password.")

        existing = await self.user_repo.get_by_email(payload.email)
        if existing:
            raise EntityAlreadyExistsException("User", "email", payload.email)

        user.email = payload.email.lower()
        user.hashed_password = hash_password(payload.password)
        user.is_guest = False
        await self.session.commit()
        return issue_tokens(user)

    async def claim_profile(self, payload: ClaimProfileRequest) -> TokenResponse:
        """Turn an unclaimed profile into a real account from a claim link, keeping its stats."""
        try:
            data = decode_token(payload.token)
            if data.get("type") != "claim":
                raise ValueError("wrong token type")
            user_id = uuid.UUID(data["sub"])
        except Exception:
            raise AppException(400, "INVALID_CLAIM_LINK", "This claim link is invalid or has expired.")
        user = await self.user_repo.get_by_id(user_id)
        if not user or not user.is_active:
            raise AppException(400, "INVALID_CLAIM_LINK", "This claim link is invalid or has expired.")
        return await self.claim_guest(user, payload)

    async def authenticate(self, payload: LoginRequest) -> TokenResponse:
        user = await self.user_repo.get_by_email(payload.email)
        if not user or not verify_password(payload.password, user.hashed_password):
            raise UnauthorizedException("Invalid email or password.")

        if not user.is_active:
            raise UnauthorizedException("User account is disabled.")

        access_token = create_access_token(subject=user.id, role=user.role.value)
        refresh_token = create_refresh_token(subject=user.id)

        return TokenResponse(
            access_token=access_token,
            refresh_token=refresh_token,
            token_type="bearer",
            expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        )

    async def refresh_tokens(self, refresh_token_str: str) -> TokenResponse:
        try:
            payload = decode_token(refresh_token_str)
            if payload.get("type") != "refresh":
                raise UnauthorizedException("Invalid token type.")
            user_id = uuid.UUID(payload["sub"])
        except Exception:
            raise UnauthorizedException("Invalid or expired refresh token.")

        user = await self.user_repo.get_by_id(user_id)
        if not user or not user.is_active:
            raise UnauthorizedException("User not found or inactive.")

        new_access_token = create_access_token(subject=user.id, role=user.role.value)
        new_refresh_token = create_refresh_token(subject=user.id)

        return TokenResponse(
            access_token=new_access_token,
            refresh_token=new_refresh_token,
            token_type="bearer",
            expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        )
