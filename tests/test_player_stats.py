import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from httpx import AsyncClient

from app.modules.stats.aggregate import filter_rows, match_line, summarize_cricket
from app.modules.stats.service import overs_from_balls
from scripts.backfill_player_stats import backfill_player_stats


async def _player(client: AsyncClient, email: str, name: str) -> dict:
    res = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "Password123!", "full_name": name},
    )
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    me = (await client.get("/api/v1/users/me", headers=headers)).json()
    return {"id": me["id"], "headers": headers}


async def _match(client: AsyncClient, organizer: dict, sport_slug: str, match_format: str, players: list) -> str:
    sports = (await client.get("/api/v1/sports")).json()
    sport = next(s for s in sports if s["slug"] == sport_slug)
    res = await client.post(
        "/api/v1/matches",
        headers=organizer["headers"],
        json={
            "title": f"Stats test {match_format}",
            "sport_id": sport["id"],
            "match_format": match_format,
            "team_size": 6,
            "total_slots": 12,
            "venue_name": "Test Ground",
            "scheduled_start_time": "2026-10-18T06:00:00Z",
        },
    )
    match_id = res.json()["id"]
    for p in players:
        assert (await client.post(f"/api/v1/matches/{match_id}/join", headers=p["headers"])).status_code == 200
    return match_id


@pytest.fixture
async def cricket_side(client: AsyncClient):
    return {
        "org": await _player(client, "org@stats.com", "Organizer Fielder"),
        "s": await _player(client, "s@stats.com", "Striker S"),
        "n": await _player(client, "n@stats.com", "NonStriker N"),
        "a": await _player(client, "a@stats.com", "Bowler A"),
        "b": await _player(client, "b@stats.com", "Bowler B"),
        "t": await _player(client, "t@stats.com", "Number Three T"),
    }


async def _play_two_over_innings(client: AsyncClient, p: dict, match_id: str) -> None:
    """
    Over 1 (A to S): six dots -> a maiden.
    Over 2 (B): wide, N hits 4, 2 byes, N hits 6, N runs 1, S dot, S caught by the organizer.
    """
    org = p["org"]["headers"]
    res = await client.post(
        f"/api/v1/matches/{match_id}/cricket/config",
        headers=org,
        json={
            "overs_per_innings": 2,
            "wickets_per_innings": 3,
            "total_innings": 1,
            "opening_striker_id": p["s"]["id"],
            "opening_non_striker_id": p["n"]["id"],
            "opening_bowler_id": p["a"]["id"],
        },
    )
    assert res.status_code in (200, 201), res.text

    deliveries = [{"runs_off_bat": 0}] * 5 + [
        {"runs_off_bat": 0, "next_bowler_id": p["b"]["id"]},
        {"extras_type": "WIDE", "extras_runs": 1},
        {"runs_off_bat": 4},
        {"extras_type": "BYE", "extras_runs": 2},
        {"runs_off_bat": 6},
        {"runs_off_bat": 1},
        {"runs_off_bat": 0},
        {
            "is_wicket": True,
            "dismissal_type": "CAUGHT",
            "dismissed_player_id": p["s"]["id"],
            "fielder_id": p["org"]["id"],
            "incoming_batsman_id": p["t"]["id"],
        },
    ]
    for d in deliveries:
        res = await client.post(f"/api/v1/matches/{match_id}/cricket/ball", headers=org, json=d)
        assert res.status_code == 201, res.text
    assert res.json()["is_match_completed"] is True


async def _stats(client: AsyncClient, user_id: str, **params) -> dict:
    res = await client.get(f"/api/v1/users/{user_id}/stats", params=params)
    assert res.status_code == 200, res.text
    return res.json()


