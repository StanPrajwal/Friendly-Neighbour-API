"""Turn per-match stat rows into career numbers. Pure functions, no database."""
from datetime import datetime, timezone
from typing import Iterable, List, Optional, Sequence

from app.modules.history.schemas import (
    CricketFormItem,
    CricketPlayerStats,
    FootballFormItem,
    FootballPlayerStats,
)
from app.modules.stats.models import PlayerMatchStats
from app.modules.stats.rating import career_rating
from app.modules.stats.service import overs_from_balls

RECENT_FORM_SIZE = 5
LAST_N_MATCHES = 10
PERIODS = ("all", "year", "last10")


def _pct(part: float, whole: float) -> float:
    return round(part / whole * 100, 1) if whole else 0.0


def _ratio(a: float, b: float, digits: int = 2) -> Optional[float]:
    return round(a / b, digits) if b else None


def _same_format(a: str, b: str) -> bool:
    return a.strip().lower() == b.strip().lower()


def distinct_formats(rows: Iterable[PlayerMatchStats]) -> List[str]:
    """Formats the player has played, deduplicated ignoring case, in first-seen order."""
    seen: dict[str, str] = {}
    for r in rows:
        seen.setdefault(r.match_format.strip().lower(), r.match_format.strip())
    return list(seen.values())


def filter_rows(
    rows: Sequence[PlayerMatchStats],
    match_format: Optional[str] = None,
    period: str = "all",
    now: Optional[datetime] = None,
) -> List[PlayerMatchStats]:
    """Newest first. `period` is "all", "year" (this calendar year) or "last10" (last 10 matches)."""
    selected = [r for r in rows if not match_format or _same_format(r.match_format, match_format)]
    selected.sort(key=lambda r: _as_utc(r.match_date), reverse=True)
    if period == "year":
        year = (now or datetime.now(timezone.utc)).year
        selected = [r for r in selected if _as_utc(r.match_date).year == year]
    elif period == "last10":
        selected = selected[:LAST_N_MATCHES]
    return selected


def _as_utc(d: datetime) -> datetime:
    # SQLite hands back naive datetimes; treat them as UTC so sorting never mixes kinds
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def summarize_cricket(rows: Sequence[PlayerMatchStats]) -> CricketPlayerStats:
    """`rows` must be newest first (as returned by filter_rows)."""
    innings = [r for r in rows if r.batted]
    outs = sum(1 for r in innings if r.is_out)
    runs = sum(r.runs for r in innings)
    balls_faced = sum(r.balls_faced for r in innings)
    fours = sum(r.fours for r in innings)
    sixes = sum(r.sixes for r in innings)

    best_innings = max(innings, key=lambda r: (r.runs, not r.is_out), default=None)

    spells = [r for r in rows if r.balls_bowled or r.wides or r.no_balls]
    balls_bowled = sum(r.balls_bowled for r in spells)
    runs_conceded = sum(r.runs_conceded for r in spells)
    wickets = sum(r.wickets for r in spells)
    best_spell = max(spells, key=lambda r: (r.wickets, -r.runs_conceded), default=None)

    rating, rated_matches = career_rating(rows)
    return CricketPlayerStats(
        matches_played=len(rows),
        rating=rating,
        rated_matches=rated_matches,
        # Batting
        innings_batted=len(innings),
        not_outs=len(innings) - outs,
        total_runs=runs,
        balls_faced=balls_faced,
        strike_rate=round(runs / balls_faced * 100, 2) if balls_faced else 0.0,
        batting_average=_ratio(runs, outs),
        highest_score=best_innings.runs if best_innings else 0,
        highest_score_not_out=bool(best_innings and not best_innings.is_out),
        fours=fours,
        sixes=sixes,
        thirties=sum(1 for r in innings if 30 <= r.runs < 50),
        fifties=sum(1 for r in innings if 50 <= r.runs < 100),
        hundreds=sum(1 for r in innings if r.runs >= 100),
        ducks=sum(1 for r in innings if r.is_out and r.runs == 0),
        dot_ball_percentage=_pct(sum(r.dots_faced for r in innings), balls_faced),
        boundary_percentage=_pct(4 * fours + 6 * sixes, runs),
        # Bowling
        innings_bowled=len(spells),
        balls_bowled=balls_bowled,
        overs_bowled=overs_from_balls(balls_bowled),
        maidens=sum(r.maidens for r in spells),
        runs_conceded=runs_conceded,
        wickets_taken=wickets,
        best_bowling=f"{best_spell.wickets}/{best_spell.runs_conceded}" if best_spell else None,
        bowling_average=_ratio(runs_conceded, wickets),
        bowling_strike_rate=_ratio(balls_bowled, wickets, 1),
        bowling_economy=round(runs_conceded / (balls_bowled / 6), 2) if balls_bowled else 0.0,
        bowling_dot_ball_percentage=_pct(sum(r.dots_bowled for r in spells), balls_bowled),
        wides=sum(r.wides for r in spells),
        no_balls=sum(r.no_balls for r in spells),
        three_wicket_hauls=sum(1 for r in spells if r.wickets >= 3),
        # Fielding
        catches=sum(r.catches for r in rows),
        run_outs=sum(r.run_outs for r in rows),
        stumpings=sum(r.stumpings for r in rows),
        recent_form=[
            CricketFormItem(
                match_id=r.match_id,
                match_date=r.match_date,
                match_format=r.match_format,
                batted=r.batted,
                runs=r.runs,
                balls_faced=r.balls_faced,
                not_out=r.batted and not r.is_out,
                balls_bowled=r.balls_bowled,
                wickets=r.wickets,
                runs_conceded=r.runs_conceded,
                performance_rating=r.performance_rating,
            )
            for r in rows[:RECENT_FORM_SIZE]
        ],
    )


