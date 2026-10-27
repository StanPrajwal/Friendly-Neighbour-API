"""
Capacity planner: how many matches a format needs, and whether they fit the grounds,
days and time slots the organizer has. Pure functions, no database.
"""
import math
from typing import List, Optional

from app.modules.tournaments.models import TournamentFormat
from app.modules.tournaments.schemas import CapacityCheck, CapacityResult, SuggestedSetup

DEFAULT_POOL_SIZE = 4


def pool_sizes(teams: int, pools: int) -> List[int]:
    """Split teams into pools whose sizes differ by at most one: 30 teams, 7 pools -> [5, 5, 4, 4, 4, 4, 4]."""
    pools = max(1, min(pools, teams))
    base, extra = divmod(teams, pools)
    return [base + 1] * extra + [base] * (pools - extra)


def round_robin_matches(size: int) -> int:
    return size * (size - 1) // 2


def suggest_setup(teams: int) -> SuggestedSetup:
    """What the app proposes for a team count; the organizer can change all of it."""
    if teams <= 8:
        return SuggestedSetup(format=TournamentFormat.LEAGUE, pool_count=None, advance_per_pool=None)
    pools = math.ceil(teams / DEFAULT_POOL_SIZE)
    return SuggestedSetup(format=TournamentFormat.POOLS_KNOCKOUT, pool_count=pools, advance_per_pool=2)


def check_capacity(req: CapacityCheck) -> CapacityResult:
    n = req.teams
    notes: List[str] = []
    pool_matches = 0
    knockout_teams = 0
    sizes: Optional[List[int]] = None

    if req.format == TournamentFormat.KNOCKOUT:
        knockout_teams = n
    elif req.format == TournamentFormat.LEAGUE:
        pool_matches = round_robin_matches(n)
        knockout_teams = 2 if n > 2 else 0  # top 2 play the final
    else:
        pools = req.pool_count or 1
        sizes = pool_sizes(n, pools)
        if pools > n:
            notes.append(f"Only {n} teams, so {len(sizes)} pools are used.")
        pool_matches = sum(round_robin_matches(s) for s in sizes)
        advance = req.advance_per_pool or 2
        if advance > min(sizes):
            notes.append(f"Smallest pool has {min(sizes)} teams; at most {min(sizes)} can advance from it.")
            advance = min(sizes)
        knockout_teams = len(sizes) * advance
        if knockout_teams & (knockout_teams - 1):
            bracket = 1 << (knockout_teams - 1).bit_length()
            notes.append(
                f"{knockout_teams} teams advance; the bracket of {bracket} gives {bracket - knockout_teams} top seeds a bye."
            )

    knockout_matches = max(0, knockout_teams - 1)
    needed = pool_matches + knockout_matches

    slots = None
    fits = None
    if req.grounds and req.match_days and req.slots_per_day:
        slots = req.grounds * req.match_days * req.slots_per_day
        fits = needed <= slots
        if not fits:
            short = needed - slots
            per_day = req.grounds * req.slots_per_day
            notes.append(
                f"Short by {short} matches: add {math.ceil(short / per_day)} more day(s), "
                f"or {math.ceil(short / (req.match_days * req.slots_per_day))} more ground(s), or use a shorter format."
            )

    return CapacityResult(
        teams=n,
        format=req.format,
        pool_sizes=sizes,
        pool_matches=pool_matches,
        knockout_teams=knockout_teams,
        knockout_matches=knockout_matches,
        matches_needed=needed,
        slots_available=slots,
        fits=fits,
        notes=notes,
        suggested=suggest_setup(n),
    )
