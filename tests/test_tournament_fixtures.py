import random
import uuid
from collections import Counter
from itertools import combinations

import pytest
from httpx import AsyncClient

from app.modules.cricket.models import CricketInnings, CricketMatchConfig
from app.modules.matches.models import Match, MatchStatus
from app.modules.tournaments.fixtures import draw_pools, round_robin_rounds, schedule
from app.modules.tournaments.standings import GameResult, rank
from tests.test_tournaments import _register, _tournament, _user


# --- Draw, pairings, schedule (pure) ---

def test_seeded_draw_deals_a_snake_and_random_draw_stays_balanced():
    seeded = draw_pools(list(range(1, 9)), 2, seeded=True)
    assert sorted(t for t, p in seeded.items() if p == "A") == [1, 4, 5, 8]
    assert sorted(t for t, p in seeded.items() if p == "B") == [2, 3, 6, 7]

    # 10 teams in 3 pools: sizes 4/3/3 whatever the shuffle
    for s in range(20):
        sizes = Counter(draw_pools(list(range(10)), 3, seeded=False, rng=random.Random(s)).values())
        assert sorted(sizes.values()) == [3, 3, 4]


def test_round_robin_everyone_meets_once_and_nobody_plays_twice_a_round():
    for n in (2, 3, 4, 5, 6, 7):
        rounds = round_robin_rounds(list(range(n)))
        games = [frozenset(g) for r in rounds for g in r]
        assert len(games) == n * (n - 1) // 2
        assert set(games) == {frozenset(p) for p in combinations(range(n), 2)}
        for r in rounds:
            teams = [t for g in r for t in g]
            assert len(teams) == len(set(teams))


def test_schedule_never_double_books_and_rests_teams_when_it_can():
    pairs = [g for r in round_robin_rounds(list(range(4))) for g in r]  # 6 games
    slots = schedule(pairs, grounds=2, slots_per_day=8)
    by_slot = {}
    for (a, b), s in zip(pairs, slots):
        by_slot.setdefault(s.index, []).extend([a, b])
    for teams in by_slot.values():
        assert len(teams) == len(set(teams)) <= 4
    assert max(by_slot) == 2  # 6 games on 2 grounds: 3 slots, no gaps

    # 3 teams, 1 ground: every game shares a team with the last, so back-to-back is unavoidable
    pairs3 = [g for r in round_robin_rounds([0, 1, 2]) for g in r]
    assert [s.index for s in schedule(pairs3, grounds=1, slots_per_day=8)] == [0, 1, 2]

    # Slots roll over into the next day
    day_two = schedule(pairs, grounds=1, slots_per_day=4)
    assert [s.day for s in day_two] == [0, 0, 0, 0, 1, 1]


def _win(home, away, winner, hs, as_, hb=36, ab=36, hw=0, aw=0):
    return GameResult(home, away, True, winner, hs, as_, hb, ab, hw, aw)


def test_cricket_table_points_nrr_head_to_head_and_lots():
    # A beat B, B beat C, C beat A: all on 2 points with one win -> net run rate decides
    games = [
        _win("A", "B", "A", 80, 40),  # A: big win
        _win("B", "C", "B", 60, 55),
        _win("C", "A", "C", 50, 49),
    ]
    table = rank(["A", "B", "C"], games, "cricket", salt="t")
    # A: 129 off 72 balls for, 90 against (+3.25); C: 105 for, 109 against (-0.33); B: -2.92
    assert [r.team for r in table] == ["A", "C", "B"]
    assert all(r.points == 2 for r in table)
    assert table[0].net_run_rate > table[1].net_run_rate > table[2].net_run_rate

    # P and Q both have one win and no run rate yet; P beat Q, so head-to-head puts P first
    no_balls = [
        _win("P", "Q", "P", 50, 40, 0, 0), _win("Q", "R", "Q", 50, 40, 0, 0),
        _win("S", "P", "S", 50, 40, 0, 0), _win("S", "R", "S", 50, 40, 0, 0),
    ]
    table = rank(["P", "Q", "R", "S"], no_balls, "cricket", salt="t")
    assert [r.team for r in table] == ["S", "P", "Q", "R"]
    assert table[1].note == table[2].note == "Level with another team; placed by head-to-head"
    assert rank(["X", "Y"], [GameResult("X", "Y", False)], "cricket", salt="t")[0].points == 1  # no result

    # Nothing separates two teams: draw of lots, the same every time
    level = [_win("P", "Q", None, 50, 50)]
    first = [r.team for r in rank(["P", "Q"], level, "cricket", salt="t1")]
    assert first == [r.team for r in rank(["Q", "P"], level, "cricket", salt="t1")]
    assert "draw of lots" in rank(["P", "Q"], level, "cricket", salt="t1")[0].note

    # Nobody has played: alphabetical, no tie-break notes
    fresh = rank(["Zeta", "Alpha"], [], "cricket", salt="t")
    assert [r.team for r in fresh] == ["Alpha", "Zeta"] and fresh[0].note is None


