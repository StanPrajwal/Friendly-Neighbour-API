import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.modules.match_requests.models import MatchRequestStatus
from app.modules.match_requests.schemas import (
    MatchRequestCreate,
    MatchRequestRead,
    MatchRequestResponse,
    MatchRequestSendResult,
    PlayerCard,
)
from app.modules.match_requests.service import MatchRequestService
from app.modules.users.models import SkillLevel, User

router = APIRouter(tags=["Find Players & Match Requests"])


@router.get(
    "/matches/{match_id}/find-players",
    response_model=List[PlayerCard],
    status_code=status.HTTP_200_OK,
    summary="Findable players who suit this match, best fit first (organizer only)",
)
async def find_players(
    match_id: uuid.UUID,
    tags: Optional[List[str]] = Query(None, description="Strength keys; players with any of them"),
    skill_level: Optional[SkillLevel] = Query(None),
    max_distance_km: Optional[float] = Query(None, gt=0, le=50),
    played_with_me: bool = Query(False),
    available_only: bool = Query(False, description="Only players usually free at this match's time"),
    min_rating: Optional[float] = Query(None, ge=0, le=10),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Sport, area and time come from the match; only players who opted in to being found are listed."""
    service = MatchRequestService(db)
    return await service.find_players(
        current_user,
        match_id,
        tags=tags,
        skill_level=skill_level.value if skill_level else None,
        max_distance_km=max_distance_km,
        played_with_me=played_with_me,
        available_only=available_only,
        min_rating=min_rating,
    )


@router.post(
    "/matches/{match_id}/requests",
    response_model=MatchRequestSendResult,
    status_code=status.HTTP_201_CREATED,
    summary="Ask up to 10 players to join this match (organizer only)",
)
async def send_match_requests(
    match_id: uuid.UUID,
    payload: MatchRequestCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Players who can't be asked (already in, declined, limits reached) are returned in `skipped` with a reason."""
    service = MatchRequestService(db)
    return await service.send_requests(current_user, match_id, payload)


@router.get(
    "/matches/{match_id}/requests",
    response_model=List[MatchRequestRead],
    status_code=status.HTTP_200_OK,
    summary="Requests sent for this match and their status (organizer only)",
)
async def list_match_requests(
    match_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = MatchRequestService(db)
    return await service.list_for_match(current_user, match_id)


@router.delete(
    "/matches/{match_id}/requests/{request_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Withdraw a pending request (organizer only)",
)
async def cancel_match_request(
    match_id: uuid.UUID,
    request_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = MatchRequestService(db)
    await service.cancel(current_user, match_id, request_id)


@router.get(
    "/match-requests/me",
    response_model=List[MatchRequestRead],
    status_code=status.HTTP_200_OK,
    summary="Match requests sent to me",
)
async def my_match_requests(
    status_filter: Optional[MatchRequestStatus] = Query(None, alias="status"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = MatchRequestService(db)
    return await service.my_requests(current_user, status_filter)


@router.put(
    "/match-requests/{request_id}",
    response_model=MatchRequestRead,
    status_code=status.HTTP_200_OK,
    summary="Accept (join the match) or decline a request",
)
async def respond_to_match_request(
    request_id: uuid.UUID,
    payload: MatchRequestResponse,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Accepting joins the match like any player: confirmed if there's a spot, otherwise the waitlist."""
    service = MatchRequestService(db)
    return await service.respond(current_user, request_id, payload)
