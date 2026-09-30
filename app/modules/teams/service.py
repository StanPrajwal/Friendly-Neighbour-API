import re
import uuid
from typing import List, Optional
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    AppException,
    EntityAlreadyExistsException,
    EntityNotFoundException,
    ForbiddenException,
)
from app.modules.teams.models import (
    Team,
    TeamMember,
    TeamInvitation,
    TeamMembershipRequest,
    TeamRole,
    RequestStatus,
)
from app.modules.teams.repository import (
    TeamRepository,
    TeamMemberRepository,
    TeamInvitationRepository,
    TeamRequestRepository,
)
from app.modules.teams.schemas import (
    TeamCreate,
    TeamUpdate,
    TeamInvitationCreate,
    TeamMembershipRequestCreate,
)
from app.modules.notifications.models import NotificationType
from app.modules.notifications.service import NotificationService
from app.modules.users.models import User, UserRole
from app.modules.users.repository import UserRepository, SportRepository


def slugify(text: str) -> str:
    text = text.lower().strip()
    text = re.sub(r"[^\w\s-]", "", text)
    text = re.sub(r"[\s_-]+", "-", text)
    return text.strip("-")


class TeamService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.team_repo = TeamRepository(session)
        self.member_repo = TeamMemberRepository(session)
        self.invitation_repo = TeamInvitationRepository(session)
        self.request_repo = TeamRequestRepository(session)
        self.user_repo = UserRepository(session)
        self.sport_repo = SportRepository(session)
        self.notif_service = NotificationService(session)

    async def get_team_or_404(self, team_id: uuid.UUID) -> Team:
        team = await self.team_repo.get_by_id(team_id)
        if not team:
            raise EntityNotFoundException("Team", team_id)
        return team

    async def verify_captain(self, team: Team, user: User) -> None:
        if team.captain_id != user.id and user.role != UserRole.ADMIN:
            raise ForbiddenException("Only the team captain can perform this operation.")

    async def create_team(self, user: User, payload: TeamCreate) -> Team:
        # Validate sport exists
        sport = await self.sport_repo.get_by_id(payload.sport_id)
        if not sport:
            raise EntityNotFoundException("Sport", payload.sport_id)

        # Check name uniqueness
        existing = await self.team_repo.get_by_name(payload.name)
        if existing:
            raise EntityAlreadyExistsException("Team", "name", payload.name)

        base_slug = slugify(payload.name)
        slug = f"{base_slug}-{uuid.uuid4().hex[:6]}"

        team = await self.team_repo.create(
            name=payload.name,
            slug=slug,
            sport_id=payload.sport_id,
            captain_id=user.id,
            description=payload.description,
            city=payload.city,
            logo_url=payload.logo_url,
            is_recruiting=payload.is_recruiting,
        )

        # Ensure user role is promoted to CAPTAIN if currently PLAYER
        if user.role == UserRole.PLAYER:
            user.role = UserRole.CAPTAIN
            await self.session.flush()

        await self.session.commit()
        return team

    async def update_team(self, user: User, team_id: uuid.UUID, payload: TeamUpdate) -> Team:
        team = await self.get_team_or_404(team_id)
        await self.verify_captain(team, user)

        if payload.name and payload.name.lower() != team.name.lower():
            existing = await self.team_repo.get_by_name(payload.name)
            if existing:
                raise EntityAlreadyExistsException("Team", "name", payload.name)

        updated = await self.team_repo.update(team, payload.model_dump(exclude_unset=True))
        await self.session.commit()
        return updated

    async def get_team(self, team_id: uuid.UUID) -> Team:
        return await self.get_team_or_404(team_id)

    async def list_teams(
        self,
        sport_id: Optional[uuid.UUID] = None,
        city: Optional[str] = None,
        search: Optional[str] = None,
        recruiting_only: bool = False,
        skip: int = 0,
        limit: int = 50,
    ) -> List[Team]:
        return await self.team_repo.list_teams(
            sport_id=sport_id,
            city=city,
            search=search,
            recruiting_only=recruiting_only,
            skip=skip,
            limit=limit,
        )

    # --- Membership Management ---
    async def remove_member(self, user: User, team_id: uuid.UUID, target_user_id: uuid.UUID) -> None:
        team = await self.get_team_or_404(team_id)
        await self.verify_captain(team, user)

        if target_user_id == team.captain_id:
            raise AppException(400, "CANNOT_REMOVE_CAPTAIN", "Captain cannot be removed from their own team.")

        member = await self.member_repo.get_member(team_id, target_user_id)
        if not member:
            raise EntityNotFoundException("TeamMember", target_user_id)

        await self.member_repo.remove_member(member)
        await self.session.commit()

    async def leave_team(self, user: User, team_id: uuid.UUID) -> None:
        team = await self.get_team_or_404(team_id)
        member = await self.member_repo.get_member(team_id, user.id)
        if not member:
            raise AppException(400, "NOT_A_MEMBER", "You are not a member of this team.")

        if team.captain_id == user.id:
            # Check if other members exist
            all_members = await self.member_repo.list_by_team(team_id)
            if len(all_members) > 1:
                raise AppException(
                    400,
                    "CAPTAIN_MUST_TRANSFER",
                    "As captain, you must transfer captaincy to another member before leaving.",
                )

        await self.member_repo.remove_member(member)
        await self.session.commit()

    async def transfer_captaincy(
        self, user: User, team_id: uuid.UUID, new_captain_user_id: uuid.UUID
    ) -> Team:
        team = await self.get_team_or_404(team_id)
        await self.verify_captain(team, user)

        if new_captain_user_id == user.id:
            return team

        # Verify new captain is an existing team member
        new_captain_member = await self.member_repo.get_member(team_id, new_captain_user_id)
        if not new_captain_member:
            raise AppException(400, "TARGET_NOT_MEMBER", "New captain must be an existing team member.")

        old_captain_member = await self.member_repo.get_member(team_id, user.id)

        # Atomic role update
        team.captain_id = new_captain_user_id
        new_captain_member.role = TeamRole.CAPTAIN
        if old_captain_member:
            old_captain_member.role = TeamRole.MEMBER

        # Promote user record role
        target_user = await self.user_repo.get_by_id(new_captain_user_id)
        if target_user and target_user.role == UserRole.PLAYER:
            target_user.role = UserRole.CAPTAIN

        await self.session.commit()
        return await self.get_team_or_404(team_id)

    # --- Invitations ---
    async def invite_player(
        self, user: User, team_id: uuid.UUID, payload: TeamInvitationCreate
    ) -> TeamInvitation:
        team = await self.get_team_or_404(team_id)
        await self.verify_captain(team, user)

        invitee = await self.user_repo.get_by_id(payload.invitee_id)
        if not invitee:
            raise EntityNotFoundException("User", payload.invitee_id)

        existing_member = await self.member_repo.get_member(team_id, payload.invitee_id)
        if existing_member:
            raise AppException(409, "ALREADY_MEMBER", "User is already a member of this team.")

        pending = await self.invitation_repo.get_pending(team_id, payload.invitee_id)
        if pending:
            raise AppException(409, "INVITATION_PENDING", "An invitation has already been sent to this player.")

        invitation = await self.invitation_repo.create(
            team_id=team_id,
            inviter_id=user.id,
            invitee_id=payload.invitee_id,
            message=payload.message,
        )
        await self.notif_service.send_notification(
            user_id=payload.invitee_id,
            notification_type=NotificationType.TEAM_INVITATION,
            title=f"Team Invitation from {team.name}",
            message=f"{user.full_name} invited you to join team '{team.name}'.",
            data={"team_id": str(team.id), "invitation_id": str(invitation.id)},
        )
        await self.session.commit()
        return invitation

    async def respond_to_invitation(
        self, user: User, invitation_id: uuid.UUID, status: RequestStatus
    ) -> TeamInvitation:
        invitation = await self.invitation_repo.get_by_id(invitation_id)
        if not invitation:
            raise EntityNotFoundException("TeamInvitation", invitation_id)

        if invitation.invitee_id != user.id:
            raise ForbiddenException("You cannot respond to an invitation sent to another user.")

        if invitation.status != RequestStatus.PENDING:
            raise AppException(400, "ALREADY_RESPONDED", "This invitation is no longer pending.")

        if status == RequestStatus.ACCEPTED:
            # Check not already member
            member = await self.member_repo.get_member(invitation.team_id, user.id)
            if not member:
                await self.member_repo.add_member(invitation.team_id, user.id, TeamRole.MEMBER)

        updated = await self.invitation_repo.update_status(invitation, status)
        await self.session.commit()
        return updated

    async def list_team_invitations(self, user: User, team_id: uuid.UUID) -> List[TeamInvitation]:
        team = await self.get_team_or_404(team_id)
        await self.verify_captain(team, user)
        return await self.invitation_repo.list_by_team(team_id)

    async def list_my_invitations(self, user: User) -> List[TeamInvitation]:
        return await self.invitation_repo.list_by_user(user.id)

    # --- Membership Requests ---
    async def request_to_join(
        self, user: User, team_id: uuid.UUID, payload: TeamMembershipRequestCreate
    ) -> TeamMembershipRequest:
        team = await self.get_team_or_404(team_id)

        if not team.is_recruiting:
            raise AppException(400, "NOT_RECRUITING", "This team is currently not accepting new members.")

        existing_member = await self.member_repo.get_member(team_id, user.id)
        if existing_member:
            raise AppException(409, "ALREADY_MEMBER", "You are already a member of this team.")

        pending = await self.request_repo.get_pending(team_id, user.id)
        if pending:
            raise AppException(409, "REQUEST_PENDING", "You already have a pending join request for this team.")

        req = await self.request_repo.create(
            team_id=team_id,
            user_id=user.id,
            message=payload.message,
        )
        if team.captain_id and team.captain_id != user.id:
            await self.notif_service.send_notification(
                user_id=team.captain_id,
                notification_type=NotificationType.MEMBERSHIP_REQUEST,
                title=f"New Join Request for {team.name}",
                message=f"{user.full_name} requested to join team '{team.name}'.",
                data={"team_id": str(team.id), "request_id": str(req.id)},
            )
        await self.session.commit()
        return req

    async def respond_to_join_request(
        self, user: User, team_id: uuid.UUID, request_id: uuid.UUID, status: RequestStatus
    ) -> TeamMembershipRequest:
        team = await self.get_team_or_404(team_id)
        await self.verify_captain(team, user)

        req = await self.request_repo.get_by_id(request_id)
        if not req or req.team_id != team_id:
            raise EntityNotFoundException("TeamMembershipRequest", request_id)

        if req.status != RequestStatus.PENDING:
            raise AppException(400, "ALREADY_RESPONDED", "This request is no longer pending.")

        if status == RequestStatus.ACCEPTED:
            member = await self.member_repo.get_member(team_id, req.user_id)
            if not member:
                await self.member_repo.add_member(team_id, req.user_id, TeamRole.MEMBER)

        updated = await self.request_repo.update_status(req, status)
        await self.notif_service.send_notification(
            user_id=req.user_id,
            notification_type=NotificationType.MEMBERSHIP_REQUEST,
            title=f"Join Request {status.value.capitalize()} by {team.name}",
            message=f"Your request to join team '{team.name}' has been {status.value.lower()}.",
            data={"team_id": str(team.id)},
        )
        await self.session.commit()
        return updated

    async def list_team_join_requests(self, user: User, team_id: uuid.UUID) -> List[TeamMembershipRequest]:
        team = await self.get_team_or_404(team_id)
        await self.verify_captain(team, user)
        return await self.request_repo.list_by_team(team_id)

    async def list_my_join_requests(self, user: User) -> List[TeamMembershipRequest]:
        return await self.request_repo.list_by_user(user.id)
