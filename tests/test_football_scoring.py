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
async def football_match_setup(client: AsyncClient):
    organizer, org_token = await create_user(client, "org_fb@football.com", "Football Organizer")
    org_headers = {"Authorization": f"Bearer {org_token}"}

    player1, _ = await create_user(client, "player1@football.com", "Striker One")
    player2, _ = await create_user(client, "player2@football.com", "Defender Two")
    sub1, _ = await create_user(client, "sub1@football.com", "Sub Player")

    sports = (await client.get("/api/v1/sports")).json()
    football = next(s for s in sports if s["slug"] == "football")

    match_resp = await client.post(
        "/api/v1/matches",
        headers=org_headers,
        json={
            "title": "Community 7v7 Football League",
            "sport_id": football["id"],
            "match_type": "OPEN_COMMUNITY",
            "match_format": "7-a-side",
            "team_size": 7,
            "total_slots": 14,
            "venue_name": "Turf Park Bengaluru",
            "city": "Bengaluru",
            "scheduled_start_time": "2026-10-25T16:00:00Z",
        },
    )
    assert match_resp.status_code == 201
    match_data = match_resp.json()

    return {
        "match": match_data,
        "org_headers": org_headers,
        "organizer": organizer,
        "player1": player1,
        "player2": player2,
        "sub1": sub1,
    }


@pytest.mark.asyncio
async def test_football_match_config(client: AsyncClient, football_match_setup):
    match = football_match_setup["match"]
    headers = football_match_setup["org_headers"]

    # Before configuration the scoreboard says so, so the UI can offer setup
    before = (await client.get(f"/api/v1/matches/{match['id']}/football/live")).json()
    assert before["is_configured"] is False

    config_resp = await client.post(
        f"/api/v1/matches/{match['id']}/football/config",
        headers=headers,
        json={
            "half_duration_minutes": 25,
            "halves_count": 2,
            "extra_time_enabled": True,
            "extra_time_half_minutes": 5,
            "penalty_shootout_enabled": True,
            "max_substitutions": 3,
            "team_a_name": "Red Devils",
            "team_b_name": "Blue Warriors",
        },
    )
    assert config_resp.status_code == 200
    data = config_resp.json()
    assert data["team_a_name"] == "Red Devils"
    assert data["team_b_name"] == "Blue Warriors"
    assert data["team_a_score"] == 0
    assert data["team_b_score"] == 0
    assert data["clock"]["period"] == "PRE_MATCH"
    assert data["clock"]["status"] == "STOPPED"
    assert data["is_configured"] is True


@pytest.mark.asyncio
async def test_football_clock_lifecycle(client: AsyncClient, football_match_setup):
    match = football_match_setup["match"]
    headers = football_match_setup["org_headers"]

    # Initialize config
    await client.post(
        f"/api/v1/matches/{match['id']}/football/config",
        headers=headers,
        json={"half_duration_minutes": 45},
    )

    # 1. Start Clock
    resp = await client.post(
        f"/api/v1/matches/{match['id']}/football/clock",
        headers=headers,
        json={"action": "START"},
    )
    assert resp.status_code == 200
    assert resp.json()["clock"]["status"] == "RUNNING"
    assert resp.json()["clock"]["period"] == "FIRST_HALF"

    # 2. Pause Clock
    resp = await client.post(
        f"/api/v1/matches/{match['id']}/football/clock",
        headers=headers,
        json={"action": "PAUSE"},
    )
    assert resp.status_code == 200
    assert resp.json()["clock"]["status"] == "PAUSED"

    # 3. Adjust Time (10 minutes)
    resp = await client.post(
        f"/api/v1/matches/{match['id']}/football/clock",
        headers=headers,
        json={"action": "ADJUST_TIME", "adjust_minute": 10},
    )
    assert resp.status_code == 200
    assert resp.json()["clock"]["current_seconds"] == 600

    # 4. Resume Clock
    resp = await client.post(
        f"/api/v1/matches/{match['id']}/football/clock",
        headers=headers,
        json={"action": "RESUME"},
    )
    assert resp.status_code == 200
    assert resp.json()["clock"]["status"] == "RUNNING"

    # 5. Half-Time (END_PERIOD)
    resp = await client.post(
        f"/api/v1/matches/{match['id']}/football/clock",
        headers=headers,
        json={"action": "END_PERIOD"},
    )
    assert resp.status_code == 200
    assert resp.json()["clock"]["status"] == "STOPPED"
    assert resp.json()["clock"]["period"] == "HALF_TIME"

    # 6. Start Second Half
    resp = await client.post(
        f"/api/v1/matches/{match['id']}/football/clock",
        headers=headers,
        json={"action": "START_NEXT_PERIOD"},
    )
    assert resp.status_code == 200
    assert resp.json()["clock"]["status"] == "RUNNING"
    assert resp.json()["clock"]["period"] == "SECOND_HALF"

    # 7. Full Time
    resp = await client.post(
        f"/api/v1/matches/{match['id']}/football/clock",
        headers=headers,
        json={"action": "FULL_TIME"},
    )
    assert resp.status_code == 200
    assert resp.json()["clock"]["status"] == "STOPPED"
    assert resp.json()["clock"]["period"] == "FULL_TIME"
    assert resp.json()["is_match_completed"] is True


