import uuid

import pytest
from httpx import AsyncClient

from tests.test_cricket_innings_flow import bowl, configure
from tests.test_cricket_scoring import create_user, cricket_match_setup  # noqa: F401 (fixture re-export)


async def ball_error(client: AsyncClient, data: dict, **ball) -> dict:
    res = await client.post(
        f"/api/v1/matches/{data['match']['id']}/cricket/ball",
        headers=data["org_headers"],
        json=ball,
    )
    assert res.status_code == 400, res.text
    return res.json()["error"]


@pytest.mark.asyncio
async def test_scoreboard_exposes_configured_penalties(client: AsyncClient, cricket_match_setup):
    live = await configure(client, cricket_match_setup, wide_penalty_runs=2, no_ball_penalty_runs=3)
    assert live["wide_penalty_runs"] == 2
    assert live["no_ball_penalty_runs"] == 3


@pytest.mark.asyncio
async def test_extras_below_configured_penalty_rejected(client: AsyncClient, cricket_match_setup):
    data = cricket_match_setup
    await configure(client, data, wide_penalty_runs=2)

    err = await ball_error(client, data, extras_type="WIDE", extras_runs=1)
    assert err["code"] == "INVALID_EXTRAS"
    err = await ball_error(client, data, extras_type="NO_BALL", extras_runs=0)
    assert err["code"] == "INVALID_EXTRAS"

    live = await bowl(client, data, extras_type="WIDE", extras_runs=2)
    assert live["total_runs"] == 2


@pytest.mark.asyncio
async def test_bowler_not_charged_for_byes_and_leg_byes(client: AsyncClient, cricket_match_setup):
    data = cricket_match_setup
    await configure(client, data)

    await bowl(client, data, extras_type="BYE", extras_runs=2)
    await bowl(client, data, extras_type="LEG_BYE", extras_runs=1)
    await bowl(client, data, runs_off_bat=4)
    live = await bowl(client, data, extras_type="WIDE", extras_runs=1)

    assert live["total_runs"] == 8
    # 4 off the bat + 1 wide; the 3 byes/leg-byes are not the bowler's fault
    assert live["current_bowler"]["runs_conceded"] == 5
    assert live["current_bowler"]["economy"] == 10.0  # 5 runs off 3 legal balls

    card = (await client.get(f"/api/v1/matches/{data['match']['id']}/cricket/scorecard")).json()
    bowling = card["innings"][0]["bowling"][0]
    assert bowling["runs"] == 5
    assert card["innings"][0]["extras"]["byes"] == 2
    assert card["innings"][0]["extras"]["leg_byes"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "extras_type, extras_runs, dismissal",
    [
        ("NO_BALL", 1, "BOWLED"),
        ("NO_BALL", 1, "CAUGHT"),
        ("NO_BALL", 1, "LBW"),
        ("NO_BALL", 1, "STUMPED"),
        ("WIDE", 1, "BOWLED"),
        ("WIDE", 1, "CAUGHT"),
        ("WIDE", 1, "LBW"),
        ("BYE", 1, "CAUGHT"),
        ("LEG_BYE", 1, "LBW"),
    ],
)
async def test_impossible_dismissals_rejected(client: AsyncClient, cricket_match_setup, extras_type, extras_runs, dismissal):
    data = cricket_match_setup
    await configure(client, data)

    err = await ball_error(
        client,
        data,
        extras_type=extras_type,
        extras_runs=extras_runs,
        is_wicket=True,
        dismissal_type=dismissal,
        incoming_batsman_id=data["batsman3"]["id"],
    )
    assert err["code"] == "INVALID_DISMISSAL"


