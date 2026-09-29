import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_casual_match_creation_and_filtering(client: AsyncClient):
    # 1. Register user
    user_res = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "casual.creator@example.com",
            "password": "Password123!",
            "full_name": "Casual Match Creator",
        },
    )
    assert user_res.status_code == 201
    user_token = user_res.json()["access_token"]
    headers = {"Authorization": f"Bearer {user_token}"}

    # 2. Get sports
    sports_res = await client.get("/api/v1/sports")
    cricket_sport = next(s for s in sports_res.json() if s["slug"] == "cricket")

    # 3. Create Casual Match with custom overs, time limit, and house rules
    match_payload = {
        "title": "Evening 6-Over Box Cricket",
        "sport_id": cricket_sport["id"],
        "match_type": "OPEN_COMMUNITY",
        "match_format": "6-Overs Turf",
        "team_size": 5,
        "total_slots": 10,
        "rule_mode": "CASUAL",
        "time_limit_minutes": 45,
        "custom_rules": {
            "preset": "TURF_BOX",
            "overs": 6,
            "wickets": 4,
            "last_man_standing": True,
            "wide_penalty_runs": 2,
            "reball_on_wide": False,
            "house_rules": ["One-tip-one-hand out", "Direct ceiling hit is 2 runs"],
        },
        "venue_name": "Indiranagar Turf Arena",
        "city": "Bengaluru",
        "scheduled_start_time": "2026-10-10T16:00:00Z",
    }

    res = await client.post("/api/v1/matches", headers=headers, json=match_payload)
    assert res.status_code == 201
    created_match = res.json()
    assert created_match["rule_mode"] == "CASUAL"
    assert created_match["time_limit_minutes"] == 45
    assert created_match["custom_rules"]["preset"] == "TURF_BOX"
    assert created_match["custom_rules"]["overs"] == 6
    match_id = created_match["id"]

    # 4. Filter matches by rule_mode=CASUAL
    list_casual = await client.get("/api/v1/matches?rule_mode=CASUAL")
    assert list_casual.status_code == 200
    casual_ids = [m["id"] for m in list_casual.json()]
    assert match_id in casual_ids

    # 5. Filter matches by rule_mode=STANDARD
    list_standard = await client.get("/api/v1/matches?rule_mode=STANDARD")
    assert list_standard.status_code == 200
    standard_ids = [m["id"] for m in list_standard.json()]
    assert match_id not in standard_ids


@pytest.mark.asyncio
async def test_update_casual_match_rules_before_game(client: AsyncClient):
    # 1. Register creator and another player
    c_res = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "rules.captain@example.com",
            "password": "Password123!",
            "full_name": "Rules Captain",
        },
    )
    c_token = c_res.json()["access_token"]
    c_headers = {"Authorization": f"Bearer {c_token}"}

    p_res = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "other.player@example.com",
            "password": "Password123!",
            "full_name": "Other Player",
        },
    )
    p_token = p_res.json()["access_token"]
    p_headers = {"Authorization": f"Bearer {p_token}"}

    sports_res = await client.get("/api/v1/sports")
    football_sport = next(s for s in sports_res.json() if s["slug"] == "football")

    # 2. Create Standard Match initially
    match_payload = {
        "title": "Evening 7v7 Football",
        "sport_id": football_sport["id"],
        "match_type": "OPEN_COMMUNITY",
        "match_format": "7-a-side",
        "team_size": 7,
        "total_slots": 14,
        "rule_mode": "STANDARD",
        "venue_name": "Play Arena",
        "city": "Bengaluru",
        "scheduled_start_time": "2026-10-12T18:00:00Z",
    }
    create_res = await client.post("/api/v1/matches", headers=c_headers, json=match_payload)
    match_id = create_res.json()["id"]

    # 3. Non-creator tries to update match rules -> Should be Forbidden (403)
    hack_res = await client.patch(
        f"/api/v1/matches/{match_id}/rules",
        headers=p_headers,
        json={"rule_mode": "CASUAL", "time_limit_minutes": 30},
    )
    assert hack_res.status_code == 403

    # 4. Creator updates match to Casual rules with 40-minute running clock and rolling subs
    update_res = await client.patch(
        f"/api/v1/matches/{match_id}/rules",
        headers=c_headers,
        json={
            "rule_mode": "CASUAL",
            "match_format": "5-a-side Cage",
            "team_size": 5,
            "total_slots": 10,
            "time_limit_minutes": 40,
            "custom_rules": {
                "rolling_subs": True,
                "no_offside": True,
                "halves_minutes": 20,
            },
            "rules_or_notes": "Turf shoes only. No slide tackles.",
        },
    )
    assert update_res.status_code == 200
    updated_match = update_res.json()
    assert updated_match["rule_mode"] == "CASUAL"
    assert updated_match["match_format"] == "5-a-side Cage"
    assert updated_match["total_slots"] == 10
    # Creator was auto-joined, so available_slots = 10 - 1 = 9
    assert updated_match["available_slots"] == 9
    assert updated_match["time_limit_minutes"] == 40
    assert updated_match["custom_rules"]["rolling_subs"] is True