@pytest.mark.asyncio
async def test_football_scoring_and_own_goal(client: AsyncClient, football_match_setup):
    match = football_match_setup["match"]
    headers = football_match_setup["org_headers"]
    player1 = football_match_setup["player1"]
    player2 = football_match_setup["player2"]

    await client.post(
        f"/api/v1/matches/{match['id']}/football/config",
        headers=headers,
        json={"half_duration_minutes": 45},
    )
    await client.post(
        f"/api/v1/matches/{match['id']}/football/clock",
        headers=headers,
        json={"action": "START"},
    )

    # 1. Normal Goal for TEAM_A
    resp = await client.post(
        f"/api/v1/matches/{match['id']}/football/events",
        headers=headers,
        json={
            "event_type": "GOAL",
            "team_side": "TEAM_A",
            "player_id": player1["id"],
        },
    )
    assert resp.status_code == 201
    assert resp.json()["team_a_score"] == 1
    assert resp.json()["team_b_score"] == 0

    # 2. Own Goal by TEAM_A (scored into own net -> increments opponent TEAM_B score)
    resp = await client.post(
        f"/api/v1/matches/{match['id']}/football/events",
        headers=headers,
        json={
            "event_type": "OWN_GOAL",
            "team_side": "TEAM_A",
            "player_id": player2["id"],
        },
    )
    assert resp.status_code == 201
    assert resp.json()["team_a_score"] == 1
    assert resp.json()["team_b_score"] == 1


@pytest.mark.asyncio
async def test_football_cards_and_auto_red(client: AsyncClient, football_match_setup):
    match = football_match_setup["match"]
    headers = football_match_setup["org_headers"]
    player1 = football_match_setup["player1"]

    await client.post(
        f"/api/v1/matches/{match['id']}/football/config",
        headers=headers,
        json={"half_duration_minutes": 45},
    )

    # 1. First Yellow Card
    resp = await client.post(
        f"/api/v1/matches/{match['id']}/football/events",
        headers=headers,
        json={
            "event_type": "YELLOW_CARD",
            "team_side": "TEAM_A",
            "player_id": player1["id"],
        },
    )
    assert resp.status_code == 201
    timeline = resp.json()["recent_events"]
    assert len(timeline) == 1
    assert timeline[0]["event_type"] == "YELLOW_CARD"

    # 2. Second Yellow Card -> Automatic Red Card
    resp = await client.post(
        f"/api/v1/matches/{match['id']}/football/events",
        headers=headers,
        json={
            "event_type": "YELLOW_CARD",
            "team_side": "TEAM_A",
            "player_id": player1["id"],
        },
    )
    assert resp.status_code == 201
    timeline = resp.json()["recent_events"]
    # Timeline should have 3 events: Yellow 1, Yellow 2, Red Card
    assert len(timeline) == 3
    assert timeline[0]["event_type"] == "RED_CARD"  # Recent first
    assert "Second Yellow Card" in (timeline[0]["notes"] or "")


@pytest.mark.asyncio
async def test_football_substitution_limits(client: AsyncClient, football_match_setup):
    match = football_match_setup["match"]
    headers = football_match_setup["org_headers"]
    player1 = football_match_setup["player1"]
    sub1 = football_match_setup["sub1"]

    await client.post(
        f"/api/v1/matches/{match['id']}/football/config",
        headers=headers,
        json={"half_duration_minutes": 45, "max_substitutions": 1},
    )

    # 1st Sub (Allowed)
    resp = await client.post(
        f"/api/v1/matches/{match['id']}/football/events",
        headers=headers,
        json={
            "event_type": "SUBSTITUTION",
            "team_side": "TEAM_A",
            "player_id": player1["id"],
            "secondary_player_id": sub1["id"],
        },
    )
    assert resp.status_code == 201

    # 2nd Sub (Exceeds limit of 1 -> should be rejected with 400)
    resp_limit = await client.post(
        f"/api/v1/matches/{match['id']}/football/events",
        headers=headers,
        json={
            "event_type": "SUBSTITUTION",
            "team_side": "TEAM_A",
            "player_id": sub1["id"],
        },
    )
    assert resp_limit.status_code == 400
    assert "allowed substitutions" in resp_limit.json()["error"]["message"]


@pytest.mark.asyncio
async def test_football_undo(client: AsyncClient, football_match_setup):
    match = football_match_setup["match"]
    headers = football_match_setup["org_headers"]
    player1 = football_match_setup["player1"]

    await client.post(
        f"/api/v1/matches/{match['id']}/football/config",
        headers=headers,
        json={"half_duration_minutes": 45},
    )

    # Score a goal for TEAM_B
    await client.post(
        f"/api/v1/matches/{match['id']}/football/events",
        headers=headers,
        json={
            "event_type": "GOAL",
            "team_side": "TEAM_B",
            "player_id": player1["id"],
        },
    )
    live_resp = await client.get(f"/api/v1/matches/{match['id']}/football/live")
    assert live_resp.json()["team_b_score"] == 1

    # Undo
    undo_resp = await client.post(f"/api/v1/matches/{match['id']}/football/undo", headers=headers)
    assert undo_resp.status_code == 200
    assert undo_resp.json()["team_b_score"] == 0
    assert len(undo_resp.json()["recent_events"]) == 0
