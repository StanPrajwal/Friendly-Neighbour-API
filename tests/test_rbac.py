import pytest
from httpx import AsyncClient
from fastapi import APIRouter, Depends, status
from app.api.deps import require_role
from app.main import app
from app.modules.users.models import UserRole

# Router to test RBAC guard
rbac_router = APIRouter(prefix="/test-rbac")


@rbac_router.get("/captain-only", dependencies=[Depends(require_role(UserRole.CAPTAIN, UserRole.ADMIN))])
async def captain_only_endpoint():
    return {"message": "Welcome Captain"}


app.include_router(rbac_router)


@pytest.mark.asyncio
async def test_rbac_guards(client: AsyncClient):
    # 1. Register regular PLAYER
    player_res = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "regular.player@example.com",
            "password": "Password123!",
            "full_name": "Regular Player",
            "role": "PLAYER",
        },
    )
    player_token = player_res.json()["access_token"]

    # 2. Register a user who becomes CAPTAIN by creating a team
    captain_res = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "team.captain@example.com",
            "password": "Password123!",
            "full_name": "Team Captain",
        },
    )
    captain_token = captain_res.json()["access_token"]
    sports_res = await client.get("/api/v1/sports")
    cricket_sport = next(s for s in sports_res.json() if s["slug"] == "cricket")
    team_res = await client.post(
        "/api/v1/teams",
        headers={"Authorization": f"Bearer {captain_token}"},
        json={"name": "RBAC Strikers", "sport_id": cricket_sport["id"], "city": "Pune"},
    )
    assert team_res.status_code == 201

    # 3. Regular player access to captain endpoint should be 403 Forbidden
    res_player = await client.get(
        "/test-rbac/captain-only",
        headers={"Authorization": f"Bearer {player_token}"},
    )
    assert res_player.status_code == status.HTTP_403_FORBIDDEN
    assert res_player.json()["error"]["code"] == "FORBIDDEN"

    # 4. Captain access to captain endpoint should succeed (200 OK)
    res_captain = await client.get(
        "/test-rbac/captain-only",
        headers={"Authorization": f"Bearer {captain_token}"},
    )
    assert res_captain.status_code == status.HTTP_200_OK
    assert res_captain.json()["message"] == "Welcome Captain"
