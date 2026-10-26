"""
System performance rating: every player gets a 0-10 score per completed match,
worked out from the match's own scoring so a 6-over box game and a T20 are judged
on their own terms.

Cricket: everything is converted to "runs-equivalent" impact, then squashed to 0-10
around 5 (an average contribution):
  batting  = runs + half of the runs scored above/below the match's run rate
  bowling  = wickets x (what a wicket was worth in this match) + runs saved vs the match rate
  fielding = catches / stumpings / run-outs as a share of a wicket's worth
A player with nothing recorded (didn't bat, bowl or take part in a dismissal) gets no
rating rather than a fake average.

Football: the scorer only records goals, assists, own goals and cards today, so only
players involved in one of those get a rating. Clean sheets and minutes need lineups.
"""
import math
from typing import Iterable, List, Optional, Sequence

from app.modules.stats.models import PlayerMatchStats

MIN_RATED_MATCHES = 3  # career rating is hidden until there's enough to go on
CAREER_WINDOW = 10
RECENCY_DECAY = 0.9  # each older match counts 10% less
WICKET_SMOOTHING = 2


def _squash(impact: float, scale: float) -> float:
    """Map any impact to 0.5-9.5, with 0 impact -> 5.0."""
    return round(min(10.0, max(0.0, 5 + 4.5 * math.tanh(impact / scale))), 1)


def rate_cricket_match(rows: Sequence[PlayerMatchStats]) -> None:
    """Set performance_rating on each row of one cricket match (in place)."""
    # Runs charged to bowlers (bat runs + wides/no-balls); byes are nobody's doing
    total_runs = sum(r.runs_conceded for r in rows) or sum(r.runs for r in rows)
    legal_balls = sum(r.balls_bowled for r in rows)
    wickets = sum(r.wickets for r in rows)

    run_rate = total_runs / legal_balls if legal_balls else 1.0  # runs per ball
    # What one wicket was worth in this match: runs per wicket, smoothed with two extra
    # wickets so a match where only one fell doesn't make that wicket worth every run
    wicket_value = min(25.0, max(6.0, total_runs / (wickets + WICKET_SMOOTHING)))
    involved = [r for r in rows if _cricket_involved(r)]
    # A "big" contribution is about twice an even share of the match's runs
    scale = max(8.0, 2 * total_runs / max(1, len(involved)))

    for r in rows:
        if r not in involved:
            r.performance_rating = None
            continue
        batting = 0.0
        if r.batted:
            batting = r.runs + 0.5 * (r.runs - r.balls_faced * run_rate)
            if r.is_out and r.runs == 0:
                batting -= 0.25 * wicket_value  # a duck costs the side
        bowling = 0.0
        if r.balls_bowled or r.wides or r.no_balls:
            bowling = r.wickets * wicket_value + (r.balls_bowled * run_rate - r.runs_conceded) + 2 * r.maidens
        fielding = wicket_value * (0.4 * r.catches + 0.4 * r.stumpings + 0.5 * r.run_outs)
        r.performance_rating = _squash(batting + bowling + fielding, scale)


def _cricket_involved(r: PlayerMatchStats) -> bool:
    return bool(r.batted or r.balls_bowled or r.wides or r.no_balls or r.catches or r.run_outs or r.stumpings)


def rate_football_match(rows: Sequence[PlayerMatchStats]) -> None:
    for r in rows:
        involved = r.goals or r.assists or r.own_goals or r.yellow_cards or r.red_cards
        if not involved:
            r.performance_rating = None
            continue
        score = 6.0 + 1.5 * r.goals + 1.0 * r.assists - 1.0 * r.own_goals - 0.5 * r.yellow_cards - 2.0 * r.red_cards
        r.performance_rating = round(min(10.0, max(0.0, score)), 1)


def rate_match(sport_slug: str, rows: Sequence[PlayerMatchStats]) -> None:
    if sport_slug == "cricket":
        rate_cricket_match(rows)
    elif sport_slug == "football":
        rate_football_match(rows)


def career_rating(rows_newest_first: Iterable[PlayerMatchStats]) -> tuple[Optional[float], int]:
    """
    Recency-weighted average of the last rated matches. Returns (rating, rated_match_count);
    rating is None until MIN_RATED_MATCHES matches have a rating.
    """
    rated: List[float] = [r.performance_rating for r in rows_newest_first if r.performance_rating is not None]
    if len(rated) < MIN_RATED_MATCHES:
        return None, len(rated)
    recent = rated[:CAREER_WINDOW]
    weights = [RECENCY_DECAY**i for i in range(len(recent))]
    return round(sum(v * w for v, w in zip(recent, weights)) / sum(weights), 1), len(rated)