@pytest.mark.asyncio
async def test_cricket_stats_are_built_when_the_match_ends(client: AsyncClient, cricket_side):
    p = cricket_side
    match_id = await _match(client, p["org"], "cricket", "Box Cricket", [p["s"], p["n"], p["a"], p["b"], p["t"]])
    await _play_two_over_innings(client, p, match_id)

    s = (await _stats(client, p["s"]["id"]))["cricket"]
    assert s["matches_played"] == 1
    assert s["innings_batted"] == 1
    assert s["balls_faced"] == 8
    assert s["total_runs"] == 0
    assert s["ducks"] == 1
    assert s["batting_average"] == 0.0
    assert s["dot_ball_percentage"] == 100.0

    n = (await _stats(client, p["n"]["id"]))["cricket"]
    assert n["total_runs"] == 11
    assert n["balls_faced"] == 4  # the wide is not a ball faced
    assert n["fours"] == 1 and n["sixes"] == 1
    assert n["not_outs"] == 1
    assert n["batting_average"] is None  # never out
    assert n["highest_score"] == 11 and n["highest_score_not_out"] is True
    assert n["strike_rate"] == 275.0
    assert n["boundary_percentage"] == 90.9
    assert n["dot_ball_percentage"] == 25.0  # the bye ball

    a = (await _stats(client, p["a"]["id"]))["cricket"]
    assert a["overs_bowled"] == 1.0
    assert a["maidens"] == 1
    assert a["bowling_economy"] == 0.0
    assert a["best_bowling"] == "0/0"
    assert a["innings_batted"] == 0

    b = (await _stats(client, p["b"]["id"]))["cricket"]
    assert b["balls_bowled"] == 6
    assert b["runs_conceded"] == 12  # wide 1 + 4 + 6 + 1; the 2 byes are not charged
    assert b["wickets_taken"] == 1
    assert b["best_bowling"] == "1/12"
    assert b["bowling_economy"] == 12.0
    assert b["bowling_average"] == 12.0
    assert b["bowling_strike_rate"] == 6.0
    assert b["wides"] == 1
    assert b["maidens"] == 0
    assert b["bowling_dot_ball_percentage"] == 50.0

    org = await _stats(client, p["org"]["id"])
    assert org["cricket"]["catches"] == 1
    assert org["formats"]["cricket"] == ["Box Cricket"]

    history = (await client.get(f"/api/v1/users/{p['n']['id']}/matches")).json()
    assert history[0]["player_line"] == "11* (4)"
    b_history = (await client.get(f"/api/v1/users/{p['b']['id']}/matches")).json()
    assert b_history[0]["player_line"] == "1/12 (1 ov)"


@pytest.mark.asyncio
async def test_undo_after_the_last_ball_withdraws_the_stats(client: AsyncClient, cricket_side):
    p = cricket_side
    match_id = await _match(client, p["org"], "cricket", "Box Cricket", [p["s"], p["n"], p["a"], p["b"], p["t"]])
    await _play_two_over_innings(client, p, match_id)
    assert (await _stats(client, p["s"]["id"]))["cricket"]["matches_played"] == 1

    res = await client.post(f"/api/v1/matches/{match_id}/cricket/undo", headers=p["org"]["headers"])
    assert res.status_code == 200, res.text
    assert (await _stats(client, p["s"]["id"]))["cricket"]["matches_played"] == 0


@pytest.mark.asyncio
async def test_format_filter_and_backfill(client: AsyncClient, cricket_side, session_factory):
    p = cricket_side
    box = await _match(client, p["org"], "cricket", "Box Cricket", [p["s"], p["n"], p["a"], p["b"], p["t"]])
    await _play_two_over_innings(client, p, box)
    # A second match in another format that the organizer simply marks completed
    t20 = await _match(client, p["org"], "cricket", "T20", [p["n"]])
    res = await client.put(f"/api/v1/matches/{t20}", headers=p["org"]["headers"], json={"status": "COMPLETED"})
    assert res.status_code == 200, res.text

    all_formats = await _stats(client, p["n"]["id"])
    assert all_formats["cricket"]["matches_played"] == 2
    assert sorted(all_formats["formats"]["cricket"]) == ["Box Cricket", "T20"]

    box_only = await _stats(client, p["n"]["id"], match_format="box cricket")
    assert box_only["cricket"]["matches_played"] == 1
    assert box_only["cricket"]["total_runs"] == 11

    t20_only = await _stats(client, p["n"]["id"], match_format="T20")
    assert t20_only["cricket"]["matches_played"] == 1
    assert t20_only["cricket"]["total_runs"] == 0

    bad = await client.get(f"/api/v1/users/{p['n']['id']}/stats", params={"period": "forever"})
    assert bad.status_code == 422

    # Rebuilding everything gives the same numbers
    assert await backfill_player_stats(session_factory=session_factory) == 2
    assert (await _stats(client, p["n"]["id"]))["cricket"] == all_formats["cricket"]


