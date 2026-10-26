import uuid
from typing import List, Optional
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.core.rate_limit import guest_join_rate_limiter
from app.modules.matches.models import MatchType, MatchStatus, ChallengeStatus, RuleMode
from app.modules.matches.schemas import (
    GuestJoinRequest,
    GuestJoinResponse,
    MatchCreate,
    MatchRead,
    MatchUpdate,
    MatchRulesUpdate,
    MatchJoinResponse,
    MatchChallengeCreate,
    MatchChallengeRead,
)
from app.modules.matches.service import MatchService
from app.modules.users.models import User

router = APIRouter(tags=["Matches & Automatic Joining"])


@router.get(
    "/matches",
    response_model=List[MatchRead],
    status_code=status.HTTP_200_OK,
    summary="Search and discover matches",
)
async def list_matches(
    sport_id: Optional[uuid.UUID] = Query(None),
    city: Optional[str] = Query(None),
    date_str: Optional[str] = Query(None),
    available_slots_only: bool = Query(False),
    match_type: Optional[MatchType] = Query(None),
    skill_level: Optional[str] = Query(None),
    rule_mode: Optional[RuleMode] = Query(None),
    search: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    """Filter matches by sport, location, available capacity, match type, skill level, or rule mode."""
    service = MatchService(db)
    return await service.list_matches(
        sport_id=sport_id,
        city=city,
        date_str=date_str,
        available_slots_only=available_slots_only,
        match_type=match_type,
        skill_level=skill_level,
        rule_mode=rule_mode,
        search=search,
        skip=skip,
        limit=limit,
    )


@router.post(
    "/matches",
    response_model=MatchRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new match (Captain only)",
)
async def create_match(
    payload: MatchCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Team captain organizes a new open, recruiting, or challenged sports fixture."""
    service = MatchService(db)
    return await service.create_match(current_user, payload)


@router.get(
    "/matches/{match_id}",
    response_model=MatchRead,
    status_code=status.HTTP_200_OK,
    summary="Get match details and participants",
)
async def get_match(
    match_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    """Retrieve full match details, venue, time, roster, and available slots."""
    service = MatchService(db)
    return await service.get_match(match_id)


@router.put(
    "/matches/{match_id}",
    response_model=MatchRead,
    status_code=status.HTTP_200_OK,
    summary="Update match info (Creator only)",
)
async def update_match(
    match_id: uuid.UUID,
    payload: MatchUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Update venue, time, or rules for an upcoming match."""
    service = MatchService(db)
    return await service.update_match(current_user, match_id, payload)


@router.patch(
    "/matches/{match_id}/rules",
    response_model=MatchRead,
    status_code=status.HTTP_200_OK,
    summary="Update casual/standard rules before game starts (Creator only)",
)
async def update_match_rules(
    match_id: uuid.UUID,
    payload: MatchRulesUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Allow match creator to adjust casual/standard rules, time limits, overs, and house rules before play."""
    service = MatchService(db)
    return await service.update_match_rules(current_user, match_id, payload)


@router.post(
    "/matches/{match_id}/join",
    response_model=MatchJoinResponse,
    status_code=status.HTTP_200_OK,
    summary="Automatically join match with concurrency locking",
)
async def join_match(
    match_id: uuid.UUID,
    team_side: str = Query("UNASSIGNED"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Player selects Join.
    Uses database row-level locking to prevent overbooking. Confirms automatically if slot is open.
    """
    service = MatchService(db)
    return await service.join_match(current_user, match_id, team_side=team_side)


@router.post(
    "/matches/{match_id}/guest-join",
    response_model=GuestJoinResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(guest_join_rate_limiter)],
    summary="Join from a shared link with just a name (no account needed)",
)
async def guest_join_match(
    match_id: uuid.UUID,
    payload: GuestJoinRequest,
    team_side: str = Query("UNASSIGNED"),
    db: AsyncSession = Depends(get_db),
):
    """
    Someone opens a WhatsApp invite link and joins with their name.
    Creates a guest account, joins it like a normal player (same locking and waitlist),
    and returns tokens so the browser stays signed in as that guest.
    """
    service = MatchService(db)
    return await service.guest_join(match_id, payload, team_side=team_side)


@router.post(
    "/matches/{match_id}/withdraw",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Withdraw from match",
)
async def withdraw_from_match(
    match_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Player withdraws from match. Re-opens capacity or promotes first waitlisted player."""
    service = MatchService(db)
    await service.withdraw_from_match(current_user, match_id)


@router.delete(
    "/matches/{match_id}/participants/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove participant (Captain only)",
)
async def remove_participant(
    match_id: uuid.UUID,
    user_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Captain removes a participant from the match roster."""
    service = MatchService(db)
    await service.remove_participant(current_user, match_id, user_id)


@router.post(
    "/matches/{match_id}/cancel",
    response_model=MatchRead,
    status_code=status.HTTP_200_OK,
    summary="Cancel match (Captain only)",
)
async def cancel_match(
    match_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Captain cancels the match. Prevents all subsequent joins."""
    service = MatchService(db)
    return await service.cancel_match(current_user, match_id)


# --- Opponent Challenges ---
@router.post(
    "/matches/{match_id}/challenges",
    response_model=MatchChallengeRead,
    status_code=status.HTTP_201_CREATED,
    summary="Challenge an opposing team (Captain only)",
)
async def challenge_opposing_team(
    match_id: uuid.UUID,
    payload: MatchChallengeCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Host team captain challenges another team to this match."""
    service = MatchService(db)
    return await service.send_challenge(current_user, match_id, payload)


@router.put(
    "/challenges/{challenge_id}/status",
    response_model=MatchChallengeRead,
    status_code=status.HTTP_200_OK,
    summary="Accept or reject a match challenge",
)
async def respond_to_challenge(
    challenge_id: uuid.UUID,
    status: ChallengeStatus = Query(..., description="ACCEPTED or REJECTED"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Challenged team captain accepts or declines the challenge."""
    service = MatchService(db)
    return await service.respond_to_challenge(current_user, challenge_id, status)
