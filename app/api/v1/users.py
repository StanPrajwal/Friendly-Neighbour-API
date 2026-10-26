from typing import List
from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.core.exceptions import EntityNotFoundException
from app.modules.users.models import User
from app.modules.users.schemas import (
    PlayerProfileRead,
    PlayerProfileUpdate,
    SportRead,
    StrengthTagRead,
    UserRead,
    UserUpdate,
)
from app.modules.users.service import ProfileService, SportService, UserService
from app.modules.users.strengths import STRENGTH_TAGS

router = APIRouter(tags=["Users & Profiles"])


@router.get(
    "/users/me",
    response_model=UserRead,
    status_code=status.HTTP_200_OK,
    summary="Get current user details",
)
async def get_current_user_info(
    current_user: User = Depends(get_current_user),
):
    """Retrieve profile and credentials of the authenticated user."""
    return current_user


@router.put(
    "/users/me",
    response_model=UserRead,
    status_code=status.HTTP_200_OK,
    summary="Update current user basic information",
)
async def update_current_user_info(
    payload: UserUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Update full name or phone number for current user."""
    service = UserService(db)
    return await service.update_user(current_user, payload)


@router.get(
    "/users/me/profile",
    response_model=PlayerProfileRead,
    status_code=status.HTTP_200_OK,
    summary="Get current player profile",
)
async def get_player_profile(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve player profile with sport preferences."""
    service = ProfileService(db)
    return await service.get_profile(current_user.id)


@router.put(
    "/users/me/profile",
    response_model=PlayerProfileRead,
    status_code=status.HTTP_200_OK,
    summary="Update player profile and sport preferences",
)
async def update_player_profile(
    payload: PlayerProfileUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Update bio, city, preferred side, and sport preferences (skill levels, positions)."""
    service = ProfileService(db)
    return await service.update_profile(current_user.id, payload)


@router.get(
    "/sports",
    response_model=List[SportRead],
    status_code=status.HTTP_200_OK,
    summary="List available sports",
)
async def list_sports(
    db: AsyncSession = Depends(get_db),
):
    """List all supported sports in the community (e.g. Cricket, Football)."""
    service = SportService(db)
    return await service.list_sports()


@router.get(
    "/sports/{slug}/strength-tags",
    response_model=List[StrengthTagRead],
    status_code=status.HTTP_200_OK,
    summary="Strengths a player can pick for this sport (max 3)",
)
async def list_strength_tags(slug: str):
    """Fixed list so organizers can filter on it, e.g. Fast bowler, Finisher, Goalkeeper."""
    tags = STRENGTH_TAGS.get(slug)
    if tags is None:
        raise EntityNotFoundException("Sport", slug)
    return [StrengthTagRead(key=key, label=label) for key, label in tags.items()]
