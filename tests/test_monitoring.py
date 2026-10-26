import uuid
from collections import defaultdict
from unittest.mock import AsyncMock

import pytest
from fastapi import APIRouter
from httpx import ASGITransport, AsyncClient

from app.core.monitoring import MAX_ERROR_MESSAGE_LENGTH, monitoring
from app.core.rate_limit import auth_rate_limiter
from app.core.websocket import cricket_ws_manager
from app.main import app
from app.modules.users.models import UserRole

MONITORING_URL = "/api/v1/admin/monitoring"

# Route that fails unexpectedly, to exercise error capture
boom_router = APIRouter(prefix="/test-monitoring")


@boom_router.get("/boom")
async def boom():
    raise RuntimeError("database exploded " + "x" * 500)


app.include_router(boom_router)


@pytest.fixture(autouse=True)
def fresh_registry():
    monitoring.reset()
    yield
    monitoring.reset()


async def register(client: AsyncClient, email: str, name: str) -> dict:
    res = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "Password123!", "full_name": name},
    )
    assert res.status_code == 201
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


@pytest.fixture
async def admin_headers(client: AsyncClient, set_user_role):
    headers = await register(client, "ops.admin@example.com", "Ops Admin")
    await set_user_role("ops.admin@example.com", UserRole.ADMIN)
    return headers


@pytest.mark.asyncio
async def test_monitoring_requires_admin(client: AsyncClient):
    assert (await client.get(MONITORING_URL)).status_code == 401

    player = await register(client, "plain.player@example.com", "Plain Player")
    res = await client.get(MONITORING_URL, headers=player)
    assert res.status_code == 403


@pytest.mark.asyncio
async def test_snapshot_reports_health_and_request_counts(client: AsyncClient, admin_headers):
    await client.get("/api/v1/sports")
    await client.get("/api/v1/matches/00000000-0000-0000-0000-000000000000")  # 404

    res = await client.get(MONITORING_URL, headers=admin_headers)
    assert res.status_code == 200
    snap = res.json()

    assert snap["status"] == "ok"
    assert snap["environment"] == "testing"
    assert snap["database"]["ok"] is True
    assert snap["database"]["dialect"] == "sqlite"
    assert snap["database"]["latency_ms"] >= 0
    assert snap["uptime_seconds"] >= 0
    # register + sports + 404 (the admin's own polling is excluded)
    assert snap["requests"]["total"] == 3
    assert snap["requests"]["by_status_class"]["2xx"] == 2
    assert snap["requests"]["by_status_class"]["4xx"] == 1
    assert [r["name"] for r in snap["rate_limits"]] == ["auth", "token-refresh", "feedback", "guest-join"]
    assert snap["websockets"] == {"total_connections": 0, "matches": []}
    assert snap["recent_errors"] == []

    # Polling the monitoring endpoint does not inflate the counts
    again = (await client.get(MONITORING_URL, headers=admin_headers)).json()
    assert again["requests"]["total"] == 3


@pytest.mark.asyncio
async def test_snapshot_lists_websocket_viewers_per_live_match(client: AsyncClient, admin_headers):
    sports = (await client.get("/api/v1/sports")).json()
    cricket = next(s for s in sports if s["slug"] == "cricket")
    match = (
        await client.post(
            "/api/v1/matches",
            headers=admin_headers,
            json={
                "title": "Sunday Box Cricket",
                "sport_id": cricket["id"],
                "match_format": "Box Cricket",
                "team_size": 6,
                "total_slots": 12,
                "venue_name": "Test Turf",
                "scheduled_start_time": "2026-10-25T10:00:00Z",
            },
        )
    ).json()

    match_id = uuid.UUID(match["id"])
    viewers = [AsyncMock(), AsyncMock()]
    for ws in viewers:
        await cricket_ws_manager.connect(match_id, ws)
    try:
        snap = (await client.get(MONITORING_URL, headers=admin_headers)).json()
    finally:
        for ws in viewers:
            cricket_ws_manager.disconnect(match_id, ws)

    assert snap["websockets"]["total_connections"] == 2
    assert snap["websockets"]["matches"] == [
        {
            "match_id": match["id"],
            "sport": "cricket",
            "title": "Sunday Box Cricket",
            "status": "OPEN",
            "connections": 2,
        }
    ]


@pytest.mark.asyncio
async def test_snapshot_counts_rate_limit_hits(client: AsyncClient, admin_headers, monkeypatch):
    monkeypatch.setattr(auth_rate_limiter, "skip_in_testing", False)
    monkeypatch.setattr(auth_rate_limiter, "requests_per_minute", 1)
    monkeypatch.setattr(auth_rate_limiter, "requests", defaultdict(list))

    creds = {"email": "nobody@example.com", "password": "wrong-pass"}
    assert (await client.post("/api/v1/auth/login", json=creds)).status_code == 401
    assert (await client.post("/api/v1/auth/login", json=creds)).status_code == 429
    assert (await client.post("/api/v1/auth/login", json=creds)).status_code == 429

    snap = (await client.get(MONITORING_URL, headers=admin_headers)).json()
    auth = next(r for r in snap["rate_limits"] if r["name"] == "auth")
    assert auth["hits"] == 2
    assert auth["requests_per_minute"] == 1
    assert auth["last_hit_at"] is not None
    assert auth["tracked_clients"] == 1

    refresh = next(r for r in snap["rate_limits"] if r["name"] == "token-refresh")
    assert refresh["hits"] == 0
    assert refresh["last_hit_at"] is None


@pytest.mark.asyncio
async def test_snapshot_captures_recent_server_errors(client: AsyncClient, admin_headers):
    # Return the 500 response instead of re-raising inside the test client
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as raw:
        res = await raw.get("/test-monitoring/boom")
    assert res.status_code == 500

    snap = (await client.get(MONITORING_URL, headers=admin_headers)).json()
    assert snap["requests"]["by_status_class"]["5xx"] == 1
    assert len(snap["recent_errors"]) == 1
    err = snap["recent_errors"][0]
    assert err["method"] == "GET"
    assert err["path"] == "/test-monitoring/boom"
    assert err["status_code"] == 500
    assert err["error_type"] == "RuntimeError"
    assert err["message"].startswith("database exploded")
    # Long messages are truncated
    assert len(err["message"]) == MAX_ERROR_MESSAGE_LENGTH + 1


def test_recent_errors_are_capped_newest_first():
    for i in range(monitoring.max_errors + 5):
        monitoring.record_error("GET", f"/path/{i}", 500, "RuntimeError", str(i))

    assert len(monitoring.recent_errors) == monitoring.max_errors
    assert monitoring.recent_errors[0]["path"] == f"/path/{monitoring.max_errors + 4}"
