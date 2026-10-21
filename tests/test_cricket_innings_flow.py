import pytest
from httpx import AsyncClient

from tests.test_cricket_scoring import create_user, cricket_match_setup  # noqa: F401 (fixture re-export)


async def configure(client: AsyncClient, data: dict, **overrides) -> dict:
    payload = {
        "overs_per_innings": 5,
        "wickets_per_innings": 3,
        "total_innings": 2,
        "opening_striker_id": data["striker"]["id"],
        "opening_non_striker_id": data["non_striker"]["id"],
        "opening_bowler_id": data["bowler"]["id"],
    }
    payload.update(overrides)
    res = await client.post(
        f"/api/v1/matches/{data['match']['id']}/cricket/config",
        headers=data["org_headers"],
        json=payload,
    )
    assert res.status_code == 200, res.text
    return res.json()


async def bowl(client: AsyncClient, data: dict, **ball) -> dict:
    res = await client.post(
        f"/api/v1/matches/{data['match']['id']}/cricket/ball",
        headers=data["org_headers"],
        json=ball,
    )
    assert res.status_code == 201, res.text
    return res.json()


@pytest.mark.asyncio
async def test_strike_rotation_on_extras_ignores_penalty_run(client: AsyncClient, cricket_match_setup):
    data = cricket_match_setup
    await configure(client, data)
    striker, non_striker = data["striker"]["id"], data["non_striker"]["id"]

    # Plain wide: only the penalty run, nobody ran -> no swap
    live = await bowl(client, data, extras_type="WIDE", extras_runs=1)
    assert live["striker"]["user_id"] == striker

    # No-ball hit for four: 4 off the bat + 1 penalty -> boundary, no swap
    live = await bowl(client, data, runs_off_bat=4, extras_type="NO_BALL", extras_runs=1)
    assert live["striker"]["user_id"] == striker
    assert live["total_runs"] == 6

    # No-ball with a single taken: 1 run + 1 penalty -> batsmen crossed, swap
    live = await bowl(client, data, runs_off_bat=1, extras_type="NO_BALL", extras_runs=1)
    assert live["striker"]["user_id"] == non_striker

    # Wide where the batsmen ran one (1 penalty + 1 run) -> swap back
    live = await bowl(client, data, extras_type="WIDE", extras_runs=2)
    assert live["striker"]["user_id"] == striker

    # Single bye -> swap; two leg-byes -> no swap
    live = await bowl(client, data, extras_type="BYE", extras_runs=1)
    assert live["striker"]["user_id"] == non_striker
    live = await bowl(client, data, extras_type="LEG_BYE", extras_runs=2)
    assert live["striker"]["user_id"] == non_striker

    assert live["total_runs"] == 6 + 2 + 2 + 1 + 2
    assert live["legal_balls_bowled"] == 2


@pytest.mark.asyncio
async def test_strike_rotation_respects_configured_wide_penalty(client: AsyncClient, cricket_match_setup):
    data = cricket_match_setup
    await configure(client, data, wide_penalty_runs=2)

    # 2-run wide penalty, nobody ran -> no swap
    live = await bowl(client, data, extras_type="WIDE", extras_runs=2)
    assert live["striker"]["user_id"] == data["striker"]["id"]

    # 2 penalty + 1 run -> swap
    live = await bowl(client, data, extras_type="WIDE", extras_runs=3)
    assert live["striker"]["user_id"] == data["non_striker"]["id"]


@pytest.mark.asyncio
async def test_scoreboard_reports_configuration_state(client: AsyncClient, cricket_match_setup):
    data = cricket_match_setup
    match_id = data["match"]["id"]

    before = (await client.get(f"/api/v1/matches/{match_id}/cricket/live")).json()
    assert before["is_configured"] is False

    after = await configure(client, data)
    assert after["is_configured"] is True


@pytest.mark.asyncio
async def test_change_bowler_after_over(client: AsyncClient, cricket_match_setup):
    data = cricket_match_setup
    match_id = data["match"]["id"]
    bowler_url = f"/api/v1/matches/{match_id}/cricket/bowler"
    await configure(client, data)

    for _ in range(5):
        live = await bowl(client, data, runs_off_bat=0)
        assert live["awaiting_next_bowler"] is False
    live = await bowl(client, data, runs_off_bat=0)
    assert live["overs_completed"] == "1.0"
    assert live["awaiting_next_bowler"] is True

    # A batsman at the crease cannot be made the bowler
    bad = await client.put(bowler_url, headers=data["org_headers"], json={"bowler_id": live["striker"]["user_id"]})
    assert bad.status_code == 400
    assert bad.json()["error"]["code"] == "INVALID_BOWLER"

    res = await client.put(bowler_url, headers=data["org_headers"], json={"bowler_id": data["bowler2"]["id"]})
    assert res.status_code == 200
    live = res.json()
    assert live["current_bowler"]["user_id"] == data["bowler2"]["id"]
    assert live["awaiting_next_bowler"] is False

    # Bowler changes are restricted to scorekeepers
    _, outsider_token = await create_user(client, "outsider@cricket.com", "Outsider")
    forbidden = await client.put(
        bowler_url,
        headers={"Authorization": f"Bearer {outsider_token}"},
        json={"bowler_id": data["bowler"]["id"]},
    )
    assert forbidden.status_code == 403


