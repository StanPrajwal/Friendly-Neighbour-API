import uuid
from collections import defaultdict
from typing import Dict

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.cricket.models import CricketBallEvent, DismissalType, ExtrasType
from app.modules.football.models import FootballEventType, FootballMatchEvent
from app.modules.matches.models import Match, MatchParticipant, MatchStatus, ParticipantStatus
from app.modules.stats.models import PlayerMatchStats
from app.modules.stats.rating import rate_match
from app.modules.users.models import Sport

# Dismissals credited to the bowler (run-outs and retirements are not)
BOWLER_WICKETS = {
    DismissalType.BOWLED,
    DismissalType.CAUGHT,
    DismissalType.LBW,
    DismissalType.STUMPED,
    DismissalType.HIT_WICKET,
}
BALLS_PER_OVER = 6


def overs_from_balls(balls: int) -> float:
    """Cricket notation: 75 balls is 12.3 overs (12 overs and 3 balls), not 12.5."""
    return balls // BALLS_PER_OVER + (balls % BALLS_PER_OVER) / 10


async def sync_match_stats(session: AsyncSession, match: Match) -> None:
    """
    Rebuild the per-player stat rows for a match from its scoring log.

    Rows exist only while the match is COMPLETED, so call this after any change that can
    complete or reopen a match (last ball, full time, undo, manual status change, cancel).
    It runs inside the caller's transaction and does not commit.
    """
    await session.flush()
    await session.execute(delete(PlayerMatchStats).where(PlayerMatchStats.match_id == match.id))
    if match.status != MatchStatus.COMPLETED:
        return

    sport = await session.get(Sport, match.sport_id)
    sport_slug = sport.slug if sport else "unknown"
    rows: Dict[uuid.UUID, PlayerMatchStats] = {}

    def row(user_id: uuid.UUID) -> PlayerMatchStats:
        if user_id not in rows:
            rows[user_id] = PlayerMatchStats(
                match_id=match.id,
                user_id=user_id,
                sport_slug=sport_slug,
                match_format=match.match_format,
                match_date=match.scheduled_start_time,
                **{c: 0 for c in _COUNTERS},
                **{c: False for c in _FLAGS},
            )
        return rows[user_id]

    # Everyone who played gets a row (so it counts as a match played) even if the
    # scorer never recorded anything for them
    confirmed = await session.execute(
        select(MatchParticipant.user_id).where(
            MatchParticipant.match_id == match.id,
            MatchParticipant.status == ParticipantStatus.CONFIRMED,
        )
    )
    for (user_id,) in confirmed:
        row(user_id)

    if sport_slug == "cricket":
        await _add_cricket(session, match.id, row)
    elif sport_slug == "football":
        await _add_football(session, match.id, row)

    rate_match(sport_slug, list(rows.values()))
    session.add_all(rows.values())
    await session.flush()


_COUNTERS = [
    "runs", "balls_faced", "fours", "sixes", "dots_faced",
    "balls_bowled", "runs_conceded", "wickets", "maidens", "dots_bowled", "wides", "no_balls",
    "catches", "run_outs", "stumpings",
    "goals", "penalty_goals", "own_goals", "assists", "yellow_cards", "red_cards",
]
_FLAGS = ["batted", "is_out", "subbed_on", "subbed_off"]


async def _add_cricket(session: AsyncSession, match_id: uuid.UUID, row) -> None:
    balls = (
        await session.execute(
            select(CricketBallEvent)
            .where(CricketBallEvent.match_id == match_id, CricketBallEvent.is_undone.is_(False))
            .order_by(CricketBallEvent.sequence_number)
        )
    ).scalars().all()

    # (innings, over) -> who bowled it and what it cost, for maidens
    overs = defaultdict(lambda: {"bowlers": set(), "legal": 0, "runs": 0})

    for b in balls:
        striker = row(b.striker_id)
        striker.batted = True
        row(b.non_striker_id).batted = True

        # A wide is not a ball faced; a no-ball is
        if b.extras_type != ExtrasType.WIDE:
            striker.balls_faced += 1
            if b.runs_off_bat == 0:
                striker.dots_faced += 1
        striker.runs += b.runs_off_bat
        if b.runs_off_bat == 4:
            striker.fours += 1
        elif b.runs_off_bat == 6:
            striker.sixes += 1

        # Byes and leg-byes are not the bowler's fault; wides and no-balls are
        bowler = row(b.bowler_id)
        charged = b.runs_off_bat + (
            b.extras_runs if b.extras_type in (ExtrasType.WIDE, ExtrasType.NO_BALL) else 0
        )
        bowler.runs_conceded += charged
        if b.is_legal_delivery:
            bowler.balls_bowled += 1
            if charged == 0:
                bowler.dots_bowled += 1
        if b.extras_type == ExtrasType.WIDE:
            bowler.wides += 1
        elif b.extras_type == ExtrasType.NO_BALL:
            bowler.no_balls += 1

        over = overs[(b.innings_id, b.over_number)]
        over["bowlers"].add(b.bowler_id)
        over["legal"] += 1 if b.is_legal_delivery else 0
        over["runs"] += charged

        if b.is_wicket and b.dismissed_player_id:
            out = row(b.dismissed_player_id)
            out.batted = True
            if b.dismissal_type != DismissalType.RETIRED_HURT:
                out.is_out = True
                out.dismissal_type = b.dismissal_type.value if b.dismissal_type else None
            if b.dismissal_type in BOWLER_WICKETS:
                bowler.wickets += 1
            if b.fielder_id:
                fielder = row(b.fielder_id)
                if b.dismissal_type == DismissalType.CAUGHT:
                    fielder.catches += 1
                elif b.dismissal_type == DismissalType.RUN_OUT:
                    fielder.run_outs += 1
                elif b.dismissal_type == DismissalType.STUMPED:
                    fielder.stumpings += 1

    for over in overs.values():
        if len(over["bowlers"]) == 1 and over["legal"] >= BALLS_PER_OVER and over["runs"] == 0:
            row(next(iter(over["bowlers"]))).maidens += 1


async def _add_football(session: AsyncSession, match_id: uuid.UUID, row) -> None:
    events = (
        await session.execute(
            select(FootballMatchEvent).where(
                FootballMatchEvent.match_id == match_id,
                FootballMatchEvent.is_undone.is_(False),
                FootballMatchEvent.is_shootout.is_(False),
            )
        )
    ).scalars().all()

    for e in events:
        if e.event_type in (FootballEventType.GOAL, FootballEventType.PENALTY_GOAL):
            if e.player_id:
                scorer = row(e.player_id)
                scorer.goals += 1
                if e.event_type == FootballEventType.PENALTY_GOAL:
                    scorer.penalty_goals += 1
            if e.secondary_player_id and e.secondary_player_id != e.player_id:
                row(e.secondary_player_id).assists += 1
        elif e.event_type == FootballEventType.OWN_GOAL and e.player_id:
            row(e.player_id).own_goals += 1
        elif e.event_type == FootballEventType.YELLOW_CARD and e.player_id:
            row(e.player_id).yellow_cards += 1
        elif e.event_type == FootballEventType.RED_CARD and e.player_id:
            row(e.player_id).red_cards += 1
        elif e.event_type == FootballEventType.SUBSTITUTION:
            # player_id leaves the pitch, secondary_player_id comes on
            if e.player_id:
                row(e.player_id).subbed_off = True
            if e.secondary_player_id:
                row(e.secondary_player_id).subbed_on = True
