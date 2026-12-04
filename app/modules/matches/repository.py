import uuid
from datetime import datetime, timezone
from typing import List, Optional
from sqlalchemy import exists, select, or_, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.matches.models import (
    Match,
    MatchParticipant,
    MatchChallenge,
    MatchStatus,
    MatchType,
    ParticipantStatus,
    ChallengeStatus,
    RuleMode,
)


class MatchRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_id(self, match_id: uuid.UUID, for_update: bool = False) -> Optional[Match]:
        stmt = (
            select(Match)
            .where(Match.id == match_id)
            .options(
                selectinload(Match.sport),
                selectinload(Match.creator),
                selectinload(Match.venue),
                selectinload(Match.host_team),
                selectinload(Match.opposing_team),
                selectinload(Match.participants).selectinload(MatchParticipant.user),
                selectinload(Match.challenges),
            )
        )
        if for_update:
            # Check if dialect supports FOR UPDATE (PostgreSQL does, SQLite ignores or requires omission)
            dialect_name = self.session.bind.dialect.name if self.session.bind else ""
            if dialect_name != "sqlite":
                stmt = stmt.with_for_update()

        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def list_matches(
        self,
        sport_id: Optional[uuid.UUID] = None,
        city: Optional[str] = None,
        date_str: Optional[str] = None,
        available_slots_only: bool = False,
        match_type: Optional[MatchType] = None,
        skill_level: Optional[str] = None,
        rule_mode: Optional[RuleMode] = None,
        statuses: Optional[List[MatchStatus]] = None,
        search: Optional[str] = None,
        skip: int = 0,
        limit: int = 50,
    ) -> List[Match]:
        stmt = (
            select(Match)
            .options(
                selectinload(Match.sport),
                selectinload(Match.creator),
                selectinload(Match.venue),
                selectinload(Match.host_team),
                selectinload(Match.opposing_team),
                selectinload(Match.participants).selectinload(MatchParticipant.user),
            )
            .order_by(Match.scheduled_start_time.asc())
        )
        # Tournament games live on the tournament page, not in the pick-up match feed
        from app.modules.tournaments.models import TournamentFixture

        stmt = stmt.where(~exists().where(TournamentFixture.match_id == Match.id))

        if sport_id:
            stmt = stmt.where(Match.sport_id == sport_id)
        if city:
            stmt = stmt.where(func.lower(Match.city) == city.lower())
        if available_slots_only:
            stmt = stmt.where(Match.available_slots > 0, Match.status == MatchStatus.OPEN)
        if match_type:
            stmt = stmt.where(Match.match_type == match_type)
        if rule_mode:
            stmt = stmt.where(Match.rule_mode == rule_mode)
        if skill_level and skill_level != "ALL":
            stmt = stmt.where(Match.skill_level == skill_level)
        if statuses:
            stmt = stmt.where(Match.status.in_(statuses))
        else:
            # Exclude CANCELLED and COMPLETED by default if not specified
            stmt = stmt.where(Match.status.in_([MatchStatus.OPEN, MatchStatus.FULL, MatchStatus.LIVE]))
        if search:
            s_filter = f"%{search.lower()}%"
            stmt = stmt.where(
                or_(
                    func.lower(Match.title).like(s_filter),
                    func.lower(Match.venue_name).like(s_filter),
                    func.lower(Match.city).like(s_filter),
                )
            )

        stmt = stmt.offset(skip).limit(limit)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def create(self, match_data: dict) -> Match:
        match = Match(**match_data)
        self.session.add(match)
        await self.session.flush()
        return await self.get_by_id(match.id)

    async def update(self, match: Match, update_data: dict) -> Match:
        for field, value in update_data.items():
            if value is not None and hasattr(match, field):
                setattr(match, field, value)
        await self.session.flush()
        return await self.get_by_id(match.id)


class MatchParticipantRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_participant(self, match_id: uuid.UUID, user_id: uuid.UUID) -> Optional[MatchParticipant]:
        stmt = (
            select(MatchParticipant)
            .where(MatchParticipant.match_id == match_id, MatchParticipant.user_id == user_id)
            .options(selectinload(MatchParticipant.user))
        )
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def count_confirmed(self, match_id: uuid.UUID) -> int:
        stmt = select(func.count(MatchParticipant.id)).where(
            MatchParticipant.match_id == match_id,
            MatchParticipant.status == ParticipantStatus.CONFIRMED,
        )
        result = await self.session.execute(stmt)
        return result.scalar_one()

    async def get_first_waitlisted(self, match_id: uuid.UUID) -> Optional[MatchParticipant]:
        stmt = (
            select(MatchParticipant)
            .where(
                MatchParticipant.match_id == match_id,
                MatchParticipant.status == ParticipantStatus.WAITLIST,
            )
            .order_by(MatchParticipant.joined_at.asc())
            .options(selectinload(MatchParticipant.user))
        )
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def add_participant(
        self,
        match_id: uuid.UUID,
        user_id: uuid.UUID,
        team_side: str = "UNASSIGNED",
        status: ParticipantStatus = ParticipantStatus.CONFIRMED,
    ) -> MatchParticipant:
        participant = MatchParticipant(
            match_id=match_id,
            user_id=user_id,
            team_side=team_side,
            status=status,
        )
        self.session.add(participant)
        await self.session.flush()
        return await self.get_participant(match_id, user_id)

    async def remove(self, participant: MatchParticipant) -> None:
        await self.session.delete(participant)
        await self.session.flush()


class MatchChallengeRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_id(self, challenge_id: uuid.UUID) -> Optional[MatchChallenge]:
        stmt = (
            select(MatchChallenge)
            .where(MatchChallenge.id == challenge_id)
            .options(
                selectinload(MatchChallenge.match),
                selectinload(MatchChallenge.challenger_team),
                selectinload(MatchChallenge.challenged_team),
            )
        )
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def get_pending(self, match_id: uuid.UUID, challenged_team_id: uuid.UUID) -> Optional[MatchChallenge]:
        stmt = select(MatchChallenge).where(
            MatchChallenge.match_id == match_id,
            MatchChallenge.challenged_team_id == challenged_team_id,
            MatchChallenge.status == ChallengeStatus.SENT,
        )
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def create(
        self,
        match_id: uuid.UUID,
        challenger_team_id: uuid.UUID,
        challenged_team_id: uuid.UUID,
        message: Optional[str] = None,
    ) -> MatchChallenge:
        challenge = MatchChallenge(
            match_id=match_id,
            challenger_team_id=challenger_team_id,
            challenged_team_id=challenged_team_id,
            message=message,
            status=ChallengeStatus.SENT,
        )
        self.session.add(challenge)
        await self.session.flush()
        return await self.get_by_id(challenge.id)

    async def update_status(self, challenge: MatchChallenge, status: ChallengeStatus) -> MatchChallenge:
        challenge.status = status
        challenge.responded_at = datetime.now(timezone.utc)
        await self.session.flush()
        return challenge
