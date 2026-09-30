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
async def users_setup(client: AsyncClient):
    captain1, token1 = await create_user(client, "captain1@test.com", "Captain One")
    captain2, token2 = await create_user(client, "captain2@test.com", "Captain Two")
    player1, token_p1 = await create_user(client, "player1@test.com", "Player One")

    sports = (await client.get("/api/v1/sports")).json()
    cricket = next(s for s in sports if s["slug"] == "cricket")
    football = next(s for s in sports if s["slug"] == "football")

    return {
        "captain1": captain1,
        "token1": token1,
        "headers1": {"Authorization": f"Bearer {token1}"},
        "captain2": captain2,
        "token2": token2,
        "headers2": {"Authorization": f"Bearer {token2}"},
        "player1": player1,
        "token_p1": token_p1,
        "headers_p1": {"Authorization": f"Bearer {token_p1}"},
        "cricket": cricket,
        "football": football,
    }


@pytest.mark.asyncio
async def test_notifications_lifecycle(client: AsyncClient, users_setup):
    headers1 = users_setup["headers1"]
    captain1 = users_setup["captain1"]
    cricket = users_setup["cricket"]

    # Initially 0 notifications
    res = await client.get("/api/v1/notifications", headers=headers1)
    assert res.status_code == 200
    assert res.json()["total"] == 0
    assert res.json()["unread_count"] == 0

    unread_res = await client.get("/api/v1/notifications/unread-count", headers=headers1)
    assert unread_res.status_code == 200
    assert unread_res.json()["unread_count"] == 0

    # Create team to invite player1
    team_resp = await client.post(
        "/api/v1/teams",
        headers=headers1,
        json={
            "name": "Bangalore Strikers",
            "sport_id": cricket["id"],
            "city": "Bengaluru",
            "is_recruiting": True,
        },
    )
    assert team_resp.status_code == 201
    team = team_resp.json()

    # Captain 1 invites Player 1
    player1 = users_setup["player1"]
    headers_p1 = users_setup["headers_p1"]

    invite_resp = await client.post(
        f"/api/v1/teams/{team['id']}/invitations",
        headers=headers1,
        json={"invitee_id": player1["id"], "message": "Join our team!"},
    )
    assert invite_resp.status_code == 201

    # Player 1 should now have 1 unread notification
    p1_notifs = await client.get("/api/v1/notifications", headers=headers_p1)
    assert p1_notifs.status_code == 200
    assert p1_notifs.json()["total"] == 1
    assert p1_notifs.json()["unread_count"] == 1
    notif = p1_notifs.json()["items"][0]
    assert notif["type"] == "TEAM_INVITATION"
    assert notif["is_read"] is False

    # Mark single notification as read
    read_resp = await client.patch(f"/api/v1/notifications/{notif['id']}/read", headers=headers_p1)
    assert read_resp.status_code == 200
    assert read_resp.json()["is_read"] is True

    # Check unread count is now 0
    unread_res2 = await client.get("/api/v1/notifications/unread-count", headers=headers_p1)
    assert unread_res2.json()["unread_count"] == 0

    # Mark all read endpoint
    mark_all = await client.post("/api/v1/notifications/mark-all-read", headers=headers_p1)
    assert mark_all.status_code == 200


@pytest.mark.asyncio
async def test_team_join_request_notifications(client: AsyncClient, users_setup):
    headers1 = users_setup["headers1"]
    captain1 = users_setup["captain1"]
    headers_p1 = users_setup["headers_p1"]
    cricket = users_setup["cricket"]

    # Create team
    team_resp = await client.post(
        "/api/v1/teams",
        headers=headers1,
        json={
            "name": "Koramangala Kings",
            "sport_id": cricket["id"],
            "city": "Bengaluru",
            "is_recruiting": True,
        },
    )
    team = team_resp.json()

    # Player 1 requests to join
    req_resp = await client.post(
        f"/api/v1/teams/{team['id']}/join-requests",
        headers=headers_p1,
        json={"message": "I would love to join your team!"},
    )
    assert req_resp.status_code == 201
    join_req = req_resp.json()

    # Captain 1 should receive MEMBERSHIP_REQUEST notification
    c1_notifs = await client.get("/api/v1/notifications", headers=headers1)
    assert c1_notifs.status_code == 200
    notifs = c1_notifs.json()["items"]
    assert any(n["type"] == "MEMBERSHIP_REQUEST" for n in notifs)

    # Captain 1 responds (accepts)
    resp_action = await client.put(
        f"/api/v1/teams/{team['id']}/join-requests/{join_req['id']}/status",
        headers=headers1,
        json={"status": "ACCEPTED"},
    )
    assert resp_action.status_code == 200

    # Player 1 should receive notification of acceptance
    p1_notifs = await client.get("/api/v1/notifications", headers=headers_p1)
    assert p1_notifs.status_code == 200
    assert any("accepted" in n["message"].lower() for n in p1_notifs.json()["items"])


