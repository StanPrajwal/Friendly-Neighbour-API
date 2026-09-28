import asyncio
import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_match_creation_permissions(client: AsyncClient):
    # 1. Register regular PLAYER
    player_res = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "regular.cricketer@example.com",
            "password": "Password123!",
            "full_name": "Regular Cricketer",
            "role": "PLAYER",
        },
    )
    player_token = player_res.json()["access_token"]
    player_headers = {"Authorization": f"Bearer {player_token}"}

    # Fetch sports
    sports_res = await client.get("/api/v1/sports")
    cricket_sport = next(s for s in sports_res.json() if s["slug"] == "cricket")

    match_payload = {
        "title": "Weekend Gully Cricket",
        "sport_id": cricket_sport["id"],
        "match_type": "OPEN_COMMUNITY",
        "match_format": "Box Cricket",
        "team_size": 6,
        "total_slots": 12,
        "venue_name": "Koramangala Turf Club",
        "city": "Bengaluru",
        "scheduled_start_time": "2026-10-05T10:00:00Z",
    }

    # Regular player should be rejected (403 Forbidden)
    res_player = await client.post("/api/v1/matches", headers=player_headers, json=match_payload)
    assert res_player.status_code == 403
    assert res_player.json()["error"]["code"] == "FORBIDDEN"

    # 2. Register CAPTAIN
    captain_res = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "match.captain@example.com",
            "password": "Password123!",
            "full_name": "Match Captain",
            "role": "CAPTAIN",
        },
    )
    captain_headers = {"Authorization": f"Bearer {captain_res.json()['access_token']}"}

    # Captain should succeed (201 Created)
    res_captain = await client.post("/api/v1/matches", headers=captain_headers, json=match_payload)
    assert res_captain.status_code == 201
    match_data = res_captain.json()
    assert match_data["title"] == "Weekend Gully Cricket"
    assert match_data["status"] == "OPEN"
    # Total slots = 12, Captain auto-joined -> available_slots = 11
    assert match_data["total_slots"] == 12
    assert match_data["available_slots"] == 11
    assert len(match_data["participants"]) == 1


