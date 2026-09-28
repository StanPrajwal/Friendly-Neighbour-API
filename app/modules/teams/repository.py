import uuid
from datetime import datetime, timezone
from typing import List, Optional
from sqlalchemy import select, or_, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.teams.models import (
    Team,
    TeamMember,
    TeamInvitation,
    TeamMembershipRequest,
    TeamRole,
    RequestStatus,
)


class TeamRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_id(self, team_id: uuid.UUID) -> Optional[Team]:
        stmt = (
            select(Team)
            .where(Team.id == team_id)
            .options(
                selectinload(Team.sport),
                selectinload(Team.captain),
                selectinload(Team.members).selectinload(TeamMember.user),
            )
        )
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def get_by_name(self, name: str) -> Optional[Team]:
        stmt = select(Team).where(func.lower(Team.name) == name.lower())
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def list_teams(
        self,
        sport_id: Optional[uuid.UUID] = None,
        city: Optional[str] = None,
        search: Optional[str] = None,
        recruiting_only: bool = False,
        skip: int = 0,
        limit: int = 50,
    ) -> List[Team]:
        stmt = (
            select(Team)
            .options(
                selectinload(Team.sport),
                selectinload(Team.captain),
                selectinload(Team.members).selectinload(TeamMember.user),
            )
            .order_by(Team.created_at.desc())
        )

        if sport_id:
            stmt = stmt.where(Team.sport_id == sport_id)
        if city:
            stmt = stmt.where(func.lower(Team.city) == city.lower())
        if recruiting_only:
            stmt = stmt.where(Team.is_recruiting.is_(True))
        if search:
            search_filter = f"%{search.lower()}%"
            stmt = stmt.where(
                or_(
                    func.lower(Team.name).like(search_filter),
                    func.lower(Team.description).like(search_filter),
                    func.lower(Team.city).like(search_filter),
                )
            )

        stmt = stmt.offset(skip).limit(limit)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def create(
        self,
        name: str,
        slug: str,
        sport_id: uuid.UUID,
        captain_id: uuid.UUID,
        description: Optional[str] = None,
        city: Optional[str] = None,
        logo_url: Optional[str] = None,
        is_recruiting: bool = True,
    ) -> Team:
        team = Team(
            name=name,
            slug=slug,
            sport_id=sport_id,
            captain_id=captain_id,
            description=description,
            city=city,
            logo_url=logo_url,
            is_recruiting=is_recruiting,
        )
        self.session.add(team)
        await self.session.flush()

        # Add creator as captain in team_members table
        member = TeamMember(
            team_id=team.id,
            user_id=captain_id,
            role=TeamRole.CAPTAIN,
        )
        self.session.add(member)
        await self.session.flush()

        return await self.get_by_id(team.id)  # Reload with eager relationships

    async def update(self, team: Team, update_data: dict) -> Team:
        for field, value in update_data.items():
            if value is not None and hasattr(team, field):
                setattr(team, field, value)
        await self.session.flush()
        return await self.get_by_id(team.id)


class TeamMemberRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_member(self, team_id: uuid.UUID, user_id: uuid.UUID) -> Optional[TeamMember]:
        stmt = (
            select(TeamMember)
            .where(TeamMember.team_id == team_id, TeamMember.user_id == user_id)
            .options(selectinload(TeamMember.user))
        )
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def list_by_team(self, team_id: uuid.UUID) -> List[TeamMember]:
        stmt = (
            select(TeamMember)
            .where(TeamMember.team_id == team_id)
            .options(selectinload(TeamMember.user))
            .order_by(TeamMember.role)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def add_member(
        self,
        team_id: uuid.UUID,
        user_id: uuid.UUID,
        role: TeamRole = TeamRole.MEMBER,
    ) -> TeamMember:
        member = TeamMember(team_id=team_id, user_id=user_id, role=role)
        self.session.add(member)
        await self.session.flush()
        return await self.get_member(team_id, user_id)

    async def remove_member(self, member: TeamMember) -> None:
        await self.session.delete(member)
        await self.session.flush()

    async def update_role(self, member: TeamMember, new_role: TeamRole) -> TeamMember:
        member.role = new_role
        await self.session.flush()
        return member


class TeamInvitationRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_id(self, invitation_id: uuid.UUID) -> Optional[TeamInvitation]:
        stmt = (
            select(TeamInvitation)
            .where(TeamInvitation.id == invitation_id)
            .options(
                selectinload(TeamInvitation.team),
                selectinload(TeamInvitation.inviter),
                selectinload(TeamInvitation.invitee),
            )
        )
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def get_pending(self, team_id: uuid.UUID, invitee_id: uuid.UUID) -> Optional[TeamInvitation]:
        stmt = select(TeamInvitation).where(
            TeamInvitation.team_id == team_id,
            TeamInvitation.invitee_id == invitee_id,
            TeamInvitation.status == RequestStatus.PENDING,
        )
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def list_by_team(self, team_id: uuid.UUID, status: Optional[RequestStatus] = None) -> List[TeamInvitation]:
        stmt = (
            select(TeamInvitation)
            .where(TeamInvitation.team_id == team_id)
            .options(
                selectinload(TeamInvitation.team),
                selectinload(TeamInvitation.inviter),
                selectinload(TeamInvitation.invitee),
            )
            .order_by(TeamInvitation.created_at.desc())
        )
        if status:
            stmt = stmt.where(TeamInvitation.status == status)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_by_user(self, invitee_id: uuid.UUID, status: Optional[RequestStatus] = None) -> List[TeamInvitation]:
        stmt = (
            select(TeamInvitation)
            .where(TeamInvitation.invitee_id == invitee_id)
            .options(
                selectinload(TeamInvitation.team),
                selectinload(TeamInvitation.inviter),
            )
            .order_by(TeamInvitation.created_at.desc())
        )
        if status:
            stmt = stmt.where(TeamInvitation.status == status)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def create(
        self,
        team_id: uuid.UUID,
        inviter_id: uuid.UUID,
        invitee_id: uuid.UUID,
        message: Optional[str] = None,
    ) -> TeamInvitation:
        invitation = TeamInvitation(
            team_id=team_id,
            inviter_id=inviter_id,
            invitee_id=invitee_id,
            message=message,
            status=RequestStatus.PENDING,
        )
        self.session.add(invitation)
        await self.session.flush()
        return await self.get_by_id(invitation.id)

    async def update_status(self, invitation: TeamInvitation, status: RequestStatus) -> TeamInvitation:
        invitation.status = status
        invitation.responded_at = datetime.now(timezone.utc)
        await self.session.flush()
        return invitation


class TeamRequestRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_id(self, request_id: uuid.UUID) -> Optional[TeamMembershipRequest]:
        stmt = (
            select(TeamMembershipRequest)
            .where(TeamMembershipRequest.id == request_id)
            .options(
                selectinload(TeamMembershipRequest.team),
                selectinload(TeamMembershipRequest.user),
            )
        )
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def get_pending(self, team_id: uuid.UUID, user_id: uuid.UUID) -> Optional[TeamMembershipRequest]:
        stmt = select(TeamMembershipRequest).where(
            TeamMembershipRequest.team_id == team_id,
            TeamMembershipRequest.user_id == user_id,
            TeamMembershipRequest.status == RequestStatus.PENDING,
        )
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def list_by_team(self, team_id: uuid.UUID, status: Optional[RequestStatus] = None) -> List[TeamMembershipRequest]:
        stmt = (
            select(TeamMembershipRequest)
            .where(TeamMembershipRequest.team_id == team_id)
            .options(
                selectinload(TeamMembershipRequest.team),
                selectinload(TeamMembershipRequest.user),
            )
            .order_by(TeamMembershipRequest.created_at.desc())
        )
        if status:
            stmt = stmt.where(TeamMembershipRequest.status == status)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_by_user(self, user_id: uuid.UUID, status: Optional[RequestStatus] = None) -> List[TeamMembershipRequest]:
        stmt = (
            select(TeamMembershipRequest)
            .where(TeamMembershipRequest.user_id == user_id)
            .options(
                selectinload(TeamMembershipRequest.team),
                selectinload(TeamMembershipRequest.user),
            )
            .order_by(TeamMembershipRequest.created_at.desc())
        )
        if status:
            stmt = stmt.where(TeamMembershipRequest.status == status)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def create(
        self,
        team_id: uuid.UUID,
        user_id: uuid.UUID,
        message: Optional[str] = None,
    ) -> TeamMembershipRequest:
        req = TeamMembershipRequest(
            team_id=team_id,
            user_id=user_id,
            message=message,
            status=RequestStatus.PENDING,
        )
        self.session.add(req)
        await self.session.flush()
        return await self.get_by_id(req.id)

    async def update_status(self, request: TeamMembershipRequest, status: RequestStatus) -> TeamMembershipRequest:
        request.status = status
        request.responded_at = datetime.now(timezone.utc)
        await self.session.flush()
        return request