@pytest.mark.asyncio
async def test_second_innings_start_chase_and_result(client: AsyncClient, cricket_match_setup):
    data = cricket_match_setup
    match_id = data["match"]["id"]
    headers = data["org_headers"]
    innings_url = f"/api/v1/matches/{match_id}/cricket/innings"
    await configure(client, data, overs_per_innings=1, wickets_per_innings=2)

    chasers = {
        "striker_id": data["batsman3"]["id"],
        "non_striker_id": data["bowler2"]["id"],
        "bowler_id": data["striker"]["id"],
    }

    # Cannot start innings 2 while innings 1 is still in progress
    early = await client.post(innings_url, headers=headers, json=chasers)
    assert early.status_code == 400
    assert early.json()["error"]["code"] == "INNINGS_IN_PROGRESS"

    # Innings 1: 14 runs off the over, with no extra fields on the last ball
    for r in [1, 2, 0, 4, 6, 1]:
        live = await bowl(client, data, runs_off_bat=r)
    assert live["is_innings_completed"] is True
    assert live["awaiting_next_innings"] is True
    assert live["is_match_completed"] is False

    # Scoring is blocked until the next innings is started
    blocked = await client.post(f"/api/v1/matches/{match_id}/cricket/ball", headers=headers, json={"runs_off_bat": 1})
    assert blocked.status_code == 400

    # Openers must be different players
    same = await client.post(innings_url, headers=headers, json={**chasers, "non_striker_id": chasers["striker_id"]})
    assert same.status_code == 400
    assert same.json()["error"]["code"] == "INVALID_OPENERS"

    started = await client.post(innings_url, headers=headers, json=chasers)
    assert started.status_code == 201, started.text
    live = started.json()
    assert live["innings_number"] == 2
    assert live["target_runs"] == 15
    assert live["total_runs"] == 0
    assert live["striker"]["user_id"] == chasers["striker_id"]
    assert live["non_striker"]["user_id"] == chasers["non_striker_id"]
    assert live["current_bowler"]["user_id"] == chasers["bowler_id"]
    assert live["awaiting_next_innings"] is False

    # Starting it twice is rejected
    again = await client.post(innings_url, headers=headers, json=chasers)
    assert again.status_code == 400

    # Chase it down: 6 + 6 + 4 = 16 >= 15
    for r in [6, 6, 4]:
        live = await bowl(client, data, runs_off_bat=r)
    assert live["is_match_completed"] is True
    assert live["awaiting_next_innings"] is False
    assert "won by" in live["match_result"]

    finished = await client.post(innings_url, headers=headers, json=chasers)
    assert finished.status_code == 400
    assert finished.json()["error"]["code"] == "MATCH_COMPLETED"

    card = (await client.get(f"/api/v1/matches/{match_id}/cricket/scorecard")).json()
    assert [inn["total_runs"] for inn in card["innings"]] == [14, 16]


@pytest.mark.asyncio
async def test_single_innings_match_completes_without_next_innings(client: AsyncClient, cricket_match_setup):
    data = cricket_match_setup
    await configure(client, data, overs_per_innings=1, total_innings=1)

    for _ in range(6):
        live = await bowl(client, data, runs_off_bat=1)
    assert live["is_match_completed"] is True
    assert live["awaiting_next_innings"] is False


@pytest.mark.asyncio
async def test_more_than_two_innings_rejected(client: AsyncClient, cricket_match_setup):
    data = cricket_match_setup
    res = await client.post(
        f"/api/v1/matches/{data['match']['id']}/cricket/config",
        headers=data["org_headers"],
        json={
            "total_innings": 4,
            "opening_striker_id": data["striker"]["id"],
            "opening_non_striker_id": data["non_striker"]["id"],
            "opening_bowler_id": data["bowler"]["id"],
        },
    )
    assert res.status_code == 422
