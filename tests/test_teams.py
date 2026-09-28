import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_complete_team_lifecycle_and_permissions(client: AsyncClient):
    # --- Step 0: Setup users and get sports ---
    # Register Captain 1
    c1_res = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "rohit.sharma@example.com",
            "password": "Password123!",
            "full_name": "Rohit Sharma",
            "role": "PLAYER",  # Starts as PLAYER, will be promoted to CAPTAIN on team creation
        },
    )
    c1_token = c1_res.json()["access_token"]
    c1_headers = {"Authorization": f"Bearer {c1_token}"}

    # Register Player 1
    p1_res = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "shubman.gill@example.com",
            "password": "Password123!",
            "full_name": "Shubman Gill",
            "role": "PLAYER",
        },
    )
    p1_data = p1_res.json()
    p1_headers = {"Authorization": f"Bearer {p1_data['access_token']}"}

    # Get user info for p1
    p1_me = await client.get("/api/v1/users/me", headers=p1_headers)
    p1_id = p1_me.json()["id"]

    # Register Player 2
    p2_res = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "hardik.pandya@example.com",
            "password": "Password123!",
            "full_name": "Hardik Pandya",
            "role": "PLAYER",
        },
    )
    p2_headers = {"Authorization": f"Bearer {p2_res.json()['access_token']}"}

    # Fetch sports
    sports_res = await client.get("/api/v1/sports")
    cricket_sport = next(s for s in sports_res.json() if s["slug"] == "cricket")

    # --- Step 1: Create Team ---
    team_payload = {
        "name": "Mumbai Blasters",
        "sport_id": cricket_sport["id"],
        "city": "Mumbai",
        "description": "Premier T20 community cricket club.",
        "is_recruiting": True,
    }
    create_res = await client.post("/api/v1/teams", headers=c1_headers, json=team_payload)
    assert create_res.status_code == 201
    team = create_res.json()
    team_id = team["id"]
    assert team["name"] == "Mumbai Blasters"
    assert team["city"] == "Mumbai"
    assert len(team["members"]) == 1
    assert team["members"][0]["role"] == "CAPTAIN"

    # Duplicate team name should fail (409)
    dup_res = await client.post("/api/v1/teams", headers=c1_headers, json=team_payload)
    assert dup_res.status_code == 409

    # --- Step 2: Team Discovery & Search ---
    search_res = await client.get("/api/v1/teams?search=blasters&city=mumbai")
    assert search_res.status_code == 200
    teams_list = search_res.json()
    assert len(teams_list) == 1
    assert teams_list[0]["id"] == team_id

    # --- Step 3: Team Update Permissions ---
    # Non-captain cannot update team (403)
    unauth_update = await client.put(
        f"/api/v1/teams/{team_id}",
        headers=p1_headers,
        json={"city": "Pune"},
    )
    assert unauth_update.status_code == 403

    # Captain can update team
    auth_update = await client.put(
        f"/api/v1/teams/{team_id}",
        headers=c1_headers,
        json={"description": "Updated description for Mumbai Blasters."},
    )
    assert auth_update.status_code == 200
    assert auth_update.json()["description"] == "Updated description for Mumbai Blasters."

    # --- Step 4: Captain Invites Player 1 ---
    # Non-captain cannot invite (403)
    unauth_invite = await client.post(
        f"/api/v1/teams/{team_id}/invitations",
        headers=p1_headers,
        json={"invitee_id": p1_id, "message": "Join us!"},
    )
    assert unauth_invite.status_code == 403

    # Captain invites Player 1
    invite_res = await client.post(
        f"/api/v1/teams/{team_id}/invitations",
        headers=c1_headers,
        json={"invitee_id": p1_id, "message": "Join Mumbai Blasters as top-order bat!"},
    )
    assert invite_res.status_code == 201
    invitation = invite_res.json()
    assert invitation["status"] == "PENDING"

    # Player 1 sees invitation in /invitations/me
    my_invites = await client.get("/api/v1/invitations/me", headers=p1_headers)
    assert my_invites.status_code == 200
    assert len(my_invites.json()) == 1

    # Player 1 accepts invitation
    accept_res = await client.put(
        f"/api/v1/invitations/{invitation['id']}/status",
        headers=p1_headers,
        json={"status": "ACCEPTED"},
    )
    assert accept_res.status_code == 200
    assert accept_res.json()["status"] == "ACCEPTED"

    # Team roster should now contain 2 members
    roster_res = await client.get(f"/api/v1/teams/{team_id}/members")
    assert roster_res.status_code == 200
    assert len(roster_res.json()) == 2

    # --- Step 5: Player 2 Requests to Join ---
    join_req_res = await client.post(
        f"/api/v1/teams/{team_id}/join-requests",
        headers=p2_headers,
        json={"message": "All-rounder with 5 years experience."},
    )
    assert join_req_res.status_code == 201
    join_req = join_req_res.json()
    assert join_req["status"] == "PENDING"

    # Captain accepts Player 2 join request
    accept_join = await client.put(
        f"/api/v1/teams/{team_id}/join-requests/{join_req['id']}/status",
        headers=c1_headers,
        json={"status": "ACCEPTED"},
    )
    assert accept_join.status_code == 200
    assert accept_join.json()["status"] == "ACCEPTED"

    # Team roster should now contain 3 members
    roster_res_3 = await client.get(f"/api/v1/teams/{team_id}/members")
    assert len(roster_res_3.json()) == 3

    # --- Step 6: Captaincy Transfer ---
    # Captain Rohit Sharma cannot leave without transferring captaincy (400)
    leave_fail = await client.post(f"/api/v1/teams/{team_id}/leave", headers=c1_headers)
    assert leave_fail.status_code == 400
    assert leave_fail.json()["error"]["code"] == "CAPTAIN_MUST_TRANSFER"

    # Transfer captaincy to Shubman Gill (p1_id)
    transfer_res = await client.post(
        f"/api/v1/teams/{team_id}/transfer-captaincy",
        headers=c1_headers,
        json={"new_captain_user_id": p1_id},
    )
    assert transfer_res.status_code == 200
    updated_team = transfer_res.json()
    assert updated_team["captain_id"] == p1_id

    # Former captain (c1) is now a MEMBER and can no longer update team (403)
    former_captain_update = await client.put(
        f"/api/v1/teams/{team_id}",
        headers=c1_headers,
        json={"city": "Navi Mumbai"},
    )
    assert former_captain_update.status_code == 403

    # New captain (p1) CAN now update team
    new_captain_update = await client.put(
        f"/api/v1/teams/{team_id}",
        headers=p1_headers,
        json={"city": "Navi Mumbai"},
    )
    assert new_captain_update.status_code == 200
    assert new_captain_update.json()["city"] == "Navi Mumbai"

    # Former captain can now leave the team
    leave_success = await client.post(f"/api/v1/teams/{team_id}/leave", headers=c1_headers)
    assert leave_success.status_code == 204

    # Final team roster has 2 members left
    final_roster = await client.get(f"/api/v1/teams/{team_id}/members")
    assert len(final_roster.json()) == 2