def summarize_football(rows: Sequence[PlayerMatchStats]) -> FootballPlayerStats:
    """`rows` must be newest first (as returned by filter_rows)."""
    goals = sum(r.goals for r in rows)
    assists = sum(r.assists for r in rows)
    rating, rated_matches = career_rating(rows)
    return FootballPlayerStats(
        matches_played=len(rows),
        rating=rating,
        rated_matches=rated_matches,
        goals=goals,
        penalty_goals=sum(r.penalty_goals for r in rows),
        own_goals=sum(r.own_goals for r in rows),
        assists=assists,
        goal_contributions=goals + assists,
        goals_per_match=round(goals / len(rows), 2) if rows else 0.0,
        yellow_cards=sum(r.yellow_cards for r in rows),
        red_cards=sum(r.red_cards for r in rows),
        substitutions_in=sum(1 for r in rows if r.subbed_on),
        recent_form=[
            FootballFormItem(
                match_id=r.match_id,
                match_date=r.match_date,
                match_format=r.match_format,
                goals=r.goals,
                assists=r.assists,
                yellow_cards=r.yellow_cards,
                red_cards=r.red_cards,
                performance_rating=r.performance_rating,
            )
            for r in rows[:RECENT_FORM_SIZE]
        ],
    )


def match_line(row: PlayerMatchStats) -> Optional[str]:
    """One-line summary for match history, e.g. "42* (28) · 2/18 (3 ov) · 1 ct"."""
    parts: List[str] = []
    if row.sport_slug == "cricket":
        if row.batted:
            parts.append(f"{row.runs}{'' if row.is_out else '*'} ({row.balls_faced})")
        if row.balls_bowled or row.wides or row.no_balls:
            parts.append(f"{row.wickets}/{row.runs_conceded} ({overs_from_balls(row.balls_bowled):g} ov)")
        for count, label in ((row.catches, "ct"), (row.run_outs, "ro"), (row.stumpings, "st")):
            if count:
                parts.append(f"{count} {label}")
    elif row.sport_slug == "football":
        for count, one, many in (
            (row.goals, "goal", "goals"),
            (row.assists, "assist", "assists"),
            (row.yellow_cards, "yellow", "yellows"),
            (row.red_cards, "red", "reds"),
        ):
            if count:
                parts.append(f"{count} {one if count == 1 else many}")
    return " · ".join(parts) or None