@pytest.mark.asyncio
async def test_possible_dismissals_off_extras_accepted(client: AsyncClient, cricket_match_setup):
    data = cricket_match_setup
    await configure(client, data, wickets_per_innings=5)

    live = await bowl(
        client,
        data,
        extras_type="WIDE",
        extras_runs=1,
        is_wicket=True,
        dismissal_type="STUMPED",
        incoming_batsman_id=data["batsman3"]["id"],
    )
    assert live["total_wickets"] == 1
    # Stumped off a wide is the bowler's wicket
    assert live["current_bowler"]["wickets"] == 1

    live = await bowl(
        client,
        data,
        runs_off_bat=1,
        extras_type="NO_BALL",
        extras_runs=1,
        is_wicket=True,
        dismissal_type="RUN_OUT",
        dismissed_player_id=data["non_striker"]["id"],
        incoming_batsman_id=data["organizer"]["id"],
    )
    assert live["total_wickets"] == 2
    # Run outs are not credited to the bowler
    assert live["current_bowler"]["wickets"] == 1

    card = (await client.get(f"/api/v1/matches/{data['match']['id']}/cricket/scorecard")).json()
    dismissals = {b["name"]: b["dismissal"] for b in card["innings"][0]["batting"]}
    assert dismissals["Opening Striker"] == "stumped b Strike Bowler"
    assert dismissals["Opening NonStriker"] == "run out"


@pytest.mark.asyncio
async def test_retired_hurt_is_not_a_wicket(client: AsyncClient, cricket_match_setup):
    data = cricket_match_setup
    match_id = data["match"]["id"]
    # With 1 wicket per innings, counting retired hurt as a wicket would end the innings
    await configure(client, data, wickets_per_innings=1)

    live = await bowl(
        client,
        data,
        is_wicket=True,
        dismissal_type="RETIRED_HURT",
        incoming_batsman_id=data["batsman3"]["id"],
    )
    assert live["total_wickets"] == 0
    assert live["is_innings_completed"] is False
    assert live["striker"]["user_id"] == data["batsman3"]["id"]
    assert live["current_bowler"]["wickets"] == 0

    card = (await client.get(f"/api/v1/matches/{match_id}/cricket/scorecard")).json()
    dismissals = {b["name"]: b["dismissal"] for b in card["innings"][0]["batting"]}
    assert dismissals["Opening Striker"] == "retired hurt"

    # Undo recomputes totals the same way
    await bowl(client, data, runs_off_bat=0)
    undo = await client.post(f"/api/v1/matches/{match_id}/cricket/undo", headers=data["org_headers"])
    assert undo.status_code == 200
    assert undo.json()["total_wickets"] == 0


async def create_team(client: AsyncClient, token: str, name: str, sport_id: str) -> dict:
    res = await client.post(
        "/api/v1/teams",
        headers={"Authorization": f"Bearer {token}"},
        json={"name": name, "sport_id": sport_id, "city": "Bengaluru"},
    )
    assert res.status_code == 201, res.text
    return res.json()


@pytest.fixture
async def team_match(client: AsyncClient):
    host_captain, host_token = await create_user(client, "host.cap@cricket.com", "Host Captain")
    away_captain, away_token = await create_user(client, "away.cap@cricket.com", "Away Captain")
    players = [await create_user(client, f"p{i}@cricket.com", f"Player {i}") for i in range(4)]

    sports = (await client.get("/api/v1/sports")).json()
    cricket = next(s for s in sports if s["slug"] == "cricket")
    host_team = await create_team(client, host_token, "Indiranagar Strikers", cricket["id"])
    away_team = await create_team(client, away_token, "Koramangala Kings", cricket["id"])

    headers = {"Authorization": f"Bearer {host_token}"}
    match = (
        await client.post(
            "/api/v1/matches",
            headers=headers,
            json={
                "title": "Strikers vs Kings",
                "sport_id": cricket["id"],
                "match_type": "LOOKING_FOR_OPPONENT",
                "match_format": "1 Over",
                "team_size": 3,
                "total_slots": 6,
                "venue_name": "Kanteerava",
                "city": "Bengaluru",
                "scheduled_start_time": "2026-10-20T10:00:00Z",
                "host_team_id": host_team["id"],
                "opposing_team_id": away_team["id"],
            },
        )
    ).json()
    return {
        "match": match,
        "org_headers": headers,
        "host_team": host_team,
        "away_team": away_team,
        "host_captain": host_captain,
        "away_captain": away_captain,
        "players": [p for p, _ in players],
    }