@pytest.mark.asyncio
async def test_automatic_joining_capacity_and_waitlist(client: AsyncClient):
    # Setup Captain & Match with 3 total slots
    c_res = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "host.captain@example.com",
            "password": "Password123!",
            "full_name": "Host Captain",
            "role": "CAPTAIN",
        },
    )
    c_headers = {"Authorization": f"Bearer {c_res.json()['access_token']}"}

    sports_res = await client.get("/api/v1/sports")
    football_sport = next(s for s in sports_res.json() if s["slug"] == "football")

    # Match with 3 total slots (Captain takes 1, 2 slots remain)
    match_res = await client.post(
        "/api/v1/matches",
        headers=c_headers,
        json={
            "title": "Quick 3v3 Futsal",
            "sport_id": football_sport["id"],
            "match_type": "OPEN_COMMUNITY",
            "match_format": "3-a-side",
            "team_size": 3,
            "total_slots": 3,
            "venue_name": "Downtown Arena",
            "city": "Bengaluru",
            "scheduled_start_time": "2026-10-06T18:00:00Z",
        },
    )
    match_id = match_res.json()["id"]
    assert match_res.json()["available_slots"] == 2

    # Register Player 1
    p1 = await client.post(
        "/api/v1/auth/register",
        json={"email": "p1@example.com", "password": "Password123!", "full_name": "Player One"},
    )
    p1_headers = {"Authorization": f"Bearer {p1.json()['access_token']}"}

    # Register Player 2
    p2 = await client.post(
        "/api/v1/auth/register",
        json={"email": "p2@example.com", "password": "Password123!", "full_name": "Player Two"},
    )
    p2_headers = {"Authorization": f"Bearer {p2.json()['access_token']}"}

    # Register Player 3
    p3 = await client.post(
        "/api/v1/auth/register",
        json={"email": "p3@example.com", "password": "Password123!", "full_name": "Player Three"},
    )
    p3_headers = {"Authorization": f"Bearer {p3.json()['access_token']}"}

    # 1. Player 1 joins (Slot 1 filled -> 1 remaining)
    j1 = await client.post(f"/api/v1/matches/{match_id}/join", headers=p1_headers)
    assert j1.status_code == 200
    assert j1.json()["remaining_slots"] == 1
    assert j1.json()["participant"]["status"] == "CONFIRMED"

    # Duplicate join rejected (409)
    j1_dup = await client.post(f"/api/v1/matches/{match_id}/join", headers=p1_headers)
    assert j1_dup.status_code == 409
    assert j1_dup.json()["error"]["code"] == "ALREADY_JOINED"

    # 2. Player 2 joins (Slot 2 filled -> 0 remaining -> Match is FULL)
    j2 = await client.post(f"/api/v1/matches/{match_id}/join", headers=p2_headers)
    assert j2.status_code == 200
    assert j2.json()["remaining_slots"] == 0
    assert j2.json()["match_status"] == "FULL"

    # 3. Player 3 joins (Match is FULL -> Added to WAITLIST)
    j3 = await client.post(f"/api/v1/matches/{match_id}/join", headers=p3_headers)
    assert j3.status_code == 200
    assert j3.json()["participant"]["status"] == "WAITLIST"

    # 4. Player 1 withdraws -> Player 3 should be AUTO-PROMOTED from WAITLIST to CONFIRMED!
    w1 = await client.post(f"/api/v1/matches/{match_id}/withdraw", headers=p1_headers)
    assert w1.status_code == 204

    # Verify Match state: Player 3 is now CONFIRMED
    updated_match = await client.get(f"/api/v1/matches/{match_id}")
    p3_participant = next(
        p for p in updated_match.json()["participants"] if p["user"]["email"] == "p3@example.com"
    )
    assert p3_participant["status"] == "CONFIRMED"
    # Roster remains full (Captain + Player 2 + Player 3)
    assert updated_match.json()["status"] == "FULL"


@pytest.mark.asyncio
async def test_concurrent_joins_race_condition(client: AsyncClient):
    """
    Concurrency test: Simulates multiple simultaneous join attempts to guarantee
    zero overbooking using database locking.
    """
    c_res = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "race.captain@example.com",
            "password": "Password123!",
            "full_name": "Race Captain",
            "role": "CAPTAIN",
        },
    )
    c_headers = {"Authorization": f"Bearer {c_res.json()['access_token']}"}

    sports_res = await client.get("/api/v1/sports")
    cricket_sport = next(s for s in sports_res.json() if s["slug"] == "cricket")

    # Match with 3 total slots (Captain takes 1, exactly 2 slots available)
    match_res = await client.post(
        "/api/v1/matches",
        headers=c_headers,
        json={
            "title": "Concurrency Challenge Match",
            "sport_id": cricket_sport["id"],
            "match_type": "OPEN_COMMUNITY",
            "match_format": "T10",
            "team_size": 3,
            "total_slots": 3,
            "venue_name": "Speedway Grounds",
            "city": "Mumbai",
            "scheduled_start_time": "2026-10-07T14:00:00Z",
        },
    )
    match_id = match_res.json()["id"]

    # Register 4 concurrent players
    player_headers_list = []
    for i in range(4):
        p_res = await client.post(
            "/api/v1/auth/register",
            json={
                "email": f"concur_player_{i}@example.com",
                "password": "Password123!",
                "full_name": f"Concurrent Player {i}",
            },
        )
        player_headers_list.append({"Authorization": f"Bearer {p_res.json()['access_token']}"})

    # Fire 4 simultaneous join requests concurrently
    tasks = [
        client.post(f"/api/v1/matches/{match_id}/join", headers=h)
        for h in player_headers_list
    ]
    responses = await asyncio.gather(*tasks)

    # Validate all 4 requests succeeded (either confirmed or waitlisted)
    assert all(r.status_code == 200 for r in responses)

    # Exactly 2 players should be CONFIRMED and 2 should be WAITLIST
    confirmed_count = sum(1 for r in responses if r.json()["participant"]["status"] == "CONFIRMED")
    waitlist_count = sum(1 for r in responses if r.json()["participant"]["status"] == "WAITLIST")

    assert confirmed_count == 2
    assert waitlist_count == 2

    # Check match state: total confirmed = 3 (Captain + 2 players), available_slots = 0, status = FULL
    final_match = await client.get(f"/api/v1/matches/{match_id}")
    assert final_match.json()["available_slots"] == 0
    assert final_match.json()["status"] == "FULL"


