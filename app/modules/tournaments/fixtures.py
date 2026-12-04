"""
Pool draw, round-robin pairings and the slot schedule. Pure functions, no database, so they are
easy to test and the same inputs always give the same fixtures.
"""
import random
from dataclasses import dataclass
from typing import Dict, Hashable, List, Optional, Sequence, Set, Tuple

from app.modules.tournaments.planner import pool_sizes

POOL_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def pool_names(count: int) -> List[str]:
    return list(POOL_LETTERS[:count])


def draw_pools(
    teams: Sequence[Hashable], pool_count: int, seeded: bool, rng: Optional[random.Random] = None
) -> Dict[Hashable, str]:
    """
    Put teams into pools whose sizes differ by at most one.
    Seeded: `teams` is already strongest first, and they are dealt in a snake (A B C C B A A B C...)
    so every pool gets a fair mix. Random: shuffled first, then dealt the same way.
    """
    order = list(teams)
    if not seeded:
        (rng or random.Random()).shuffle(order)
    sizes = pool_sizes(len(order), pool_count)
    names = pool_names(len(sizes))
    filled = [0] * len(sizes)
    result: Dict[Hashable, str] = {}

    snake: List[int] = []
    forward = True
    while len(snake) < len(order):
        lane = list(range(len(sizes))) if forward else list(range(len(sizes) - 1, -1, -1))
        snake.extend(lane)
        forward = not forward

    pick = iter(snake)
    for team in order:
        pool = next(pick)
        while filled[pool] >= sizes[pool]:  # a smaller pool is already full
            pool = next(pick)
        filled[pool] += 1
        result[team] = names[pool]
    return result


def round_robin_rounds(teams: Sequence[Hashable]) -> List[List[Tuple[Hashable, Hashable]]]:
    """
    Everyone plays everyone once, grouped into rounds where nobody plays twice (circle method).
    With an odd number of teams one team rests each round.
    """
    ring: List[Optional[Hashable]] = list(teams)
    if len(ring) < 2:
        return []
    if len(ring) % 2:
        ring.append(None)  # the team drawn against None sits the round out
    n = len(ring)
    rounds = []
    for r in range(n - 1):
        pairs = []
        for i in range(n // 2):
            a, b = ring[i], ring[n - 1 - i]
            if a is None or b is None:
                continue
            # Swap the fixed team's side every other round so nobody is always listed first
            pairs.append((b, a) if i == 0 and r % 2 else (a, b))
        rounds.append(pairs)
        ring = [ring[0], ring[-1]] + ring[1:-1]
    return rounds


def interleave_pools(pool_rounds: Dict[str, List[List[Tuple[Hashable, Hashable]]]]) -> List[Tuple[str, int, Tuple[Hashable, Hashable]]]:
    """Round 1 of every pool, then round 2 of every pool... so pools progress together."""
    games = []
    most = max((len(r) for r in pool_rounds.values()), default=0)
    for round_no in range(most):
        for pool in sorted(pool_rounds):
            rounds = pool_rounds[pool]
            if round_no < len(rounds):
                games.extend((pool, round_no + 1, pair) for pair in rounds[round_no])
    return games


@dataclass(frozen=True)
class Slot:
    index: int  # time slot counted from the first one on day 1
    day: int  # 0-based
    slot: int  # 0-based slot within the day
    ground: int  # 1-based


def schedule(pairs: Sequence[Tuple[Hashable, Hashable]], grounds: int, slots_per_day: int) -> List[Slot]:
    """
    Give every game (in the order given) a time slot and a ground.
    A team never plays two games at once, and where possible it gets a slot off between games.
    Games keep their order unless that would make a team play back to back.
    """
    pending = list(range(len(pairs)))
    placed: Dict[int, Slot] = {}
    played_last: Set[Hashable] = set()
    t = 0
    while pending:
        day, slot = divmod(t, slots_per_day)
        resting = played_last if slot > 0 else set()  # a new day is a fresh start
        busy: Set[Hashable] = set()
        chosen: List[int] = []
        for allow_back_to_back in (False, True):
            for g in pending:
                if len(chosen) >= grounds:
                    break
                if g in chosen:
                    continue
                a, b = pairs[g]
                if a in busy or b in busy:
                    continue
                if not allow_back_to_back and (a in resting or b in resting):
                    continue
                chosen.append(g)
                busy.update((a, b))
        for ground, g in enumerate(chosen, start=1):
            placed[g] = Slot(index=t, day=day, slot=slot, ground=ground)
        chosen_set = set(chosen)
        pending = [g for g in pending if g not in chosen_set]
        played_last = busy
        t += 1
    return [placed[g] for g in range(len(pairs))]