@pytest.mark.asyncio
async def test_result_names_the_side_that_batted_first_by_toss(client: AsyncClient, team_match):
    data = team_match
    match_id = data["match"]["id"]
    headers = data["org_headers"]
    p = data["players"]

    # Away side wins the toss and bats first
    cfg = await client.post(
        f"/api/v1/matches/{match_id}/cricket/config",
        headers=headers,
        json={
            "overs_per_innings": 1,
            "wickets_per_innings": 2,
            "toss_winner_team_id": data["away_team"]["id"],
            "toss_decision": "BAT",
            "opening_striker_id": data["away_captain"]["id"],
            "opening_non_striker_id": p[0]["id"],
            "opening_bowler_id": data["host_captain"]["id"],
        },
    )
    assert cfg.status_code == 200, cfg.text
    live = cfg.json()
    assert live["batting_team_name"] == "Koramangala Kings"
    assert live["bowling_team_name"] == "Indiranagar Strikers"

    for _ in range(6):
        live = await bowl(client, data, runs_off_bat=2)  # Kings make 12

    started = await client.post(
        f"/api/v1/matches/{match_id}/cricket/innings",
        headers=headers,
        json={"striker_id": data["host_captain"]["id"], "non_striker_id": p[1]["id"], "bowler_id": data["away_captain"]["id"]},
    )
    live = started.json()
    assert live["batting_team_name"] == "Indiranagar Strikers"
    assert live["bowling_team_name"] == "Koramangala Kings"

    for _ in range(6):
        live = await bowl(client, data, runs_off_bat=1)  # Strikers make 6

    assert live["is_match_completed"] is True
    # Before the fix the host team was always assumed to bat first and was named the winner
    assert live["match_result"] == "Koramangala Kings won by 6 runs"

    card = (await client.get(f"/api/v1/matches/{match_id}/cricket/scorecard")).json()
    assert [i["batting_team_name"] for i in card["innings"]] == ["Koramangala Kings", "Indiranagar Strikers"]


@pytest.mark.asyncio
async def test_chasing_side_named_when_it_wins(client: AsyncClient, team_match):
    data = team_match
    match_id = data["match"]["id"]
    headers = data["org_headers"]
    p = data["players"]

    # Host side wins the toss and bowls, so the away side bats first
    await client.post(
        f"/api/v1/matches/{match_id}/cricket/config",
        headers=headers,
        json={
            "overs_per_innings": 1,
            "wickets_per_innings": 2,
            "toss_winner_team_id": data["host_team"]["id"],
            "toss_decision": "BOWL",
            "opening_striker_id": data["away_captain"]["id"],
            "opening_non_striker_id": p[0]["id"],
            "opening_bowler_id": data["host_captain"]["id"],
        },
    )
    for _ in range(6):
        await bowl(client, data, runs_off_bat=0)  # Kings make 0

    await client.post(
        f"/api/v1/matches/{match_id}/cricket/innings",
        headers=headers,
        json={"striker_id": data["host_captain"]["id"], "non_striker_id": p[1]["id"], "bowler_id": data["away_captain"]["id"]},
    )
    live = await bowl(client, data, runs_off_bat=1)

    assert live["match_result"] == "Indiranagar Strikers won by 2 wickets"


@pytest.mark.asyncio
async def test_toss_winner_must_be_a_match_team(client: AsyncClient, team_match):
    data = team_match
    res = await client.post(
        f"/api/v1/matches/{data['match']['id']}/cricket/config",
        headers=data["org_headers"],
        json={
            "toss_winner_team_id": str(uuid.uuid4()),
            "toss_decision": "BAT",
            "opening_striker_id": data["away_captain"]["id"],
            "opening_non_striker_id": data["players"][0]["id"],
            "opening_bowler_id": data["host_captain"]["id"],
        },
    )
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "INVALID_TEAM"
