import uuid
from typing import List, Optional
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.modules.teams.models import RequestStatus
from app.modules.teams.schemas import (
    CaptaincyTransferRequest,
    RequestStatusUpdate,
    TeamCreate,
    TeamInvitationCreate,
    TeamInvitationRead,
    TeamMemberRead,
    TeamMembershipRequestCreate,
    TeamMembershipRequestRead,
    TeamRead,
    TeamUpdate,
)
from app.modules.teams.service import TeamService
from app.modules.users.models import User

router = APIRouter(tags=["Teams & Memberships"])


@router.get(
    "/teams",
    response_model=List[TeamRead],
    status_code=status.HTTP_200_OK,
    summary="Search and discover teams",
)
async def list_teams(
    sport_id: Optional[uuid.UUID] = Query(None),
    city: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    recruiting_only: bool = Query(False),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    """List and search teams with optional filters for sport, city, or name."""
    service = TeamService(db)
    teams = await service.list_teams(
        sport_id=sport_id,
        city=city,
        search=search,
        recruiting_only=recruiting_only,
        skip=skip,
        limit=limit,
    )
    # Populate member_count on response models
    for t in teams:
        t.member_count = len(t.members)
    return teams


@router.post(
    "/teams",
    response_model=TeamRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new team",
)
async def create_team(
    payload: TeamCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Create a new team. The creating user is automatically assigned as Team Captain."""
    service = TeamService(db)
    team = await service.create_team(current_user, payload)
    team.member_count = len(team.members)
    return team


@router.get(
    "/teams/{team_id}",
    response_model=TeamRead,
    status_code=status.HTTP_200_OK,
    summary="Get team profile and roster",
)
async def get_team(
    team_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    """Retrieve full team profile with members and sport info."""
    service = TeamService(db)
    team = await service.get_team(team_id)
    team.member_count = len(team.members)
    return team


@router.put(
    "/teams/{team_id}",
    response_model=TeamRead,
    status_code=status.HTTP_200_OK,
    summary="Update team details (Captain only)",
)
async def update_team(
    team_id: uuid.UUID,
    payload: TeamUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Update team info such as description, city, logo, or recruiting status."""
    service = TeamService(db)
    team = await service.update_team(current_user, team_id, payload)
    team.member_count = len(team.members)
    return team


@router.get(
    "/teams/{team_id}/members",
    response_model=List[TeamMemberRead],
    status_code=status.HTTP_200_OK,
    summary="View team roster",
)
async def get_team_roster(
    team_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    """View list of all members on this team."""
    service = TeamService(db)
    team = await service.get_team(team_id)
    return team.members


@router.delete(
    "/teams/{team_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a team member (Captain only)",
)
async def remove_member(
    team_id: uuid.UUID,
    user_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Remove a player from the team roster."""
    service = TeamService(db)
    await service.remove_member(current_user, team_id, user_id)


@router.post(
    "/teams/{team_id}/leave",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Leave a team",
)
async def leave_team(
    team_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Leave a team. Captains must transfer captaincy first if other members exist."""
    service = TeamService(db)
    await service.leave_team(current_user, team_id)


@router.post(
    "/teams/{team_id}/transfer-captaincy",
    response_model=TeamRead,
    status_code=status.HTTP_200_OK,
    summary="Transfer team captaincy (Captain only)",
)
async def transfer_captaincy(
    team_id: uuid.UUID,
    payload: CaptaincyTransferRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Transfer captaincy to another member on the team."""
    service = TeamService(db)
    team = await service.transfer_captaincy(current_user, team_id, payload.new_captain_user_id)
    team.member_count = len(team.members)
    return team


# --- Invitations ---
@router.post(
    "/teams/{team_id}/invitations",
    response_model=TeamInvitationRead,
    status_code=status.HTTP_201_CREATED,
    summary="Invite a player to the team (Captain only)",
)
async def invite_player(
    team_id: uuid.UUID,
    payload: TeamInvitationCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Captain sends invitation to a specific user to join the team."""
    service = TeamService(db)
    return await service.invite_player(current_user, team_id, payload)


@router.get(
    "/teams/{team_id}/invitations",
    response_model=List[TeamInvitationRead],
    status_code=status.HTTP_200_OK,
    summary="List team invitations (Captain only)",
)
async def list_team_invitations(
    team_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List all sent invitations for a team."""
    service = TeamService(db)
    return await service.list_team_invitations(current_user, team_id)


@router.get(
    "/invitations/me",
    response_model=List[TeamInvitationRead],
    status_code=status.HTTP_200_OK,
    summary="List invitations received by current user",
)
async def list_my_invitations(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List all team invitations received by the authenticated user."""
    service = TeamService(db)
    return await service.list_my_invitations(current_user)


@router.put(
    "/invitations/{invitation_id}/status",
    response_model=TeamInvitationRead,
    status_code=status.HTTP_200_OK,
    summary="Accept or reject a team invitation",
)
async def respond_to_invitation(
    invitation_id: uuid.UUID,
    payload: RequestStatusUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Invited user accepts or rejects a team invitation."""
    service = TeamService(db)
    return await service.respond_to_invitation(current_user, invitation_id, payload.status)


# --- Membership Requests ---
@router.post(
    "/teams/{team_id}/join-requests",
    response_model=TeamMembershipRequestRead,
    status_code=status.HTTP_201_CREATED,
    summary="Request to join a team",
)
async def request_to_join(
    team_id: uuid.UUID,
    payload: TeamMembershipRequestCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Player submits a request to join an open/recruiting team."""
    service = TeamService(db)
    return await service.request_to_join(current_user, team_id, payload)


@router.get(
    "/teams/{team_id}/join-requests",
    response_model=List[TeamMembershipRequestRead],
    status_code=status.HTTP_200_OK,
    summary="List join requests for a team (Captain only)",
)
async def list_team_join_requests(
    team_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Captain views all pending/historical join requests for their team."""
    service = TeamService(db)
    return await service.list_team_join_requests(current_user, team_id)


@router.get(
    "/join-requests/me",
    response_model=List[TeamMembershipRequestRead],
    status_code=status.HTTP_200_OK,
    summary="List join requests submitted by current user",
)
async def list_my_join_requests(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List all team join requests submitted by the authenticated user."""
    service = TeamService(db)
    return await service.list_my_join_requests(current_user)


@router.put(
    "/teams/{team_id}/join-requests/{request_id}/status",
    response_model=TeamMembershipRequestRead,
    status_code=status.HTTP_200_OK,
    summary="Accept or reject a join request (Captain only)",
)
async def respond_to_join_request(
    team_id: uuid.UUID,
    request_id: uuid.UUID,
    payload: RequestStatusUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Captain approves or rejects a membership request."""
    service = TeamService(db)
    return await service.respond_to_join_request(current_user, team_id, request_id, payload.status)
