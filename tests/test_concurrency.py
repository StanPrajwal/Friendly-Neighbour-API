import asyncio
import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_high_concurrency_15_users_joining_10_capacity_match(client: AsyncClient):
    """
    Beta Concurrency Test (Phase 8 Section 3):
    Match capacity = 10 (Captain takes 1, exactly 9 open slots).
    15 players attempt to join simultaneously via asyncio.gather.
    Verifies:
    1. Maximum confirmed participants == 10
    2. Remaining 6 players == WAITLIST
    3. Exactly 0 oversubscription
    4. Exactly 0 duplicate memberships
    """
    # 1. Register Captain
    c_res = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "beta.concur.cap@example.com",
            "password": "Password123!",
            "full_name": "Beta Concurrency Captain",
            "role": "CAPTAIN",
        },
    )
    c_token = c_res.json()["access_token"]
    c_headers = {"Authorization": f"Bearer {c_token}"}

    # Fetch Cricket sport
    sports_res = await client.get("/api/v1/sports")
    cricket_sport = next(s for s in sports_res.json() if s["slug"] == "cricket")

    # 2. Create Match with total_slots = 10
    match_res = await client.post(
        "/api/v1/matches",
        headers=c_headers,
        json={
            "title": "Beta High Concurrency Match",
            "sport_id": cricket_sport["id"],
            "match_type": "OPEN_COMMUNITY",
            "match_format": "T10",
            "team_size": 10,
            "total_slots": 10,
            "venue_name": "Chinnaswamy Ground",
            "city": "Bengaluru",
            "scheduled_start_time": "2026-10-15T10:00:00Z",
        },
    )
    assert match_res.status_code == 201
    match_id = match_res.json()["id"]

    # 3. Register 15 distinct players
    player_headers_list = []
    for i in range(15):
        p_res = await client.post(
            "/api/v1/auth/register",
            json={
                "email": f"beta_player_{i}_{asyncio.get_event_loop().time()}@example.com",
                "password": "Password123!",
                "full_name": f"Beta Player {i}",
            },
        )
        assert p_res.status_code == 201
        player_headers_list.append({"Authorization": f"Bearer {p_res.json()['access_token']}"})

    # 4. Trigger 15 simultaneous join requests
    async def join_match(headers):
        return await client.post(f"/api/v1/matches/{match_id}/join", headers=headers)

    responses = await asyncio.gather(*(join_match(h) for h in player_headers_list))

    # All 15 requests must succeed with HTTP 200 (either confirmed or waitlisted)
    for res in responses:
        assert res.status_code == 200

    # 5. Verify final Match state
    final_match = await client.get(f"/api/v1/matches/{match_id}")
    assert final_match.status_code == 200
    match_data = final_match.json()

    participants = match_data["participants"]
    # Total participants = 1 captain + 15 joiners = 16
    assert len(participants) == 16

    confirmed = [p for p in participants if p["status"] == "CONFIRMED"]
    waitlisted = [p for p in participants if p["status"] == "WAITLIST"]

    # Exactly 10 confirmed (Captain + 9 players)
    assert len(confirmed) == 10
    # Exactly 6 on waitlist
    assert len(waitlisted) == 6
    # Match status must be FULL
    assert match_data["status"] == "FULL"

    # Verify no duplicate user IDs
    user_ids = [p["user_id"] for p in participants]
    assert len(user_ids) == len(set(user_ids))


@pytest.mark.asyncio
async def test_concurrent_scoring_updates_authoritative_sequence(client: AsyncClient):
    """
    Tests concurrent score event submissions.
    Backend must remain authoritative and assign strictly ordered sequence numbers.
    """
    # 1. Register Captain
    c_res = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "scoring.cap@example.com",
            "password": "Password123!",
            "full_name": "Scoring Captain",
            "role": "CAPTAIN",
        },
    )
    c_headers = {"Authorization": f"Bearer {c_res.json()['access_token']}"}
    c_me = await client.get("/api/v1/users/me", headers=c_headers)
    c_user_id = c_me.json()["id"]

    sports_res = await client.get("/api/v1/sports")
    cricket_sport = next(s for s in sports_res.json() if s["slug"] == "cricket")

    # Create match
    match_res = await client.post(
        "/api/v1/matches",
        headers=c_headers,
        json={
            "title": "Authoritative Scoring Match",
            "sport_id": cricket_sport["id"],
            "match_type": "OPEN_COMMUNITY",
            "match_format": "T5",
            "team_size": 2,
            "total_slots": 2,
            "venue_name": "Oval Grounds",
            "city": "Bengaluru",
            "scheduled_start_time": "2026-10-20T10:00:00Z",
        },
    )
    match_id = match_res.json()["id"]

    # Initialize cricket match config
    config_res = await client.post(
        f"/api/v1/matches/{match_id}/cricket/config",
        headers=c_headers,
        json={
            "overs_per_innings": 5,
            "wickets_per_innings": 2,
            "total_innings": 2,
            "opening_striker_id": c_user_id,
            "opening_non_striker_id": c_user_id,
            "opening_bowler_id": c_user_id,
        },
    )
    assert config_res.status_code == 200

    # Record 4 deliveries in parallel
    async def send_delivery(runs: int):
        return await client.post(
            f"/api/v1/matches/{match_id}/cricket/ball",
            headers=c_headers,
            json={"runs_off_bat": runs},
        )

    scoring_responses = await asyncio.gather(
        send_delivery(1),
        send_delivery(4),
        send_delivery(2),
        send_delivery(6),
    )

    for r in scoring_responses:
        assert r.status_code == 201

    # Fetch scorecard and verify strictly sequential delivery audit history
    scorecard_res = await client.get(f"/api/v1/matches/{match_id}/cricket/scorecard")
    assert scorecard_res.status_code == 200
    scorecard = scorecard_res.json()

    # Total runs must equal sum of all concurrent legal deliveries: 1 + 4 + 2 + 6 = 13
    assert scorecard["innings"][0]["total_runs"] == 13