@pytest.mark.asyncio
async def test_match_challenge_and_cancellation_notifications(client: AsyncClient, users_setup):
    headers1 = users_setup["headers1"]
    headers2 = users_setup["headers2"]
    captain2 = users_setup["captain2"]
    football = users_setup["football"]

    # Team 1
    t1 = (await client.post(
        "/api/v1/teams",
        headers=headers1,
        json={"name": "Alpha United", "sport_id": football["id"], "city": "Bengaluru"},
    )).json()

    # Team 2
    t2 = (await client.post(
        "/api/v1/teams",
        headers=headers2,
        json={"name": "Beta FC", "sport_id": football["id"], "city": "Bengaluru"},
    )).json()

    # Create team match
    match = (await client.post(
        "/api/v1/matches",
        headers=headers1,
        json={
            "title": "Weekend Derby Clash",
            "sport_id": football["id"],
            "host_team_id": t1["id"],
            "match_type": "LOOKING_FOR_OPPONENT",
            "match_format": "11v11",
            "team_size": 11,
            "total_slots": 22,
            "venue_name": "Bengaluru Football Stadium",
            "scheduled_start_time": "2026-11-10T15:00:00Z",
        },
    )).json()

    # Challenge Team 2
    chal_resp = await client.post(
        f"/api/v1/matches/{match['id']}/challenges",
        headers=headers1,
        json={"challenged_team_id": t2["id"], "message": "Ready for the derby?"},
    )
    assert chal_resp.status_code == 201
    challenge = chal_resp.json()

    # Captain 2 receives MATCH_CHALLENGE notification
    c2_notifs = await client.get("/api/v1/notifications", headers=headers2)
    assert any(n["type"] == "MATCH_CHALLENGE" for n in c2_notifs.json()["items"])

    # Captain 2 accepts challenge
    accept_resp = await client.put(
        f"/api/v1/challenges/{challenge['id']}/status?status=ACCEPTED",
        headers=headers2,
    )
    assert accept_resp.status_code == 200

    # Captain 1 receives MATCH_ACCEPTANCE notification
    c1_notifs = await client.get("/api/v1/notifications", headers=headers1)
    assert any(n["type"] == "MATCH_ACCEPTANCE" for n in c1_notifs.json()["items"])

    # Update match details -> notifies participants
    update_resp = await client.put(
        f"/api/v1/matches/{match['id']}",
        headers=headers1,
        json={"venue_name": "Kanteerava Stadium Updated"},
    )
    assert update_resp.status_code == 200

    # Cancel match -> notifies participants
    cancel_resp = await client.post(
        f"/api/v1/matches/{match['id']}/cancel",
        headers=headers1,
    )
    assert cancel_resp.status_code == 200


@pytest.mark.asyncio
async def test_player_match_history_and_stats(client: AsyncClient, users_setup):
    headers1 = users_setup["headers1"]
    captain1 = users_setup["captain1"]
    football = users_setup["football"]

    # 1. Create a football match and complete it
    match = (await client.post(
        "/api/v1/matches",
        headers=headers1,
        json={
            "title": "Completed Turf Clash",
            "sport_id": football["id"],
            "match_type": "OPEN_COMMUNITY",
            "match_format": "5-a-side",
            "team_size": 5,
            "total_slots": 10,
            "venue_name": "Turf Stadium",
            "scheduled_start_time": "2026-11-01T10:00:00Z",
        },
    )).json()

    # Setup football config & start clock
    await client.post(
        f"/api/v1/matches/{match['id']}/football/config",
        headers=headers1,
        json={"half_duration_minutes": 25},
    )
    await client.post(
        f"/api/v1/matches/{match['id']}/football/clock",
        headers=headers1,
        json={"action": "START"},
    )

    # Captain 1 scores a goal
    await client.post(
        f"/api/v1/matches/{match['id']}/football/events",
        headers=headers1,
        json={
            "event_type": "GOAL",
            "team_side": "TEAM_A",
            "player_id": captain1["id"],
        },
    )

    # Conclude match (FULL_TIME)
    ft_resp = await client.post(
        f"/api/v1/matches/{match['id']}/football/clock",
        headers=headers1,
        json={"action": "FULL_TIME"},
    )
    assert ft_resp.status_code == 200

    # 2. Get player match history
    history_resp = await client.get(f"/api/v1/users/{captain1['id']}/matches")
    assert history_resp.status_code == 200
    history = history_resp.json()
    assert len(history) >= 1
    completed_match = next(m for m in history if m["match_id"] == match["id"])
    assert completed_match["status"] == "COMPLETED"
    assert completed_match["has_scorecard"] is True
    assert "1 - 0" in (completed_match["score_summary"] or "")

    # 3. Get player career stats
    stats_resp = await client.get(f"/api/v1/users/{captain1['id']}/stats")
    assert stats_resp.status_code == 200
    stats = stats_resp.json()
    assert stats["user_name"] == captain1["full_name"]
    assert stats["football"]["matches_played"] >= 1
    assert stats["football"]["goals"] >= 1


@pytest.mark.asyncio
async def test_cancelled_match_not_treated_as_completed(client: AsyncClient, users_setup):
    headers1 = users_setup["headers1"]
    captain1 = users_setup["captain1"]
    football = users_setup["football"]

    # Create and immediately cancel match
    match = (await client.post(
        "/api/v1/matches",
        headers=headers1,
        json={
            "title": "Cancelled Rainy Match",
            "sport_id": football["id"],
            "match_type": "OPEN_COMMUNITY",
            "match_format": "5-a-side",
            "team_size": 5,
            "total_slots": 10,
            "venue_name": "Wet Turf",
            "scheduled_start_time": "2026-11-05T10:00:00Z",
        },
    )).json()

    cancel_resp = await client.post(f"/api/v1/matches/{match['id']}/cancel", headers=headers1)
    assert cancel_resp.status_code == 200

    # Check match history: should have status CANCELLED and has_scorecard False
    history_resp = await client.get(f"/api/v1/users/{captain1['id']}/matches")
    assert history_resp.status_code == 200
    cancelled_item = next(m for m in history_resp.json() if m["match_id"] == match["id"])
    assert cancelled_item["status"] == "CANCELLED"
    assert cancelled_item["has_scorecard"] is False
