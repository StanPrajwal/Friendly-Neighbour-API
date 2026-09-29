import pytest
import uuid
from httpx import AsyncClient


async def create_user(client: AsyncClient, email: str, name: str) -> tuple[dict, str]:
    reg_resp = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "Password123!",
            "full_name": name,
        },
    )
    assert reg_resp.status_code == 201
    data = reg_resp.json()
    token = data["access_token"]
    user_data = (await client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"})).json()
    return user_data, token


@pytest.fixture
async def cricket_match_setup(client: AsyncClient):
    # Create Organizer / Captain
    organizer, org_token = await create_user(client, "organizer@cricket.com", "Match Organizer")
    org_headers = {"Authorization": f"Bearer {org_token}"}

    # Create Players
    striker, _ = await create_user(client, "striker@cricket.com", "Opening Striker")
    non_striker, _ = await create_user(client, "nonstriker@cricket.com", "Opening NonStriker")
    bowler, _ = await create_user(client, "bowler@cricket.com", "Strike Bowler")
    batsman3, _ = await create_user(client, "batsman3@cricket.com", "Number Three")
    bowler2, _ = await create_user(client, "bowler2@cricket.com", "Second Bowler")

    # Get cricket sport
    sports = (await client.get("/api/v1/sports")).json()
    cricket = next(s for s in sports if s["slug"] == "cricket")

    # Create match
    match_resp = await client.post(
        "/api/v1/matches",
        headers=org_headers,
        json={
            "title": "Championship 5-Over Cricket Clash",
            "sport_id": cricket["id"],
            "match_type": "OPEN_COMMUNITY",
            "match_format": "5 Overs",
            "team_size": 4,
            "total_slots": 8,
            "venue_name": "Kanteerava Cricket Pitch",
            "city": "Bengaluru",
            "scheduled_start_time": "2026-10-20T10:00:00Z",
        },
    )
    assert match_resp.status_code == 201
    match_data = match_resp.json()

    return {
        "match": match_data,
        "org_headers": org_headers,
        "organizer": organizer,
        "striker": striker,
        "non_striker": non_striker,
        "bowler": bowler,
        "batsman3": batsman3,
        "bowler2": bowler2,
    }


@pytest.mark.asyncio
async def test_cricket_config_and_initialization(client: AsyncClient, cricket_match_setup):
    data = cricket_match_setup
    match_id = data["match"]["id"]
    org_headers = data["org_headers"]

    # Configure match: 5 overs, 3 wickets per innings
    config_resp = await client.post(
        f"/api/v1/matches/{match_id}/cricket/config",
        headers=org_headers,
        json={
            "overs_per_innings": 5,
            "wickets_per_innings": 3,
            "total_innings": 2,
            "toss_decision": "BAT",
            "opening_striker_id": data["striker"]["id"],
            "opening_non_striker_id": data["non_striker"]["id"],
            "opening_bowler_id": data["bowler"]["id"],
        },
    )
    assert config_resp.status_code == 200
    live = config_resp.json()
    assert live["total_runs"] == 0
    assert live["total_wickets"] == 0
    assert live["overs_completed"] == "0.0"
    assert live["max_overs"] == 5
    assert live["max_wickets"] == 3
    assert live["striker"]["user_id"] == data["striker"]["id"]
    assert live["non_striker"]["user_id"] == data["non_striker"]["id"]
    assert live["current_bowler"]["user_id"] == data["bowler"]["id"]


@pytest.mark.asyncio
async def test_deliveries_runs_and_strike_rotation(client: AsyncClient, cricket_match_setup):
    data = cricket_match_setup
    match_id = data["match"]["id"]
    org_headers = data["org_headers"]

    # Configure
    await client.post(
        f"/api/v1/matches/{match_id}/cricket/config",
        headers=org_headers,
        json={
            "overs_per_innings": 2,
            "wickets_per_innings": 3,
            "total_innings": 2,
            "opening_striker_id": data["striker"]["id"],
            "opening_non_striker_id": data["non_striker"]["id"],
            "opening_bowler_id": data["bowler"]["id"],
        },
    )

    # Ball 1: Dot ball (0 runs off bat)
    b1 = await client.post(
        f"/api/v1/matches/{match_id}/cricket/ball",
        headers=org_headers,
        json={"runs_off_bat": 0},
    )
    assert b1.status_code == 201
    live1 = b1.json()
    assert live1["total_runs"] == 0
    assert live1["overs_completed"] == "0.1"
    assert live1["striker"]["user_id"] == data["striker"]["id"]  # Same striker

    # Ball 2: 1 run off bat -> strike rotates!
    b2 = await client.post(
        f"/api/v1/matches/{match_id}/cricket/ball",
        headers=org_headers,
        json={"runs_off_bat": 1},
    )
    live2 = b2.json()
    assert live2["total_runs"] == 1
    assert live2["overs_completed"] == "0.2"
    assert live2["striker"]["user_id"] == data["non_striker"]["id"]  # Rotated to non-striker!

    # Ball 3: 4 runs (boundary) -> even runs, no rotation
    b3 = await client.post(
        f"/api/v1/matches/{match_id}/cricket/ball",
        headers=org_headers,
        json={"runs_off_bat": 4},
    )
    live3 = b3.json()
    assert live3["total_runs"] == 5
    assert live3["overs_completed"] == "0.3"
    assert live3["striker"]["user_id"] == data["non_striker"]["id"]

    # Ball 4: 2 runs -> no rotation
    b4 = await client.post(
        f"/api/v1/matches/{match_id}/cricket/ball",
        headers=org_headers,
        json={"runs_off_bat": 2},
    )
    live4 = b4.json()
    assert live4["total_runs"] == 7
    assert live4["overs_completed"] == "0.4"
    assert live4["striker"]["user_id"] == data["non_striker"]["id"]

    # Ball 5: 3 runs -> odd runs, rotates strike back to original striker
    b5 = await client.post(
        f"/api/v1/matches/{match_id}/cricket/ball",
        headers=org_headers,
        json={"runs_off_bat": 3},
    )
    live5 = b5.json()
    assert live5["total_runs"] == 10
    assert live5["overs_completed"] == "0.5"
    assert live5["striker"]["user_id"] == data["striker"]["id"]

    # Ball 6: 1 run off bat -> rotation on run (to non-striker) AND over completed (swaps ends again back to striker!)
    b6 = await client.post(
        f"/api/v1/matches/{match_id}/cricket/ball",
        headers=org_headers,
        json={"runs_off_bat": 1, "next_bowler_id": data["bowler2"]["id"]},
    )
    live6 = b6.json()
    assert live6["total_runs"] == 11
    assert live6["overs_completed"] == "1.0"
    assert live6["current_bowler"]["user_id"] == data["bowler2"]["id"]
    assert len(live6["recent_deliveries"]) == 6


@pytest.mark.asyncio
async def test_extras_wides_and_noball(client: AsyncClient, cricket_match_setup):
    data = cricket_match_setup
    match_id = data["match"]["id"]
    org_headers = data["org_headers"]

    await client.post(
        f"/api/v1/matches/{match_id}/cricket/config",
        headers=org_headers,
        json={
            "overs_per_innings": 5,
            "wickets_per_innings": 10,
            "total_innings": 2,
            "opening_striker_id": data["striker"]["id"],
            "opening_non_striker_id": data["non_striker"]["id"],
            "opening_bowler_id": data["bowler"]["id"],
        },
    )

    # Delivery 1: Wide ball (1 run penalty)
    # DOES NOT advance legal deliveries (overs_completed remains 0.0)
    w1 = await client.post(
        f"/api/v1/matches/{match_id}/cricket/ball",
        headers=org_headers,
        json={"runs_off_bat": 0, "extras_type": "WIDE", "extras_runs": 1},
    )
    live_w = w1.json()
    assert live_w["total_runs"] == 1
    assert live_w["overs_completed"] == "0.0"
    assert live_w["legal_balls_bowled"] == 0

    # Delivery 2: No Ball with 4 runs off bat (1 extra + 4 bat = 5 runs)
    # DOES NOT advance legal deliveries (overs_completed remains 0.0)
    nb1 = await client.post(
        f"/api/v1/matches/{match_id}/cricket/ball",
        headers=org_headers,
        json={"runs_off_bat": 4, "extras_type": "NO_BALL", "extras_runs": 1},
    )
    live_nb = nb1.json()
    assert live_nb["total_runs"] == 6  # 1 (wide) + 5 (no-ball + 4)
    assert live_nb["overs_completed"] == "0.0"
    assert live_nb["legal_balls_bowled"] == 0

    # Delivery 3: Legal dot ball
    d1 = await client.post(
        f"/api/v1/matches/{match_id}/cricket/ball",
        headers=org_headers,
        json={"runs_off_bat": 0},
    )
    assert d1.json()["overs_completed"] == "0.1"
    assert d1.json()["total_runs"] == 6


@pytest.mark.asyncio
async def test_wicket_and_incoming_batsman(client: AsyncClient, cricket_match_setup):
    data = cricket_match_setup
    match_id = data["match"]["id"]
    org_headers = data["org_headers"]

    await client.post(
        f"/api/v1/matches/{match_id}/cricket/config",
        headers=org_headers,
        json={
            "overs_per_innings": 5,
            "wickets_per_innings": 3,
            "total_innings": 2,
            "opening_striker_id": data["striker"]["id"],
            "opening_non_striker_id": data["non_striker"]["id"],
            "opening_bowler_id": data["bowler"]["id"],
        },
    )

    # Striker is Bowled out! Number Three batsman enters.
    w_resp = await client.post(
        f"/api/v1/matches/{match_id}/cricket/ball",
        headers=org_headers,
        json={
            "runs_off_bat": 0,
            "is_wicket": True,
            "dismissal_type": "BOWLED",
            "dismissed_player_id": data["striker"]["id"],
            "incoming_batsman_id": data["batsman3"]["id"],
        },
    )
    assert w_resp.status_code == 201
    live = w_resp.json()
    assert live["total_wickets"] == 1
    assert live["overs_completed"] == "0.1"
    assert live["striker"]["user_id"] == data["batsman3"]["id"]  # Number three is now at crease!


@pytest.mark.asyncio
async def test_undo_last_delivery_flow(client: AsyncClient, cricket_match_setup):
    data = cricket_match_setup
    match_id = data["match"]["id"]
    org_headers = data["org_headers"]

    await client.post(
        f"/api/v1/matches/{match_id}/cricket/config",
        headers=org_headers,
        json={
            "overs_per_innings": 5,
            "wickets_per_innings": 3,
            "total_innings": 2,
            "opening_striker_id": data["striker"]["id"],
            "opening_non_striker_id": data["non_striker"]["id"],
            "opening_bowler_id": data["bowler"]["id"],
        },
    )

    # Ball 1: 6 runs
    await client.post(
        f"/api/v1/matches/{match_id}/cricket/ball",
        headers=org_headers,
        json={"runs_off_bat": 6},
    )
    live_before = (await client.get(f"/api/v1/matches/{match_id}/cricket/live")).json()
    assert live_before["total_runs"] == 6
    assert live_before["overs_completed"] == "0.1"

    # Undo ball 1
    undo_resp = await client.post(
        f"/api/v1/matches/{match_id}/cricket/undo",
        headers=org_headers,
    )
    assert undo_resp.status_code == 200
    live_after = undo_resp.json()
    assert live_after["total_runs"] == 0
    assert live_after["overs_completed"] == "0.0"
    assert live_after["legal_balls_bowled"] == 0
    assert len(live_after["recent_deliveries"]) == 0


@pytest.mark.asyncio
async def test_full_scorecard_and_innings_transition(client: AsyncClient, cricket_match_setup):
    data = cricket_match_setup
    match_id = data["match"]["id"]
    org_headers = data["org_headers"]

    # 1-over match with 2 wickets max
    await client.post(
        f"/api/v1/matches/{match_id}/cricket/config",
        headers=org_headers,
        json={
            "overs_per_innings": 1,
            "wickets_per_innings": 2,
            "total_innings": 2,
            "opening_striker_id": data["striker"]["id"],
            "opening_non_striker_id": data["non_striker"]["id"],
            "opening_bowler_id": data["bowler"]["id"],
        },
    )

    # Deliveries for 1st innings: 6 legal balls
    # Total = 1 + 2 + 0 + 4 + 6 + 1 = 14 runs
    runs_seq = [1, 2, 0, 4, 6, 1]
    for r in runs_seq:
        await client.post(
            f"/api/v1/matches/{match_id}/cricket/ball",
            headers=org_headers,
            json={"runs_off_bat": r},
        )

    # Innings 1 is completed with 14 runs!
    live_inn1 = (await client.get(f"/api/v1/matches/{match_id}/cricket/live")).json()
    assert live_inn1["is_innings_completed"] is True
    assert live_inn1["total_runs"] == 14

    # Fetch full scorecard
    scorecard_resp = await client.get(f"/api/v1/matches/{match_id}/cricket/scorecard")
    assert scorecard_resp.status_code == 200
    card = scorecard_resp.json()
    assert len(card["innings"]) >= 1
    inn1_card = card["innings"][0]
    assert inn1_card["total_runs"] == 14
    assert inn1_card["total_wickets"] == 0
    assert len(inn1_card["batting"]) >= 2
    assert len(inn1_card["bowling"]) >= 1
