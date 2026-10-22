import pytest
from httpx import AsyncClient

from scripts.make_admin import make_admin


@pytest.mark.asyncio
async def test_make_admin_promotes_an_existing_account(client: AsyncClient, session_factory):
    res = await client.post(
        "/api/v1/auth/register",
        json={"email": "first.admin@example.com", "password": "Password123!", "full_name": "First Admin"},
    )
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    assert (await client.get("/api/v1/admin/monitoring", headers=headers)).status_code == 403

    assert await make_admin("First.Admin@example.com", session_factory=session_factory) is True

    me = (await client.get("/api/v1/users/me", headers=headers)).json()
    assert me["role"] == "ADMIN"
    assert (await client.get("/api/v1/admin/monitoring", headers=headers)).status_code == 200


@pytest.mark.asyncio
async def test_make_admin_reports_unknown_email(session_factory):
    assert await make_admin("nobody@example.com", session_factory=session_factory) is False
