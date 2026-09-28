import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_user_profile_and_sports_flow(client: AsyncClient):
    # Register and get auth token
    reg_response = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "sunil.chhetri@example.com",
            "password": "Password123!",
            "full_name": "Sunil Chhetri",
            "role": "PLAYER",
        },
    )
    tokens = reg_response.json()
    auth_headers = {"Authorization": f"Bearer {tokens['access_token']}"}

    # 1. Unauthenticated request to /users/me should be rejected (401)
    unauth_res = await client.get("/api/v1/users/me")
    assert unauth_res.status_code == 401

    # 2. Authenticated request to /users/me
    me_res = await client.get("/api/v1/users/me", headers=auth_headers)
    assert me_res.status_code == 200
    user_data = me_res.json()
    assert user_data["email"] == "sunil.chhetri@example.com"
    assert user_data["full_name"] == "Sunil Chhetri"

    # 3. Update basic user info
    update_user_res = await client.put(
        "/api/v1/users/me",
        headers=auth_headers,
        json={"full_name": "Captain Sunil Chhetri", "phone": "+919123456789"},
    )
    assert update_user_res.status_code == 200
    assert update_user_res.json()["full_name"] == "Captain Sunil Chhetri"

    # 4. Fetch sports list
    sports_res = await client.get("/api/v1/sports")
    assert sports_res.status_code == 200
    sports = sports_res.json()
    assert len(sports) >= 2
    football_sport = next(s for s in sports if s["slug"] == "football")

    # 5. Get empty initial profile
    profile_res = await client.get("/api/v1/users/me/profile", headers=auth_headers)
    assert profile_res.status_code == 200
    profile_data = profile_res.json()
    assert profile_data["user_id"] == user_data["id"]

    # 6. Update profile with sport preferences
    profile_update = {
        "bio": "Indian Football Team Captain & Striker",
        "city": "Bengaluru",
        "avatar_url": "https://example.com/avatar.jpg",
        "preferred_side": "Right-footed",
        "sport_preferences": [
            {
                "sport_id": football_sport["id"],
                "skill_level": "ADVANCED",
                "primary_position": "Striker",
                "secondary_position": "Left Winger",
            }
        ],
    }
    update_prof_res = await client.put(
        "/api/v1/users/me/profile",
        headers=auth_headers,
        json=profile_update,
    )
    assert update_prof_res.status_code == 200
    updated_profile = update_prof_res.json()
    assert updated_profile["city"] == "Bengaluru"
    assert updated_profile["preferred_side"] == "Right-footed"
    assert len(updated_profile["sport_preferences"]) == 1
    assert updated_profile["sport_preferences"][0]["primary_position"] == "Striker"
    assert updated_profile["sport_preferences"][0]["skill_level"] == "ADVANCED"
