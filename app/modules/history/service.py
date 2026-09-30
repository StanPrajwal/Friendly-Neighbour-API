import uuid
from typing import List, Optional
from sqlalchemy import select, and_, or_, func, case
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import EntityNotFoundException
from app.modules.cricket.models import (
    CricketBallEvent,
    CricketInnings,
    CricketMatchConfig,
    DismissalType,
    ExtrasType,
)
from app.modules.football.models import (
    FootballEventType,
    FootballMatchConfig,
    FootballMatchEvent,
    TeamSide,
)
from app.modules.history.schemas import (
    CricketPlayerStats,
    FootballPlayerStats,
    PlayerCareerStatsRead,
    PlayerMatchHistoryItem,
    TeamMatchHistoryItem,
    TeamPerformanceStatsRead,
)
from app.modules.matches.models import Match, MatchParticipant, MatchStatus, ParticipantStatus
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
                )
            )

        return results

    async def get_player_career_stats(self, user_id: uuid.UUID) -> PlayerCareerStatsRead:
        user = await self.session.get(User, user_id)
        if not user:
            raise EntityNotFoundException("User", user_id)

        # 1. Cricket Stats (ONLY from COMPLETED matches)
        cricket_matches_stmt = (
            select(func.count(Match.id.distinct()))
            .join(MatchParticipant, Match.id == MatchParticipant.match_id)
            .join(Match.sport)
            .where(
                MatchParticipant.user_id == user_id,
                MatchParticipant.status == ParticipantStatus.CONFIRMED,
                Match.status == MatchStatus.COMPLETED,
                Match.sport.has(slug="cricket"),
            )
        )
        cricket_matches_played = (await self.session.execute(cricket_matches_stmt)).scalar() or 0

        # Cricket batting stats
        batting_stmt = (
            select(
                func.count(CricketBallEvent.id.distinct()),
                func.sum(CricketBallEvent.runs_off_bat),
                func.sum(case((CricketBallEvent.runs_off_bat == 4, 1), else_=0)),
                func.sum(case((CricketBallEvent.runs_off_bat == 6, 1), else_=0)),
            )
            .join(Match, CricketBallEvent.match_id == Match.id)
            .where(
                CricketBallEvent.striker_id == user_id,
                CricketBallEvent.is_undone.is_(False),
                Match.status == MatchStatus.COMPLETED,
            )
        )
        balls_faced, total_runs, fours, sixes = (await self.session.execute(batting_stmt)).one()
        balls_faced = balls_faced or 0
        total_runs = total_runs or 0
        fours = fours or 0
        sixes = sixes or 0
        strike_rate = round((total_runs / balls_faced * 100), 2) if balls_faced > 0 else 0.0

        # Innings batted
        innings_batted_stmt = (
            select(func.count(CricketBallEvent.innings_id.distinct()))
            .join(Match, CricketBallEvent.match_id == Match.id)
            .where(
                CricketBallEvent.striker_id == user_id,
                CricketBallEvent.is_undone.is_(False),
                Match.status == MatchStatus.COMPLETED,
            )
        )
        innings_batted = (await self.session.execute(innings_batted_stmt)).scalar() or 0

        # Bowling stats
        bowling_stmt = (
            select(
                func.count(case((CricketBallEvent.is_legal_delivery.is_(True), 1), else_=None)),
                func.sum(
                    case(
                        (
                            and_(
                                CricketBallEvent.is_wicket.is_(True),
                                CricketBallEvent.dismissal_type.not_in([DismissalType.RUN_OUT, DismissalType.RETIRED_HURT]),
                            ),
                            1,
                        ),
                        else_=0,
                    )
                ),
                func.sum(CricketBallEvent.runs_off_bat + CricketBallEvent.extras_runs),
            )
            .join(Match, CricketBallEvent.match_id == Match.id)
            .where(
                CricketBallEvent.bowler_id == user_id,
                CricketBallEvent.is_undone.is_(False),
                Match.status == MatchStatus.COMPLETED,
            )
        )
        legal_balls, wickets, runs_conceded = (await self.session.execute(bowling_stmt)).one()
        legal_balls = legal_balls or 0
        wickets = wickets or 0
        runs_conceded = runs_conceded or 0
        overs_bowled = round(legal_balls / 6, 1)
        economy = round((runs_conceded / (legal_balls / 6)), 2) if legal_balls > 0 else 0.0

        cricket_stats = CricketPlayerStats(
            matches_played=cricket_matches_played,
            innings_batted=innings_batted,
            total_runs=total_runs,
            balls_faced=balls_faced,
            strike_rate=strike_rate,
            fours=fours,
            sixes=sixes,
            highest_score=total_runs,  # career runs
            overs_bowled=overs_bowled,
            wickets_taken=wickets,
            runs_conceded=runs_conceded,
            bowling_economy=economy,
        )

        # 2. Football Stats (ONLY from COMPLETED matches)
        fb_matches_stmt = (
            select(func.count(Match.id.distinct()))
            .join(MatchParticipant, Match.id == MatchParticipant.match_id)
            .join(Match.sport)
            .where(
                MatchParticipant.user_id == user_id,
                MatchParticipant.status == ParticipantStatus.CONFIRMED,
                Match.status == MatchStatus.COMPLETED,
                Match.sport.has(slug="football"),
            )
        )
        fb_matches_played = (await self.session.execute(fb_matches_stmt)).scalar() or 0

        # Football events
        fb_events_stmt = (
            select(
                func.sum(case((FootballMatchEvent.event_type == FootballEventType.GOAL, 1), else_=0)),
                func.sum(case((FootballMatchEvent.event_type == FootballEventType.OWN_GOAL, 1), else_=0)),
                func.sum(case((FootballMatchEvent.event_type == FootballEventType.YELLOW_CARD, 1), else_=0)),
                func.sum(case((FootballMatchEvent.event_type == FootballEventType.RED_CARD, 1), else_=0)),
            )
            .join(Match, FootballMatchEvent.match_id == Match.id)
            .where(
                FootballMatchEvent.player_id == user_id,
                FootballMatchEvent.is_undone.is_(False),
                Match.status == MatchStatus.COMPLETED,
            )
        )
        goals, own_goals, yellow_cards, red_cards = (await self.session.execute(fb_events_stmt)).one()

        # Substitutions in
        sub_in_stmt = (
            select(func.count(FootballMatchEvent.id))
            .join(Match, FootballMatchEvent.match_id == Match.id)
            .where(
                FootballMatchEvent.secondary_player_id == user_id,
                FootballMatchEvent.event_type == FootballEventType.SUBSTITUTION,
                FootballMatchEvent.is_undone.is_(False),
                Match.status == MatchStatus.COMPLETED,
            )
        )
        subs_in = (await self.session.execute(sub_in_stmt)).scalar() or 0

        football_stats = FootballPlayerStats(
            matches_played=fb_matches_played,
            goals=goals or 0,
            own_goals=own_goals or 0,
            yellow_cards=yellow_cards or 0,
            red_cards=red_cards or 0,
            substitutions_in=subs_in,
        )

        return PlayerCareerStatsRead(
            user_id=user.id,
            user_name=user.full_name,
            cricket=cricket_stats,
            football=football_stats,
        )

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
                result_label = m.result_summary or "COMPLETED"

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
