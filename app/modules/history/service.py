import uuid
from typing import List, Optional
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import EntityNotFoundException
from app.modules.cricket.models import CricketInnings
from app.modules.football.models import (
    FootballEventType,
    FootballMatchConfig,
    FootballMatchEvent,
    TeamSide,
)
from app.modules.history.schemas import (
    MatchPlayerStatLine,
    MatchPlayerStatsRead,
    PlayerCareerStatsRead,
    PlayerMatchHistoryItem,
    TeamMatchHistoryItem,
    TeamPerformanceStatsRead,
)
from app.modules.matches.models import Match, MatchParticipant, MatchStatus, ParticipantStatus
from app.modules.stats.aggregate import (
    distinct_formats,
    filter_rows,
    match_line,
    summarize_cricket,
    summarize_football,
)
from app.modules.stats.models import PlayerMatchStats
from app.modules.teams.models import Team
from app.modules.users.models import User


class HistoryService:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_player_match_history(
        self, user_id: uuid.UUID
    ) -> List[PlayerMatchHistoryItem]:
        user = await self.session.get(User, user_id)
        if not user:
            raise EntityNotFoundException("User", user_id)

        # Get matches where user had CONFIRMED status
        stmt = (
            select(Match, MatchParticipant)
            .join(MatchParticipant, Match.id == MatchParticipant.match_id)
            .options(
                selectinload(Match.sport),
                selectinload(Match.venue),
            )
            .where(
                MatchParticipant.user_id == user_id,
                MatchParticipant.status == ParticipantStatus.CONFIRMED,
            )
            .order_by(Match.scheduled_start_time.desc())
        )
        rows = (await self.session.execute(stmt)).all()

        stat_rows = {
            r.match_id: r
            for r in (
                await self.session.execute(select(PlayerMatchStats).where(PlayerMatchStats.user_id == user_id))
            ).scalars()
        }

        results: List[PlayerMatchHistoryItem] = []
        for match, participant in rows:
            sport_slug = match.sport.slug if match.sport else "unknown"
            sport_name = match.sport.name if match.sport else "Unknown Sport"
            score_summary = None
            final_result = None
            has_scorecard = False

            # Summaries for completed / live matches
            if match.status == MatchStatus.CANCELLED:
                final_result = "Match Cancelled"
            elif sport_slug == "cricket":
                # Check for cricket innings
                innings_stmt = (
                    select(CricketInnings)
                    .where(CricketInnings.match_id == match.id)
                    .order_by(CricketInnings.innings_number.asc())
                )
                innings_list = (await self.session.execute(innings_stmt)).scalars().all()
                if innings_list:
                    has_scorecard = True
                    summaries = [f"Inn {i.innings_number}: {i.total_runs}/{i.total_wickets}" for i in innings_list]
                    score_summary = " • ".join(summaries)
                    if match.status == MatchStatus.COMPLETED:
                        if len(innings_list) >= 2:
                            inn1, inn2 = innings_list[0], innings_list[1]
                            if inn2.total_runs > inn1.total_runs:
                                final_result = "Target Chased Successfully"
                            elif inn1.total_runs > inn2.total_runs:
                                diff = inn1.total_runs - inn2.total_runs
                                final_result = f"Defending Team Won by {diff} runs"
                            else:
                                final_result = "Match Tied"
                        else:
                            final_result = "Completed"

            elif sport_slug == "football":
                # Check football config / events
                fb_cfg_stmt = select(FootballMatchConfig).where(FootballMatchConfig.match_id == match.id)
                fb_cfg = (await self.session.execute(fb_cfg_stmt)).scalar_one_or_none()
                if fb_cfg:
                    has_scorecard = True
                    # Calculate goals
                    events_stmt = select(FootballMatchEvent).where(
                        FootballMatchEvent.match_id == match.id,
                        FootballMatchEvent.is_undone.is_(False),
                    )
                    events = (await self.session.execute(events_stmt)).scalars().all()
                    a_goals = sum(1 for e in events if (e.event_type == FootballEventType.GOAL and e.team_side == TeamSide.TEAM_A) or (e.event_type == FootballEventType.OWN_GOAL and e.team_side == TeamSide.TEAM_B))
                    b_goals = sum(1 for e in events if (e.event_type == FootballEventType.GOAL and e.team_side == TeamSide.TEAM_B) or (e.event_type == FootballEventType.OWN_GOAL and e.team_side == TeamSide.TEAM_A))
                    score_summary = f"{fb_cfg.team_a_name} {a_goals} - {b_goals} {fb_cfg.team_b_name}"
                    if match.status == MatchStatus.COMPLETED:
                        if a_goals > b_goals:
                            final_result = f"{fb_cfg.team_a_name} Won"
                        elif b_goals > a_goals:
                            final_result = f"{fb_cfg.team_b_name} Won"
                        else:
                            final_result = "Draw"

            results.append(
                PlayerMatchHistoryItem(
                    match_id=match.id,
                    title=match.title,
                    sport_name=sport_name,
                    sport_slug=sport_slug,
                    match_type=match.match_type.value if hasattr(match.match_type, "value") else str(match.match_type),
                    match_format=match.match_format,
                    venue_name=match.venue_name,
                    city=match.city,
                    scheduled_start_time=match.scheduled_start_time,
                    status=match.status.value if hasattr(match.status, "value") else str(match.status),
                    team_side=participant.team_side,
                    score_summary=score_summary,
                    final_result=final_result,
                    has_scorecard=has_scorecard,
                    player_line=match_line(stat_rows[match.id]) if match.id in stat_rows else None,
                    performance_rating=stat_rows[match.id].performance_rating if match.id in stat_rows else None,
                )
            )

        return results

    async def get_player_career_stats(
        self,
        user_id: uuid.UUID,
        match_format: Optional[str] = None,
        period: str = "all",
    ) -> PlayerCareerStatsRead:
        """Career numbers summed from per-match stat rows (completed matches only)."""
        user = await self.session.get(User, user_id)
        if not user:
            raise EntityNotFoundException("User", user_id)

        rows = (
            await self.session.execute(select(PlayerMatchStats).where(PlayerMatchStats.user_id == user_id))
        ).scalars().all()
        by_sport = {
            sport: [r for r in rows if r.sport_slug == sport] for sport in ("cricket", "football")
        }

        return PlayerCareerStatsRead(
            user_id=user.id,
            user_name=user.full_name,
            match_format=match_format,
            period=period,
            formats={sport: distinct_formats(sport_rows) for sport, sport_rows in by_sport.items()},
            cricket=summarize_cricket(filter_rows(by_sport["cricket"], match_format, period)),
            football=summarize_football(filter_rows(by_sport["football"], match_format, period)),
        )

    async def get_match_player_stats(self, match_id: uuid.UUID) -> MatchPlayerStatsRead:
        if not await self.session.get(Match, match_id):
            raise EntityNotFoundException("Match", match_id)
        rows = (
            await self.session.execute(
                select(PlayerMatchStats, User.full_name)
                .join(User, User.id == PlayerMatchStats.user_id)
                .where(PlayerMatchStats.match_id == match_id)
            )
        ).all()
        players = [
            MatchPlayerStatLine(
                user_id=row.user_id,
                full_name=name,
                line=match_line(row),
                performance_rating=row.performance_rating,
            )
            for row, name in rows
        ]
        # Best rated first; unrated players (nothing recorded) go last, by name
        players.sort(key=lambda p: (p.performance_rating is None, -(p.performance_rating or 0), p.full_name))
        top = players[0] if players and players[0].performance_rating is not None else None
        return MatchPlayerStatsRead(match_id=match_id, player_of_the_match=top, players=players)

    async def get_team_match_history(self, team_id: uuid.UUID) -> List[TeamMatchHistoryItem]:
        team = await self.session.get(Team, team_id)
        if not team:
            raise EntityNotFoundException("Team", team_id)

        # Query matches where team was host_team_id
        stmt = (
            select(Match)
            .options(
                selectinload(Match.sport),
                selectinload(Match.venue),
            )
            .where(Match.host_team_id == team_id)
            .order_by(Match.scheduled_start_time.desc())
        )
        matches = (await self.session.execute(stmt)).scalars().all()

        items: List[TeamMatchHistoryItem] = []
        for m in matches:
            sport_slug = m.sport.slug if m.sport else "unknown"
            sport_name = m.sport.name if m.sport else "Unknown"
            score_summary = None
            result_label = None

            if m.status == MatchStatus.CANCELLED:
                result_label = "CANCELLED"
            elif m.status == MatchStatus.COMPLETED:
                result_label = "COMPLETED"

            items.append(
                TeamMatchHistoryItem(
                    match_id=m.id,
                    title=m.title,
                    sport_name=sport_name,
                    sport_slug=sport_slug,
                    venue_name=m.venue_name,
                    city=m.city,
                    scheduled_start_time=m.scheduled_start_time,
                    status=m.status.value if hasattr(m.status, "value") else str(m.status),
                    score_summary=score_summary,
                    result=result_label,
                )
            )

        return items

    async def get_team_performance_stats(self, team_id: uuid.UUID) -> TeamPerformanceStatsRead:
        team = await self.session.get(Team, team_id)
        if not team:
            raise EntityNotFoundException("Team", team_id)

        # Completed matches count (excluding cancelled)
        stmt = select(func.count(Match.id)).where(
            Match.host_team_id == team_id,
            Match.status == MatchStatus.COMPLETED,
        )
        completed_count = (await self.session.execute(stmt)).scalar() or 0

        return TeamPerformanceStatsRead(
            team_id=team.id,
            team_name=team.name,
            matches_played=completed_count,
            wins=0,  # can be updated when teams challenge workflow records specific winner
            losses=0,
            draws=0,
        )
