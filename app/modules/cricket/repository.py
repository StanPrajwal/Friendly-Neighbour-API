import uuid
from typing import List, Optional
from sqlalchemy import select, and_, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.cricket.models import (
    CricketMatchConfig,
    CricketInnings,
    CricketBallEvent,
    TossDecision,
    ExtrasType,
    DismissalType,
)


class CricketRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_config(self, match_id: uuid.UUID) -> Optional[CricketMatchConfig]:
        stmt = select(CricketMatchConfig).where(CricketMatchConfig.match_id == match_id)
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def create_or_update_config(
        self,
        match_id: uuid.UUID,
        overs_per_innings: int,
        wickets_per_innings: int,
        total_innings: int,
        toss_winner_team_id: Optional[uuid.UUID] = None,
        toss_decision: Optional[TossDecision] = None,
        allowed_scorekeeper_ids: Optional[List[str]] = None,
        wide_penalty_runs: int = 1,
        no_ball_penalty_runs: int = 1,
        reball_on_wide: bool = True,
        reball_on_no_ball: bool = True,
    ) -> CricketMatchConfig:
        config = await self.get_config(match_id)
        if not config:
            config = CricketMatchConfig(
                match_id=match_id,
                overs_per_innings=overs_per_innings,
                wickets_per_innings=wickets_per_innings,
                total_innings=total_innings,
                toss_winner_team_id=toss_winner_team_id,
                toss_decision=toss_decision,
                allowed_scorekeeper_ids=allowed_scorekeeper_ids or [],
                wide_penalty_runs=wide_penalty_runs,
                no_ball_penalty_runs=no_ball_penalty_runs,
                reball_on_wide=reball_on_wide,
                reball_on_no_ball=reball_on_no_ball,
            )
            self.session.add(config)
        else:
            config.overs_per_innings = overs_per_innings
            config.wickets_per_innings = wickets_per_innings
            config.total_innings = total_innings
            config.toss_winner_team_id = toss_winner_team_id
            config.toss_decision = toss_decision
            config.wide_penalty_runs = wide_penalty_runs
            config.no_ball_penalty_runs = no_ball_penalty_runs
            config.reball_on_wide = reball_on_wide
            config.reball_on_no_ball = reball_on_no_ball
            if allowed_scorekeeper_ids is not None:
                config.allowed_scorekeeper_ids = allowed_scorekeeper_ids

        await self.session.flush()
        return config

    async def get_current_innings(self, match_id: uuid.UUID) -> Optional[CricketInnings]:
        stmt = (
            select(CricketInnings)
            .where(CricketInnings.match_id == match_id, CricketInnings.is_completed == False)
            .order_by(CricketInnings.innings_number.asc())
            .options(
                selectinload(CricketInnings.striker),
                selectinload(CricketInnings.non_striker),
                selectinload(CricketInnings.bowler),
                selectinload(CricketInnings.ball_events),
            )
        )
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def get_all_innings(self, match_id: uuid.UUID) -> List[CricketInnings]:
        stmt = (
            select(CricketInnings)
            .where(CricketInnings.match_id == match_id)
            .order_by(CricketInnings.innings_number.asc())
            .options(
                selectinload(CricketInnings.striker),
                selectinload(CricketInnings.non_striker),
                selectinload(CricketInnings.bowler),
                selectinload(CricketInnings.ball_events).selectinload(CricketBallEvent.striker),
                selectinload(CricketInnings.ball_events).selectinload(CricketBallEvent.bowler),
            )
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def create_innings(
        self,
        match_id: uuid.UUID,
        innings_number: int,
        batting_team_id: Optional[uuid.UUID],
        bowling_team_id: Optional[uuid.UUID],
        striker_id: uuid.UUID,
        non_striker_id: uuid.UUID,
        bowler_id: uuid.UUID,
        target_runs: Optional[int] = None,
    ) -> CricketInnings:
        innings = CricketInnings(
            match_id=match_id,
            innings_number=innings_number,
            batting_team_id=batting_team_id,
            bowling_team_id=bowling_team_id,
            current_striker_id=striker_id,
            current_non_striker_id=non_striker_id,
            current_bowler_id=bowler_id,
            target_runs=target_runs,
        )
        self.session.add(innings)
        await self.session.flush()
        return innings

    async def get_last_active_ball(self, innings_id: uuid.UUID) -> Optional[CricketBallEvent]:
        stmt = (
            select(CricketBallEvent)
            .where(CricketBallEvent.innings_id == innings_id, CricketBallEvent.is_undone == False)
            .order_by(CricketBallEvent.sequence_number.desc())
        )
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def get_active_ball_events(self, innings_id: uuid.UUID) -> List[CricketBallEvent]:
        stmt = (
            select(CricketBallEvent)
            .where(CricketBallEvent.innings_id == innings_id, CricketBallEvent.is_undone == False)
            .order_by(CricketBallEvent.sequence_number.asc())
            .options(
                selectinload(CricketBallEvent.striker),
                selectinload(CricketBallEvent.non_striker),
                selectinload(CricketBallEvent.bowler),
            )
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