@pytest.mark.asyncio
async def test_team_challenges_workflow(client: AsyncClient):
    # 1. Setup Captain A with Team A
    ca_res = await client.post(
        "/api/v1/auth/register",
        json={"email": "cap_a@example.com", "password": "Password123!", "full_name": "Captain A", "role": "CAPTAIN"},
    )
    ca_headers = {"Authorization": f"Bearer {ca_res.json()['access_token']}"}

    sports_res = await client.get("/api/v1/sports")
    cricket_sport = next(s for s in sports_res.json() if s["slug"] == "cricket")

    team_a_res = await client.post(
        "/api/v1/teams",
        headers=ca_headers,
        json={"name": "Team Alpha", "sport_id": cricket_sport["id"], "city": "Delhi"},
    )
    team_a_id = team_a_res.json()["id"]

    # 2. Setup Captain B with Team B
    cb_res = await client.post(
        "/api/v1/auth/register",
        json={"email": "cap_b@example.com", "password": "Password123!", "full_name": "Captain B", "role": "CAPTAIN"},
    )
    cb_headers = {"Authorization": f"Bearer {cb_res.json()['access_token']}"}

    team_b_res = await client.post(
        "/api/v1/teams",
        headers=cb_headers,
        json={"name": "Team Beta", "sport_id": cricket_sport["id"], "city": "Delhi"},
    )
    team_b_id = team_b_res.json()["id"]

    # 3. Captain A creates match looking for opponent
    match_res = await client.post(
        "/api/v1/matches",
        headers=ca_headers,
        json={
            "title": "Delhi Derby Challenge",
            "sport_id": cricket_sport["id"],
            "host_team_id": team_a_id,
            "match_type": "LOOKING_FOR_OPPONENT",
            "match_format": "T20",
            "team_size": 11,
            "total_slots": 22,
            "venue_name": "Feroz Shah Grounds",
            "city": "Delhi",
            "scheduled_start_time": "2026-10-10T15:00:00Z",
        },
    )
    match_id = match_res.json()["id"]

    # 4. Captain A sends challenge to Team B
    chal_res = await client.post(
        f"/api/v1/matches/{match_id}/challenges",
        headers=ca_headers,
        json={"challenged_team_id": team_b_id, "message": "Ready to play the derby?"},
    )
    assert chal_res.status_code == 201
    challenge_id = chal_res.json()["id"]
    assert chal_res.json()["status"] == "SENT"

    # Non-captain cannot respond (403)
    unauth_resp = await client.put(
        f"/api/v1/challenges/{challenge_id}/status?status=ACCEPTED",
        headers=ca_headers,
    )
    assert unauth_resp.status_code == 403

    # Captain B accepts challenge
    accept_resp = await client.put(
        f"/api/v1/challenges/{challenge_id}/status?status=ACCEPTED",
        headers=cb_headers,
    )
    assert accept_resp.status_code == 200
    assert accept_resp.json()["status"] == "ACCEPTED"

    # Check match has opposing_team_id set to Team B
    updated_match = await client.get(f"/api/v1/matches/{match_id}")
    assert updated_match.json()["opposing_team_id"] == team_b_id