def test_football_table_uses_goal_difference_then_goals():
    games = [
        GameResult("A", "B", True, "A", 3, 0),
        GameResult("C", "D", True, "C", 4, 2),
        GameResult("B", "D", True, None, 1, 1),
    ]
    table = rank(["A", "B", "C", "D"], games, "football", salt="t")
    # A and C on 3 pts: GD +3 beats +2. B and D on 1 pt: D's GD -2 beats B's -3
    assert [r.team for r in table] == ["A", "C", "D", "B"]
    assert table[0].points == 3 and table[2].points == 1


# --- API flow ---

async def _setup(client: AsyncClient, teams: int = 6, **overrides) -> tuple[dict, dict, list]:
    org = await _user(client, f"org-{uuid.uuid4().hex[:6]}@x.com", "Organizer")
    t = await _tournament(
        client, org, team_cap=teams, roster_min=2, roster_max=5, auto_approve=True, **overrides
    )
    captains = []
    for i in range(teams):
        cap = await _user(client, f"cap{i}-{uuid.uuid4().hex[:6]}@x.com", f"Captain {i}")
        res = await _register(client, t, cap, f"Team {chr(65 + i)}", players=f"Player {i}a\nPlayer {i}b")
        assert res.status_code == 201, res.text
        captains.append({**cap, "team": res.json()["team"]["id"]})
    return org, t, captains


async def _close(client, t, org):
    res = await client.post(f"/api/v1/tournaments/{t['id']}/status", headers=org["h"], json={"status": "REGISTRATION_CLOSED"})
    assert res.status_code == 200, res.text


SCHEDULE = {"first_match_time": "07:00", "slot_minutes": 60, "grounds": 2, "slots_per_day": 6}


@pytest.mark.asyncio
async def test_draw_then_fixtures_become_real_matches(client: AsyncClient):
    org, t, caps = await _setup(client)
    base = f"/api/v1/tournaments/{t['id']}"

    early = await client.post(f"{base}/pools/draw", headers=org["h"], json={"method": "RANDOM"})
    assert early.status_code == 400 and early.json()["error"]["code"] == "CLOSE_REGISTRATION_FIRST"
    await _close(client, t, org)
    assert (await client.post(f"{base}/pools/draw", headers=caps[0]["h"], json={"method": "RANDOM"})).status_code == 403

    # Manual draw is checked: every team placed, real pool letters, at least 2 per pool
    bad = await client.post(
        f"{base}/pools/draw", headers=org["h"],
        json={"method": "MANUAL", "assignments": {c["team"]: "A" for c in caps[:5]} | {caps[5]["team"]: "C"}},
    )
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "UNKNOWN_POOL"
    lopsided = await client.post(
        f"{base}/pools/draw", headers=org["h"],
        json={"method": "MANUAL", "assignments": {c["team"]: "A" for c in caps[:5]} | {caps[5]["team"]: "B"}},
    )
    assert lopsided.status_code == 400 and lopsided.json()["error"]["code"] == "POOL_TOO_SMALL"

    drawn = await client.post(f"{base}/pools/draw", headers=org["h"], json={"method": "RANDOM"})
    assert drawn.status_code == 200, drawn.text
    pools = drawn.json()
    assert [len(p["teams"]) for p in pools["pools"]] == [3, 3] and pools["can_draw"] is True

    made = await client.post(f"{base}/fixtures", headers=org["h"], json=SCHEDULE)
    assert made.status_code == 201, made.text
    fixtures = made.json()["fixtures"]
    assert len(fixtures) == 6  # 3 games in each pool of 3
    assert [f["number"] for f in fixtures] == list(range(1, 7))
    assert {f["pool"] for f in fixtures} == {"A", "B"}
    assert fixtures[0]["scheduled_at"].startswith(f"{t['start_date']}T01:30")  # 07:00 IST

    # Each fixture is a match with both rosters, which the public feed doesn't list
    match = (await client.get(f"/api/v1/matches/{fixtures[0]['match_id']}")).json()
    assert match["title"] == f"{fixtures[0]['home']['name']} vs {fixtures[0]['away']['name']}"
    assert len(match["participants"]) == 6  # captain + 2 players each side
    assert {p["team_side"] for p in match["participants"]} == {"TEAM_A", "TEAM_B"}
    assert match["host_team"]["name"] == fixtures[0]["home"]["name"]
    assert match["tournament"] == {
        "id": t["id"], "name": t["name"], "fixture_number": 1, "pool": fixtures[0]["pool"], "stage": "POOL",
    }
    feed = (await client.get("/api/v1/matches")).json()
    assert all(m["id"] != match["id"] for m in (feed if isinstance(feed, list) else feed.get("items", [])))
    stranger = await _user(client, "stranger@x.com", "Stranger")
    join = await client.post(f"/api/v1/matches/{match['id']}/join", headers=stranger["h"])
    assert join.status_code == 400 and join.json()["error"]["code"] == "TOURNAMENT_MATCH"

    # Teams are fixed now; rosters still sync into upcoming games
    assert (await client.post(f"{base}/pools/draw", headers=org["h"], json={"method": "RANDOM"})).status_code == 409
    withdraw = await client.post(f"{base}/teams/{caps[0]['team']}/withdraw", headers=caps[0]["h"])
    assert withdraw.status_code == 409
    home_team = fixtures[0]["home"]["team_id"]
    cap = next(c for c in caps if c["team"] == home_team)
    added = await client.post(f"{base}/teams/{home_team}/players", headers=cap["h"], json={"text": "Late Signing"})
    assert added.status_code == 201 and len(added.json()["added"]) == 1
    match = (await client.get(f"/api/v1/matches/{fixtures[0]['match_id']}")).json()
    assert len(match["participants"]) == 7

    # Clearing deletes the games; then the draw can be redone
    assert (await client.delete(f"{base}/fixtures", headers=org["h"])).status_code == 204
    assert (await client.get(f"/api/v1/matches/{fixtures[0]['match_id']}")).status_code == 404
    assert (await client.post(f"{base}/pools/draw", headers=org["h"], json={"method": "SEEDED"})).status_code == 200

    # Start needs fixtures; once started they can't be cleared
    start = await client.post(f"{base}/status", headers=org["h"], json={"status": "IN_PROGRESS"})
    assert start.status_code == 400 and start.json()["error"]["code"] == "NO_FIXTURES"
    assert (await client.post(f"{base}/fixtures", headers=org["h"], json=SCHEDULE)).status_code == 201
    assert (await client.post(f"{base}/status", headers=org["h"], json={"status": "IN_PROGRESS"})).status_code == 200
    assert (await client.delete(f"{base}/fixtures", headers=org["h"])).status_code == 400


