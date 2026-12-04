"""
Points tables. Pure functions: results go in, ranked rows come out.

Cricket: win 2, tie 1, no result 1, loss 0. Order: points, wins, net run rate, head-to-head,
wickets taken, then a draw of lots.
Football: win 3, draw 1, no result 1, loss 0. Order: points, goal difference, goals scored,
head-to-head, then a draw of lots.
The draw of lots is a fixed hash of the tournament and team ids, so the table never reshuffles on reload.
"""
import hashlib
from dataclasses import dataclass, field
from typing import Callable, Dict, Hashable, List, Optional, Sequence, Tuple

POINTS = {
    "cricket": {"win": 2, "tie": 1, "no_result": 1},
    "football": {"win": 3, "tie": 1, "no_result": 1},
}


@dataclass
class GameResult:
    home: Hashable
    away: Hashable
    played: bool  # False: abandoned or called off, no result
    winner: Optional[Hashable] = None  # None with played=True is a tie / draw
    home_score: int = 0  # runs or goals
    away_score: int = 0
    # Cricket only: balls each side faced (the full quota if bowled out) and wickets each side lost
    home_balls: int = 0
    away_balls: int = 0
    home_wickets: int = 0
    away_wickets: int = 0


@dataclass
class Row:
    team: Hashable
    played: int = 0
    won: int = 0
    lost: int = 0
    tied: int = 0  # draws in football
    no_result: int = 0
    points: int = 0
    scored: int = 0  # runs or goals for
    conceded: int = 0
    balls_faced: int = 0
    balls_bowled: int = 0
    wickets_taken: int = 0
    position: int = 0
    note: Optional[str] = None  # which tie-breaker placed this team, when one was needed
    form: List[str] = field(default_factory=list)  # "W", "L", "T", "N", oldest first

    @property
    def net_run_rate(self) -> Optional[float]:
        if not self.balls_faced or not self.balls_bowled:
            return None
        return round(self.scored * 6 / self.balls_faced - self.conceded * 6 / self.balls_bowled, 3)

    @property
    def goal_difference(self) -> int:
        return self.scored - self.conceded


def _lot(salt: str, team: Hashable) -> str:
    return hashlib.sha256(f"{salt}:{team}".encode()).hexdigest()


def build_rows(teams: Sequence[Hashable], results: Sequence[GameResult], sport: str) -> Dict[Hashable, Row]:
    pts = POINTS.get(sport, POINTS["cricket"])
    rows = {t: Row(team=t) for t in teams}
    for g in results:
        if g.home not in rows or g.away not in rows:
            continue
        home, away = rows[g.home], rows[g.away]
        home.played += 1
        away.played += 1
        if not g.played:
            for r in (home, away):
                r.no_result += 1
                r.points += pts["no_result"]
                r.form.append("N")
            continue
        home.scored += g.home_score
        home.conceded += g.away_score
        away.scored += g.away_score
        away.conceded += g.home_score
        home.balls_faced += g.home_balls
        home.balls_bowled += g.away_balls
        away.balls_faced += g.away_balls
        away.balls_bowled += g.home_balls
        home.wickets_taken += g.away_wickets
        away.wickets_taken += g.home_wickets
        if g.winner is None:
            for r in (home, away):
                r.tied += 1
                r.points += pts["tie"]
                r.form.append("T")
        else:
            win, lose = (home, away) if g.winner == g.home else (away, home)
            win.won += 1
            win.points += pts["win"]
            win.form.append("W")
            lose.lost += 1
            lose.form.append("L")
    return rows


def rank(
    teams: Sequence[Hashable],
    results: Sequence[GameResult],
    sport: str,
    salt: str,
    name_of: Callable[[Hashable], str] = str,
) -> List[Row]:
    rows = build_rows(teams, results, sport)
    cricket = sport != "football"

    def primary(r: Row) -> Tuple:
        if cricket:
            return (-r.points, -r.won, -(r.net_run_rate or 0.0))
        return (-r.points, -r.goal_difference, -r.scored)

    def secondary(r: Row) -> int:
        return -r.wickets_taken if cricket else 0

    ordered = sorted(rows.values(), key=lambda r: (primary(r), name_of(r.team)))
    final: List[Row] = []
    i = 0
    while i < len(ordered):
        j = i
        while j < len(ordered) and primary(ordered[j]) == primary(ordered[i]):
            j += 1
        group = ordered[i:j]
        if len(group) > 1 and any(r.played for r in group):
            group = _break_tie(group, results, sport, salt, secondary)
        final.extend(group)
        i = j

    for pos, r in enumerate(final, start=1):
        r.position = pos
    return final


def _break_tie(
    group: List[Row],
    results: Sequence[GameResult],
    sport: str,
    salt: str,
    secondary: Callable[[Row], int],
) -> List[Row]:
    """Teams level on the main measures: head-to-head among just them, then the next measure, then lots."""
    members = {r.team for r in group}
    mini = build_rows(list(members), [g for g in results if g.home in members and g.away in members], sport)

    def key(r: Row) -> Tuple:
        return (-mini[r.team].points, secondary(r), _lot(salt, r.team))

    ordered = sorted(group, key=key)
    for idx, r in enumerate(ordered):
        neighbours = [ordered[k] for k in (idx - 1, idx + 1) if 0 <= k < len(ordered)]
        decided_by = None
        for other in neighbours:
            if mini[r.team].points != mini[other.team].points:
                rule = "head-to-head"
            elif secondary(r) != secondary(other):
                rule = "wickets taken"
            else:
                rule = "draw of lots"
            # Report the deepest rule needed to separate this team from a neighbour
            order = ["head-to-head", "wickets taken", "draw of lots"]
            if decided_by is None or order.index(rule) > order.index(decided_by):
                decided_by = rule
        r.note = f"Level with another team; placed by {decided_by}" if decided_by else None
    return ordered