@pytest.mark.asyncio
async def test_football_stats_include_assists_and_penalties(client: AsyncClient):
    org = await _player(client, "fb.org@stats.com", "Football Organizer")
    striker = await _player(client, "fb.striker@stats.com", "Striker")
    winger = await _player(client, "fb.winger@stats.com", "Winger")
    sub = await _player(client, "fb.sub@stats.com", "Super Sub")
    match_id = await _match(client, org, "football", "5-a-side", [striker, winger, sub])
    h = org["headers"]

    await client.post(f"/api/v1/matches/{match_id}/football/config", headers=h, json={"half_duration_minutes": 20})
    await client.post(f"/api/v1/matches/{match_id}/football/clock", headers=h, json={"action": "START"})
    events = [
        {"event_type": "GOAL", "team_side": "TEAM_A", "player_id": striker["id"], "secondary_player_id": winger["id"]},
        {"event_type": "PENALTY_GOAL", "team_side": "TEAM_A", "player_id": striker["id"]},
        {"event_type": "YELLOW_CARD", "team_side": "TEAM_A", "player_id": winger["id"]},
        {"event_type": "SUBSTITUTION", "team_side": "TEAM_A", "player_id": winger["id"], "secondary_player_id": sub["id"]},
    ]
    for e in events:
        res = await client.post(f"/api/v1/matches/{match_id}/football/events", headers=h, json=e)
        assert res.status_code in (200, 201), res.text
    res = await client.post(f"/api/v1/matches/{match_id}/football/clock", headers=h, json={"action": "FULL_TIME"})
    assert res.status_code == 200, res.text

    s = (await _stats(client, striker["id"]))["football"]
    assert s["goals"] == 2 and s["penalty_goals"] == 1
    assert s["goals_per_match"] == 2.0
    w = (await _stats(client, winger["id"]))["football"]
    assert w["assists"] == 1 and w["yellow_cards"] == 1 and w["goal_contributions"] == 1
    assert (await _stats(client, sub["id"]))["football"]["substitutions_in"] == 1

    history = (await client.get(f"/api/v1/users/{striker['id']}/matches")).json()
    assert history[0]["player_line"] == "2 goals"


# --- Pure aggregation helpers ---

