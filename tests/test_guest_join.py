import pytest
from httpx import AsyncClient
from sqlalchemy import func, select

from app.modules.users.models import User


async def _register(client: AsyncClient, email: str, name: str = "Some Player") -> dict:
    res = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "Password123!", "full_name": name},
    )
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


async def _create_match(client: AsyncClient, headers: dict, total_slots: int = 4) -> str:
    sports = (await client.get("/api/v1/sports")).json()
    cricket = next(s for s in sports if s["slug"] == "cricket")
    res = await client.post(
        "/api/v1/matches",
        headers=headers,
        json={
            "title": "Sunday Box Cricket",
            "sport_id": cricket["id"],
            "match_format": "Box Cricket",
            "team_size": 2,
            "total_slots": total_slots,
            "venue_name": "Koramangala Turf Club",
            "city": "Bengaluru",
            "scheduled_start_time": "2026-11-01T06:30:00Z",
        },
    )
    assert res.status_code == 201
    return res.json()["id"]


async def _guest_count(session_factory) -> int:
    async with session_factory() as session:
        return await session.scalar(select(func.count()).select_from(User).where(User.is_guest.is_(True)))


@pytest.mark.asyncio
async def test_guest_joins_without_account_and_stays_signed_in(client: AsyncClient):
    host = await _register(client, "host@example.com", "Host Captain")
    match_id = await _create_match(client, host)

    res = await client.post(
        f"/api/v1/matches/{match_id}/guest-join",
        json={"full_name": "  Ravi Kumar  ", "phone": "+91 98765 43210"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["join"]["participant"]["status"] == "CONFIRMED"
    assert body["join"]["remaining_slots"] == 2

    guest_headers = {"Authorization": f"Bearer {body['tokens']['access_token']}"}
    me = (await client.get("/api/v1/users/me", headers=guest_headers)).json()
    assert me["is_guest"] is True
    assert me["full_name"] == "Ravi Kumar"

    # The public match page shows the guest's name but none of their contact details
    match = (await client.get(f"/api/v1/matches/{match_id}")).json()
    guest_row = next(p for p in match["participants"] if p["user_id"] == me["id"])
    assert guest_row["user"]["full_name"] == "Ravi Kumar"
    assert "phone" not in guest_row["user"]
    assert "email" not in guest_row["user"]

    # The guest can manage their spot like any player
    withdraw = await client.post(f"/api/v1/matches/{match_id}/withdraw", headers=guest_headers)
    assert withdraw.status_code == 204


@pytest.mark.asyncio
async def test_guest_goes_to_waitlist_when_match_is_full(client: AsyncClient):
    host = await _register(client, "host2@example.com")
    match_id = await _create_match(client, host, total_slots=2)

    first = await client.post(f"/api/v1/matches/{match_id}/guest-join", json={"full_name": "First Guest"})
    assert first.json()["join"]["participant"]["status"] == "CONFIRMED"

    second = await client.post(f"/api/v1/matches/{match_id}/guest-join", json={"full_name": "Second Guest"})
    assert second.status_code == 200
    assert second.json()["join"]["participant"]["status"] == "WAITLIST"
    assert second.json()["join"]["match_status"] == "FULL"


@pytest.mark.asyncio
async def test_failed_guest_join_leaves_no_guest_account(client: AsyncClient, session_factory):
    host = await _register(client, "host3@example.com")
    match_id = await _create_match(client, host)
    await client.post(f"/api/v1/matches/{match_id}/cancel", headers=host)

    res = await client.post(f"/api/v1/matches/{match_id}/guest-join", json={"full_name": "Late Guest"})
    assert res.status_code == 400
    assert await _guest_count(session_factory) == 0

    missing = await client.post(
        "/api/v1/matches/00000000-0000-0000-0000-000000000000/guest-join",
        json={"full_name": "Lost Guest"},
    )
    assert missing.status_code == 404
    assert await _guest_count(session_factory) == 0


@pytest.mark.asyncio
async def test_guest_join_rejects_blank_name(client: AsyncClient):
    host = await _register(client, "host4@example.com")
    match_id = await _create_match(client, host)

    res = await client.post(f"/api/v1/matches/{match_id}/guest-join", json={"full_name": "   "})
    assert res.status_code == 422


@pytest.mark.asyncio
async def test_guest_claims_account_and_can_log_in(client: AsyncClient):
    host = await _register(client, "host5@example.com")
    match_id = await _create_match(client, host)
    joined = await client.post(f"/api/v1/matches/{match_id}/guest-join", json={"full_name": "Guest Player"})
    guest_headers = {"Authorization": f"Bearer {joined.json()['tokens']['access_token']}"}

    # An email that is already taken is refused
    taken = await client.post(
        "/api/v1/auth/claim-guest",
        headers=guest_headers,
        json={"email": "host5@example.com", "password": "Password123!"},
    )
    assert taken.status_code == 409

    claim = await client.post(
        "/api/v1/auth/claim-guest",
        headers=guest_headers,
        json={"email": "Guest.Player@example.com", "password": "Password123!"},
    )
    assert claim.status_code == 200

    login = await client.post(
        "/api/v1/auth/login",
        json={"email": "guest.player@example.com", "password": "Password123!"},
    )
    assert login.status_code == 200
    me = (
        await client.get(
            "/api/v1/users/me",
            headers={"Authorization": f"Bearer {login.json()['access_token']}"},
        )
    ).json()
    assert me["is_guest"] is False
    assert me["email"] == "guest.player@example.com"

    # Their match spot carried over
    match = (await client.get(f"/api/v1/matches/{match_id}")).json()
    assert any(p["user_id"] == me["id"] for p in match["participants"])

    again = await client.post(
        "/api/v1/auth/claim-guest",
        headers=guest_headers,
        json={"email": "other@example.com", "password": "Password123!"},
    )
    assert again.status_code == 400


@pytest.mark.asyncio
async def test_regular_account_cannot_be_claimed(client: AsyncClient):
    headers = await _register(client, "regular@example.com")
    res = await client.post(
        "/api/v1/auth/claim-guest",
        headers=headers,
        json={"email": "new@example.com", "password": "Password123!"},
    )
    assert res.status_code == 400