@pytest.mark.asyncio
async def test_fixtures_warn_when_they_run_past_the_end_date(client: AsyncClient):
    org, t, _ = await _setup(client, teams=4, format="LEAGUE", pool_count=None, advance_per_pool=None)
    base = f"/api/v1/tournaments/{t['id']}"
    await _close(client, t, org)
    await client.post(f"{base}/pools/draw", headers=org["h"], json={"method": "RANDOM"})
    tight = {"first_match_time": "08:00", "slot_minutes": 90, "grounds": 1, "slots_per_day": 2}
    made = (await client.post(f"{base}/fixtures", headers=org["h"], json=tight)).json()
    assert len(made["fixtures"]) == 6  # league of 4
    assert any("past the end date" in w for w in made["warnings"])

    too_late = {"first_match_time": "22:00", "slot_minutes": 60, "grounds": 1, "slots_per_day": 3}
    assert (await client.post(f"{base}/fixtures", headers=org["h"], json=too_late)).status_code == 422


async def _play(session_factory, match_id: str, first_side_is_home: bool, first: tuple, second: tuple, overs: int = 6):
    """Write a finished two-innings game straight into the scorer's tables: (runs, wickets, balls) per innings."""
    async with session_factory() as s:
        match = await s.get(Match, uuid.UUID(match_id))
        home, away = match.host_team_id, match.opposing_team_id
        bat1, bat2 = (home, away) if first_side_is_home else (away, home)
        s.add(CricketMatchConfig(match_id=match.id, overs_per_innings=overs, wickets_per_innings=5))
        for number, (bat, (runs, wkts, balls)) in enumerate(((bat1, first), (bat2, second)), start=1):
            s.add(
                CricketInnings(
                    match_id=match.id, innings_number=number, batting_team_id=bat,
                    bowling_team_id=bat2 if bat == bat1 else bat1, total_runs=runs, total_wickets=wkts,
                    total_legal_balls=balls, target_runs=first[0] + 1 if number == 2 else None, is_completed=True,
                )
            )
        match.status = MatchStatus.COMPLETED
        await s.commit()