@pytest.mark.asyncio
async def test_cricket_casual_reball_and_penalty_runs(client: AsyncClient):
    # 1. Register players
    cap_res = await client.post(
        "/api/v1/auth/register",
        json={"email": "turf.cap@example.com", "password": "Password123!", "full_name": "Turf Captain"},
    )
    cap_token = cap_res.json()["access_token"]
    cap_headers = {"Authorization": f"Bearer {cap_token}"}
    cap_id = (await client.get("/api/v1/users/me", headers=cap_headers)).json()["id"]

    p1_res = await client.post(
        "/api/v1/auth/register",
        json={"email": "turf.p1@example.com", "password": "Password123!", "full_name": "Batsman Two"},
    )
    p1_token = p1_res.json()["access_token"]
    p1_headers = {"Authorization": f"Bearer {p1_token}"}
    p1_id = (await client.get("/api/v1/users/me", headers=p1_headers)).json()["id"]

    p2_res = await client.post(
        "/api/v1/auth/register",
        json={"email": "turf.p2@example.com", "password": "Password123!", "full_name": "Bowler One"},
    )
    p2_token = p2_res.json()["access_token"]
    p2_headers = {"Authorization": f"Bearer {p2_token}"}
    p2_id = (await client.get("/api/v1/users/me", headers=p2_headers)).json()["id"]

    # 2. Create Match
    sports_res = await client.get("/api/v1/sports")
    cricket_sport = next(s for s in sports_res.json() if s["slug"] == "cricket")

    m_res = await client.post(
        "/api/v1/matches",
        headers=cap_headers,
        json={
            "title": "Box Cricket Quick Overs",
            "sport_id": cricket_sport["id"],
            "match_format": "Box Cricket",
            "team_size": 4,
            "total_slots": 8,
            "rule_mode": "CASUAL",
            "venue_name": "Aura Turf",
            "scheduled_start_time": "2026-10-15T15:00:00Z",
        },
    )
    match_id = m_res.json()["id"]

    # 3. Configure Cricket with Casual Turf rules: Wide penalty = 2 runs, reball_on_wide = False
    cfg_res = await client.post(
        f"/api/v1/matches/{match_id}/cricket/config",
        headers=cap_headers,
        json={
            "overs_per_innings": 5,
            "wickets_per_innings": 3,
            "total_innings": 2,
            "opening_striker_id": cap_id,
            "opening_non_striker_id": p1_id,
            "opening_bowler_id": p2_id,
            "wide_penalty_runs": 2,
            "reball_on_wide": False,
        },
    )
    assert cfg_res.status_code == 200

    # 4. Record a Wide delivery
    ball_res = await client.post(
        f"/api/v1/matches/{match_id}/cricket/ball",
        headers=cap_headers,
        json={
            "runs_off_bat": 0,
            "extras_type": "WIDE",
            "extras_runs": 2,
        },
    )
    assert ball_res.status_code == 201
    live_score = ball_res.json()
    assert live_score["total_runs"] == 2
    # Because reball_on_wide=False, this wide was counted as a legal delivery in casual rules!
    assert live_score["legal_balls_bowled"] == 1
    assert live_score["overs_completed"] == "0.1"
