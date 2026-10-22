import pytest
from httpx import AsyncClient

CONTACT_FIELDS = {"email", "phone"}


def assert_no_contact_details(user: dict) -> None:
    assert user is not None
    leaked = CONTACT_FIELDS & user.keys()
    assert not leaked, f"public payload leaks {leaked}: {user}"


async def register(client: AsyncClient, email: str, name: str, phone: str) -> dict:
    res = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "Password123!", "full_name": name, "phone": phone},
    )
    assert res.status_code == 201
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


@pytest.fixture
async def team_and_match(client: AsyncClient):
    captain = await register(client, "private.captain@example.com", "Private Captain", "+919800000001")
    player = await register(client, "private.player@example.com", "Private Player", "+919800000002")

    sports = (await client.get("/api/v1/sports")).json()
    cricket = next(s for s in sports if s["slug"] == "cricket")

    team = (
        await client.post(
            "/api/v1/teams",
            headers=captain,
            json={"name": "Privacy XI", "sport_id": cricket["id"], "city": "Pune"},
        )
    ).json()
    match = (
        await client.post(
            "/api/v1/matches",
            headers=captain,
            json={
                "title": "Privacy Cup",
                "sport_id": cricket["id"],
                "match_format": "T10",
                "team_size": 6,
                "total_slots": 12,
                "venue_name": "Test Ground",
                "scheduled_start_time": "2026-10-25T10:00:00Z",
            },
        )
    ).json()
    await client.post(f"/api/v1/matches/{match['id']}/join", headers=player)
    return {"team": team, "match": match, "captain": captain}


@pytest.mark.asyncio
async def test_public_team_endpoints_hide_contact_details(client: AsyncClient, team_and_match):
    team_id = team_and_match["team"]["id"]

    # Anonymous requests: list, detail and roster
    teams = (await client.get("/api/v1/teams")).json()
    team = next(t for t in teams if t["id"] == team_id)
    assert_no_contact_details(team["captain"])
    for member in team["members"]:
        assert_no_contact_details(member["user"])

    detail = (await client.get(f"/api/v1/teams/{team_id}")).json()
    assert detail["captain"]["full_name"] == "Private Captain"
    assert_no_contact_details(detail["captain"])

    members = (await client.get(f"/api/v1/teams/{team_id}/members")).json()
    assert members
    for member in members:
        assert_no_contact_details(member["user"])


@pytest.mark.asyncio
async def test_public_match_endpoints_hide_contact_details(client: AsyncClient, team_and_match):
    match_id = team_and_match["match"]["id"]

    matches = (await client.get("/api/v1/matches")).json()
    listed = next(m for m in matches if m["id"] == match_id)
    assert_no_contact_details(listed["creator"])

    detail = (await client.get(f"/api/v1/matches/{match_id}")).json()
    assert_no_contact_details(detail["creator"])
    assert len(detail["participants"]) == 2
    for participant in detail["participants"]:
        assert_no_contact_details(participant["user"])
    assert {p["user"]["full_name"] for p in detail["participants"]} == {"Private Captain", "Private Player"}


@pytest.mark.asyncio
async def test_users_still_see_their_own_contact_details(client: AsyncClient, team_and_match):
    me = (await client.get("/api/v1/users/me", headers=team_and_match["captain"])).json()
    assert me["email"] == "private.captain@example.com"
    assert me["phone"] == "+919800000001"
