import uuid
from datetime import datetime, timezone
from typing import List, Optional
from sqlalchemy import select, and_, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.football.models import (
    FootballMatchConfig,
    FootballMatchClock,
    FootballMatchEvent,
    MatchPeriod,
    ClockStatus,
    FootballEventType,
    TeamSide,
)


class FootballRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    # --- Match Config ---
    async def get_config(self, match_id: uuid.UUID) -> Optional[FootballMatchConfig]:
        stmt = select(FootballMatchConfig).where(FootballMatchConfig.match_id == match_id)
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def create_or_update_config(
        self,
        match_id: uuid.UUID,
        half_duration_minutes: int,
        halves_count: int,
        extra_time_enabled: bool,
        extra_time_half_minutes: int,
        penalty_shootout_enabled: bool,
        max_substitutions: Optional[int],
        team_a_name: str,
        team_b_name: str,
        allowed_scorekeeper_ids: Optional[List[str]] = None,
    ) -> FootballMatchConfig:
        config = await self.get_config(match_id)
        if not config:
            config = FootballMatchConfig(
                match_id=match_id,
                half_duration_minutes=half_duration_minutes,
                halves_count=halves_count,
                extra_time_enabled=extra_time_enabled,
                extra_time_half_minutes=extra_time_half_minutes,
                penalty_shootout_enabled=penalty_shootout_enabled,
                max_substitutions=max_substitutions,
                team_a_name=team_a_name,
                team_b_name=team_b_name,
                allowed_scorekeeper_ids=allowed_scorekeeper_ids or [],
            )
            self.session.add(config)
        else:
            config.half_duration_minutes = half_duration_minutes
            config.halves_count = halves_count
            config.extra_time_enabled = extra_time_enabled
            config.extra_time_half_minutes = extra_time_half_minutes
            config.penalty_shootout_enabled = penalty_shootout_enabled
            config.max_substitutions = max_substitutions
            config.team_a_name = team_a_name
            config.team_b_name = team_b_name
            if allowed_scorekeeper_ids is not None:
                config.allowed_scorekeeper_ids = allowed_scorekeeper_ids

        await self.session.flush()
        return config

    # --- Match Clock ---
    async def get_clock(self, match_id: uuid.UUID) -> Optional[FootballMatchClock]:
        stmt = select(FootballMatchClock).where(FootballMatchClock.match_id == match_id)
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def get_or_create_clock(self, match_id: uuid.UUID) -> FootballMatchClock:
        clock = await self.get_clock(match_id)
        if not clock:
            clock = FootballMatchClock(
                match_id=match_id,
                period=MatchPeriod.PRE_MATCH,
                status=ClockStatus.STOPPED,
                elapsed_seconds=0,
                stoppage_time_minutes=0,
            )
            self.session.add(clock)
            await self.session.flush()
        return clock

    # --- Match Events ---
    async def get_events(
        self, match_id: uuid.UUID, include_undone: bool = False
    ) -> List[FootballMatchEvent]:
        stmt = (
            select(FootballMatchEvent)
            .where(FootballMatchEvent.match_id == match_id)
            .options(
                selectinload(FootballMatchEvent.player),
                selectinload(FootballMatchEvent.secondary_player),
                selectinload(FootballMatchEvent.scorekeeper),
            )
            .order_by(FootballMatchEvent.sequence_number.asc())
        )
        if not include_undone:
            stmt = stmt.where(FootballMatchEvent.is_undone == False)  # noqa: E712

        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_last_active_event(self, match_id: uuid.UUID) -> Optional[FootballMatchEvent]:
        stmt = (
            select(FootballMatchEvent)
            .where(
                FootballMatchEvent.match_id == match_id,
                FootballMatchEvent.is_undone == False,  # noqa: E712
            )
            .order_by(FootballMatchEvent.sequence_number.desc())
        )
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def count_substitutions(self, match_id: uuid.UUID, team_side: TeamSide) -> int:
        stmt = select(func.count(FootballMatchEvent.id)).where(
            FootballMatchEvent.match_id == match_id,
            FootballMatchEvent.is_undone == False,  # noqa: E712
            FootballMatchEvent.event_type == FootballEventType.SUBSTITUTION,
            FootballMatchEvent.team_side == team_side,
        )
        result = await self.session.execute(stmt)
        return result.scalar() or 0

    async def count_player_yellow_cards(self, match_id: uuid.UUID, player_id: uuid.UUID) -> int:
        stmt = select(func.count(FootballMatchEvent.id)).where(
            FootballMatchEvent.match_id == match_id,
            FootballMatchEvent.is_undone == False,  # noqa: E712
            FootballMatchEvent.event_type == FootballEventType.YELLOW_CARD,
            FootballMatchEvent.player_id == player_id,
        )
        result = await self.session.execute(stmt)
        return result.scalar() or 0
