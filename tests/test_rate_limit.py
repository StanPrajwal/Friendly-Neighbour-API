from collections import defaultdict

import pytest
from fastapi import APIRouter, Depends
from httpx import AsyncClient

from app.core.config import settings
from app.core.rate_limit import InMemoryRateLimiter, auth_rate_limiter, refresh_rate_limiter
from app.main import app

# Limiters that stay active under ENVIRONMENT=testing
strict_limiter = InMemoryRateLimiter("test-strict", requests_per_minute=2, skip_in_testing=False)
proxy_limiter = InMemoryRateLimiter("test-proxy", requests_per_minute=1, skip_in_testing=False)

rate_router = APIRouter(prefix="/test-rate-limit")


@rate_router.get("/strict", dependencies=[Depends(strict_limiter)])
async def strict_endpoint():
    return {"ok": True}


@rate_router.get("/proxy", dependencies=[Depends(proxy_limiter)])
async def proxy_endpoint():
    return {"ok": True}


app.include_router(rate_router)


@pytest.fixture(autouse=True)
def reset_limiters():
    strict_limiter.requests.clear()
    proxy_limiter.requests.clear()
    yield


@pytest.mark.asyncio
async def test_exceeding_limit_returns_429_not_500(client: AsyncClient):
    assert (await client.get("/test-rate-limit/strict")).status_code == 200
    assert (await client.get("/test-rate-limit/strict")).status_code == 200

    res = await client.get("/test-rate-limit/strict")
    assert res.status_code == 429
    assert res.json()["error"]["code"] == "RATE_LIMITED"


@pytest.mark.asyncio
async def test_spoofed_forwarded_for_does_not_bypass_limit(client: AsyncClient):
    for i in range(2):
        res = await client.get("/test-rate-limit/strict", headers={"X-Forwarded-For": f"10.0.0.{i}"})
        assert res.status_code == 200

    res = await client.get("/test-rate-limit/strict", headers={"X-Forwarded-For": "10.0.0.99"})
    assert res.status_code == 429


@pytest.mark.asyncio
async def test_forwarded_for_honoured_from_trusted_proxy(client: AsyncClient, monkeypatch):
    monkeypatch.setattr(settings, "TRUSTED_PROXIES", ["127.0.0.1"])

    assert (await client.get("/test-rate-limit/proxy", headers={"X-Forwarded-For": "203.0.113.1"})).status_code == 200
    # A different real client behind the same proxy gets its own bucket
    assert (await client.get("/test-rate-limit/proxy", headers={"X-Forwarded-For": "203.0.113.2"})).status_code == 200
    # The first client is still limited
    assert (await client.get("/test-rate-limit/proxy", headers={"X-Forwarded-For": "203.0.113.1"})).status_code == 429


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "limiter, path, kwargs",
    [
        (auth_rate_limiter, "/api/v1/auth/token", {"data": {"username": "x@example.com", "password": "wrong-pass"}}),
        (auth_rate_limiter, "/api/v1/auth/login", {"json": {"email": "x@example.com", "password": "wrong-pass"}}),
        (refresh_rate_limiter, "/api/v1/auth/refresh", {"json": {"refresh_token": "not-a-token"}}),
    ],
)
async def test_auth_endpoints_are_rate_limited(client: AsyncClient, monkeypatch, limiter, path, kwargs):
    monkeypatch.setattr(limiter, "skip_in_testing", False)
    monkeypatch.setattr(limiter, "requests_per_minute", 1)
    monkeypatch.setattr(limiter, "requests", defaultdict(list))

    first = await client.post(path, **kwargs)
    assert first.status_code == 401

    second = await client.post(path, **kwargs)
    assert second.status_code == 429
    assert second.json()["error"]["code"] == "RATE_LIMITED"