@pytest.mark.asyncio
async def test_results_feed_the_points_table(client: AsyncClient, session_factory):
    org, t, caps = await _setup(client, teams=3, format="LEAGUE", pool_count=None, advance_per_pool=None)
    base = f"/api/v1/tournaments/{t['id']}"
    await _close(client, t, org)
    await client.post(f"{base}/pools/draw", headers=org["h"], json={"method": "RANDOM"})
    fixtures = (await client.post(f"{base}/fixtures", headers=org["h"], json=SCHEDULE)).json()["fixtures"]
    f1, f2, f3 = fixtures

    # Game 1: home 60/2 in 6 overs, away bowled out for 40 in 4 overs -> home by 20 runs
    await _play(session_factory, f1["match_id"], True, (60, 2, 36), (40, 5, 24))
    # Game 2: away bats first, 50/3; home chases 51/1 in 5 overs -> home by 4 wickets
    await _play(session_factory, f2["match_id"], False, (50, 3, 36), (51, 1, 30))
    # Game 3: called off
    async with session_factory() as s:
        (await s.get(Match, uuid.UUID(f3["match_id"]))).status = MatchStatus.CANCELLED
        await s.commit()

    listed = (await client.get(f"{base}/fixtures")).json()["fixtures"]
    assert listed[0]["result"] == f"{f1['home']['name']} won by 20 runs"
    assert listed[0]["home"]["score"] == "60/2 (6)" and listed[0]["away"]["score"] == "40/5 (4)"
    assert listed[0]["winner_team_id"] == f1["home"]["team_id"]
    assert listed[1]["result"] == f"{f2['home']['name']} won by 4 wickets"
    assert listed[2]["result"] == "Called off, no result"

    table = (await client.get(f"{base}/standings")).json()
    assert table["sport"] == "cricket"
    pool = table["pools"][0]
    assert pool["played"] == 3 and pool["total"] == 3 and pool["complete"] is True and pool["advance"] == 2
    rows = {r["team_id"]: r for r in pool["rows"]}
    assert sum(r["points"] for r in pool["rows"]) == 2 + 2 + 1 + 1  # two wins, one no-result
    assert rows[f1["home"]["team_id"]]["won"] >= 1 and rows[f1["away"]["team_id"]]["lost"] >= 1
    assert [r["position"] for r in pool["rows"]] == [1, 2, 3]
    assert pool["rows"][0]["in_qualifying_place"] and not pool["rows"][2]["in_qualifying_place"]

    # Net run rate per team; a bowled-out side counts its full 6 overs (36 balls)
    tally = {tid: [0, 0, 0, 0] for tid in rows}  # runs for, balls faced, runs against, balls bowled

    def add(batting, bowling, runs, wkts, balls):
        balls = 36 if wkts >= 5 else balls
        tally[batting][0] += runs
        tally[batting][1] += balls
        tally[bowling][2] += runs
        tally[bowling][3] += balls

    h1, a1 = f1["home"]["team_id"], f1["away"]["team_id"]
    add(h1, a1, 60, 2, 36)
    add(a1, h1, 40, 5, 24)
    h2, a2 = f2["home"]["team_id"], f2["away"]["team_id"]
    add(a2, h2, 50, 3, 36)
    add(h2, a2, 51, 1, 30)
    for tid, (rf, bf, ra, bb) in tally.items():
        expected = round(rf * 6 / bf - ra * 6 / bb, 3) if bf and bb else None
        assert rows[tid]["net_run_rate"] == expected, (tid, rows[tid], expected)


@pytest.mark.asyncio
async def test_moving_a_game_keeps_the_local_time_and_skips_started_games(client: AsyncClient, session_factory):
    org, t, _ = await _setup(client, teams=3, format="LEAGUE", pool_count=None, advance_per_pool=None)
    base = f"/api/v1/tournaments/{t['id']}"
    await _close(client, t, org)
    await client.post(f"{base}/pools/draw", headers=org["h"], json={"method": "RANDOM"})
    first, second, _ = (await client.post(f"{base}/fixtures", headers=org["h"], json=SCHEDULE)).json()["fixtures"]

    moved = await client.patch(
        f"{base}/fixtures/{first['id']}", headers=org["h"],
        json={"scheduled_at": f"{t['end_date']}T08:00:00+05:30", "ground": 2},
    )
    assert moved.status_code == 200, moved.text
    row = next(f for f in moved.json()["fixtures"] if f["id"] == first["id"])
    assert row["scheduled_at"].replace("+00:00", "Z") == f"{t['end_date']}T02:30:00Z"  # 08:00 IST
    assert row["ground"] == 2
    match = (await client.get(f"/api/v1/matches/{first['match_id']}")).json()
    assert match["scheduled_start_time"].startswith(f"{t['end_date']}T02:30")
    assert match["venue_name"].endswith("Ground 2")

    async with session_factory() as s:
        (await s.get(Match, uuid.UUID(second["match_id"]))).status = MatchStatus.LIVE
        await s.commit()
    live = await client.patch(f"{base}/fixtures/{second['id']}", headers=org["h"], json={"ground": 2})
    assert live.status_code == 400 and live.json()["error"]["code"] == "MATCH_STARTED"
