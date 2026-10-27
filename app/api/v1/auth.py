from fastapi import APIRouter, Depends, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.core.rate_limit import auth_rate_limiter, refresh_rate_limiter
from app.modules.auth.schemas import (
    ClaimGuestRequest,
    ClaimProfileRequest,
    LoginRequest,
    RefreshTokenRequest,
    RegisterRequest,
    TokenResponse,
)
from app.modules.auth.service import AuthService
from app.modules.users.models import User

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(auth_rate_limiter)],
    summary="Register a new player",
)
async def register(
    payload: RegisterRequest,
    db: AsyncSession = Depends(get_db),
):
    """Register a new user account. New accounts always start as PLAYER."""
    service = AuthService(db)
    return await service.register(payload)


@router.post(
    "/login",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(auth_rate_limiter)],
    summary="Login with email and password",
)
async def login(
    payload: LoginRequest,
    db: AsyncSession = Depends(get_db),
):
    """Authenticate with JSON payload and receive JWT access & refresh tokens."""
    service = AuthService(db)
    return await service.authenticate(payload)


@router.post(
    "/token",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(auth_rate_limiter)],
    summary="OAuth2 compatible token login for Swagger UI",
    include_in_schema=False,
)
async def login_oauth2_form(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db),
):
    """OAuth2 password form endpoint for Swagger UI authorization button."""
    service = AuthService(db)
    login_req = LoginRequest(email=form_data.username, password=form_data.password)
    return await service.authenticate(login_req)


@router.post(
    "/refresh",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(refresh_rate_limiter)],
    summary="Refresh access token",
)
async def refresh_token(
    payload: RefreshTokenRequest,
    db: AsyncSession = Depends(get_db),
):
    """Generate a new access token using a valid refresh token."""
    service = AuthService(db)
    return await service.refresh_tokens(payload.refresh_token)


@router.post(
    "/claim-guest",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(auth_rate_limiter)],
    summary="Save a guest account with an email and password",
)
async def claim_guest_account(
    payload: ClaimGuestRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """A guest who joined from a shared link sets an email and password so they can log in on any device."""
    service = AuthService(db)
    return await service.claim_guest(current_user, payload)


@router.post(
    "/claim-profile",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(auth_rate_limiter)],
    summary="Claim a profile from a claim link (e.g. a player added to a tournament roster)",
)
async def claim_profile(
    payload: ClaimProfileRequest,
    db: AsyncSession = Depends(get_db),
):
    """The player sets an email and password; their tournament stats stay with the account."""
    service = AuthService(db)
    return await service.claim_profile(payload)
