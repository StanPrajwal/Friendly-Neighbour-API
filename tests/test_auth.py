import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_register_and_login_flow(client: AsyncClient):
    # 1. Register a new player
    reg_payload = {
        "email": "virat.kohli@example.com",
        "password": "StrongPassword123!",
        "full_name": "Virat Kohli",
        "phone": "+919876543210",
        "role": "CAPTAIN",
    }
    reg_response = await client.post("/api/v1/auth/register", json=reg_payload)
    assert reg_response.status_code == 201
    data = reg_response.json()
    assert "access_token" in data
    assert "refresh_token" in data
    assert data["token_type"] == "bearer"

    # 2. Duplicate registration should return 409 Conflict
    dup_response = await client.post("/api/v1/auth/register", json=reg_payload)
    assert dup_response.status_code == 409
    dup_data = dup_response.json()
    assert dup_data["error"]["code"] == "ALREADY_EXISTS"

    # 3. Login with correct credentials
    login_payload = {
        "email": "virat.kohli@example.com",
        "password": "StrongPassword123!",
    }
    login_response = await client.post("/api/v1/auth/login", json=login_payload)
    assert login_response.status_code == 200
    login_data = login_response.json()
    assert "access_token" in login_data
    assert "refresh_token" in login_data

    # 4. Login with wrong password returns 401
    bad_login = {
        "email": "virat.kohli@example.com",
        "password": "WrongPassword999!",
    }
    bad_response = await client.post("/api/v1/auth/login", json=bad_login)
    assert bad_response.status_code == 401
    assert bad_response.json()["error"]["code"] == "UNAUTHORIZED"

    # 5. Refresh token
    refresh_payload = {"refresh_token": login_data["refresh_token"]}
    refresh_response = await client.post("/api/v1/auth/refresh", json=refresh_payload)
    assert refresh_response.status_code == 200
    assert "access_token" in refresh_response.json()


@pytest.mark.asyncio
@pytest.mark.parametrize("requested_role", ["ADMIN", "CAPTAIN"])
async def test_self_registration_cannot_choose_privileged_role(client: AsyncClient, requested_role: str):
    reg_response = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"sneaky.{requested_role.lower()}@example.com",
            "password": "Password123!",
            "full_name": "Sneaky User",
            "role": requested_role,
        },
    )
    assert reg_response.status_code == 201
    token = reg_response.json()["access_token"]

    me = await client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["role"] == "PLAYER"


@pytest.mark.asyncio
@pytest.mark.parametrize("password", ["a" * 73, "Pässwörd🏏" * 6])  # 73 ASCII bytes; 60 chars but 90 bytes
async def test_registration_rejects_passwords_over_72_bytes(client: AsyncClient, password: str):
    res = await client.post(
        "/api/v1/auth/register",
        json={"email": "long.pass@example.com", "password": password, "full_name": "Long Pass"},
    )
    # A clear validation error, not a 500 from bcrypt
    assert res.status_code == 422


@pytest.mark.asyncio
async def test_registration_accepts_exactly_72_bytes(client: AsyncClient):
    password = "b" * 72
    res = await client.post(
        "/api/v1/auth/register",
        json={"email": "max.pass@example.com", "password": password, "full_name": "Max Pass"},
    )
    assert res.status_code == 201

    login = await client.post("/api/v1/auth/login", json={"email": "max.pass@example.com", "password": password})
    assert login.status_code == 200


@pytest.mark.asyncio
async def test_login_with_overlong_password_is_unauthorized_not_500(client: AsyncClient):
    await client.post(
        "/api/v1/auth/register",
        json={"email": "normal.pass@example.com", "password": "Password123!", "full_name": "Normal Pass"},
    )
    res = await client.post(
        "/api/v1/auth/login",
        json={"email": "normal.pass@example.com", "password": "x" * 200},
    )
    assert res.status_code == 401
