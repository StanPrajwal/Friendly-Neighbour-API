import uuid
from typing import AsyncGenerator, Callable, List
from fastapi import Depends, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession
import jwt

from app.core.database import get_db
from app.core.exceptions import AppException, ForbiddenException, UnauthorizedException
from app.core.security import decode_token
from app.modules.users.models import User, UserRole
from app.modules.users.repository import UserRepository

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/token", auto_error=False)


async def get_current_user(
    db: AsyncSession = Depends(get_db),
    token: str = Depends(oauth2_scheme),
) -> User:
    if not token:
        raise UnauthorizedException("Authentication token required.")

    try:
        payload = decode_token(token)
        token_type = payload.get("type")
        if token_type != "access":
            raise UnauthorizedException("Invalid token type.")
        user_id_str = payload.get("sub")
        if not user_id_str:
            raise UnauthorizedException("Token missing subject identifier.")
        user_id = uuid.UUID(user_id_str)
    except jwt.PyJWTError:
        raise UnauthorizedException("Could not validate credentials or token expired.")

    user_repo = UserRepository(db)
    user = await user_repo.get_by_id(user_id)
    if not user:
        raise UnauthorizedException("User no longer exists.")

    if not user.is_active:
        raise AppException(
            status_code=status.HTTP_403_FORBIDDEN,
            code="ACCOUNT_INACTIVE",
            message="User account is deactivated.",
        )

    return user


async def get_optional_current_user(
    db: AsyncSession = Depends(get_db),
    token: str = Depends(oauth2_scheme),
) -> User | None:
    """Optional authentication dependency; returns User if valid token supplied, else None."""
    if not token:
        return None
    try:
        payload = decode_token(token)
        # Only access tokens sign someone in; refresh and claim tokens must not
        if payload.get("type") != "access":
            return None
        user_id_str = payload.get("sub")
        if not user_id_str:
            return None
        user_repo = UserRepository(db)
        return await user_repo.get_by_id(uuid.UUID(user_id_str))
    except Exception:
        return None


def require_role(*allowed_roles: UserRole) -> Callable:
    """Dependency factory to enforce Role-Based Access Control."""
    async def role_checker(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed_roles:
            raise ForbiddenException(
                f"Action requires one of the following roles: {[r.value for r in allowed_roles]}"
            )
        return current_user

    return role_checker