def _row(**kw):
    base = dict(
        match_id=uuid.uuid4(), sport_slug="cricket", match_format="Box Cricket",
        match_date=datetime(2026, 5, 1, tzinfo=timezone.utc), batted=False, is_out=False,
        runs=0, balls_faced=0, fours=0, sixes=0, dots_faced=0, balls_bowled=0, runs_conceded=0,
        wickets=0, maidens=0, dots_bowled=0, wides=0, no_balls=0, catches=0, run_outs=0,
        stumpings=0, performance_rating=None,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def test_overs_use_cricket_notation():
    assert overs_from_balls(75) == 12.3
    assert overs_from_balls(6) == 1.0
    assert overs_from_balls(0) == 0


def test_highest_score_prefers_not_out_and_best_bowling_prefers_fewer_runs():
    rows = filter_rows([
        _row(batted=True, runs=40, is_out=True, wickets=3, runs_conceded=20, balls_bowled=12),
        _row(batted=True, runs=40, is_out=False, wickets=3, runs_conceded=15, balls_bowled=12),
    ])
    stats = summarize_cricket(rows)
    assert stats.highest_score == 40 and stats.highest_score_not_out is True
    assert stats.best_bowling == "3/15"
    assert stats.three_wicket_hauls == 2
    assert stats.thirties == 2


def test_period_filters():
    now = datetime(2026, 10, 1, tzinfo=timezone.utc)
    rows = [_row(match_date=datetime(2025, 12, 31, tzinfo=timezone.utc))] + [
        _row(match_date=datetime(2026, 1, d + 1)) for d in range(11)  # naive, as SQLite returns
    ]
    assert len(filter_rows(rows, period="year", now=now)) == 11
    last10 = filter_rows(rows, period="last10")
    assert len(last10) == 10
    assert last10[0].match_date.day == 11  # newest first


def test_match_line_for_an_all_rounder():
    line = match_line(_row(batted=True, runs=42, balls_faced=28, balls_bowled=18, wickets=2, runs_conceded=18, catches=1))
    assert line == "42* (28) · 2/18 (3 ov) · 1 ct"


# --- Performance rating ---

@pytest.mark.asyncio
async def test_each_player_is_rated_and_best_is_player_of_the_match(client: AsyncClient, cricket_side):
    p = cricket_side
    match_id = await _match(client, p["org"], "cricket", "Box Cricket", [p["s"], p["n"], p["a"], p["b"], p["t"]])
    await _play_two_over_innings(client, p, match_id)

    res = await client.get(f"/api/v1/matches/{match_id}/player-stats")
    assert res.status_code == 200
    body = res.json()
    ratings = {pl["user_id"]: pl["performance_rating"] for pl in body["players"]}

    # 11* off 4 balls in a 14-run match beats a maiden; the catch earns credit; a wicket
    # roughly pays for an over that went for twice the match rate
    assert body["player_of_the_match"]["user_id"] == p["n"]["id"]
    assert ratings[p["n"]["id"]] > ratings[p["a"]["id"]] > ratings[p["org"]["id"]] > ratings[p["b"]["id"]]
    assert ratings[p["org"]["id"]] > 5.0
    assert 4.5 <= ratings[p["b"]["id"]] <= 5.5
    assert ratings[p["s"]["id"]] < 3.0  # 8-ball duck
    assert ratings[p["t"]["id"]] is None  # walked in at the end, did nothing
    assert all(0 <= r <= 10 for r in ratings.values() if r is not None)

    # One rated match isn't enough for a career rating yet
    n = (await _stats(client, p["n"]["id"]))["cricket"]
    assert n["rating"] is None and n["rated_matches"] == 1
    assert n["recent_form"][0]["performance_rating"] == ratings[p["n"]["id"]]
    history = (await client.get(f"/api/v1/users/{p['n']['id']}/matches")).json()
    assert history[0]["performance_rating"] == ratings[p["n"]["id"]]


def test_career_rating_needs_three_matches_and_favours_recent_form():
    from app.modules.stats.rating import career_rating

    assert career_rating([_row(performance_rating=8.0), _row(performance_rating=6.0)]) == (None, 2)
    rating, count = career_rating([_row(performance_rating=9.0), _row(performance_rating=5.0), _row(performance_rating=5.0)])
    assert count == 3
    assert 6.33 < rating < 7.0  # above the plain average because the newest match was best
    # Unrated matches are skipped, not counted as zero
    assert career_rating([_row(), _row(performance_rating=7.0)] * 3) == (7.0, 3)


def test_football_rating_rewards_goals_and_skips_uninvolved_players():
    from app.modules.stats.rating import rate_football_match

    striker = _row(sport_slug="football", goals=2, assists=0, own_goals=0, yellow_cards=0, red_cards=0)
    winger = _row(sport_slug="football", goals=0, assists=1, own_goals=0, yellow_cards=1, red_cards=0)
    quiet = _row(sport_slug="football", goals=0, assists=0, own_goals=0, yellow_cards=0, red_cards=0)
    rate_football_match([striker, winger, quiet])
    assert striker.performance_rating == 9.0
    assert winger.performance_rating == 6.5
    assert quiet.performance_rating is None
