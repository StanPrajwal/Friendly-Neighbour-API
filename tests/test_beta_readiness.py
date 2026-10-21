import pytest
from httpx import AsyncClient

from app.modules.users.models import UserRole


@pytest.mark.asyncio
async def test_top_level_health_check(client: AsyncClient):
    """
    Verifies top-level GET /health returns simple {'status': 'ok'}
    without exposing any sensitive infrastructure details.
    """
    res = await client.get("/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}


@pytest.mark.asyncio
async def test_beta_feedback_submission_and_listing(client: AsyncClient, set_user_role):
    """
    Tests beta feedback API:
    - Anonymous and authenticated bug/suggestion reports
    - Input validation
    - Admin listing of reported issues
    """
    # 1. Anonymous feedback submission
    anon_res = await client.post(
        "/api/v1/feedback",
        json={
            "category": "BUG",
            "title": "Scoreboard strike rotation issue on dot balls",
            "message": "When bowler bowls dot ball, strike rotation button stayed disabled momentarily.",
            "contact_email": "tester@example.com",
        },
    )
    assert anon_res.status_code == 201
    anon_data = anon_res.json()
    assert anon_data["title"] == "Scoreboard strike rotation issue on dot balls"
    assert anon_data["category"] == "BUG"
    assert anon_data["contact_email"] == "tester@example.com"
    assert anon_data["user_id"] is None

    # 2. Authenticated feedback submission
    u_res = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "feedback.user@example.com",
            "password": "Password123!",
            "full_name": "Feedback User",
        },
    )
    u_token = u_res.json()["access_token"]
    u_headers = {"Authorization": f"Bearer {u_token}"}
    u_me = await client.get("/api/v1/users/me", headers=u_headers)
    u_id = u_me.json()["id"]

    auth_feedback_res = await client.post(
        "/api/v1/feedback",
        headers=u_headers,
        json={
            "category": "SUGGESTION",
            "title": "Add WhatsApp match share link",
            "message": "Would be great to have a 1-click share button to invite friends directly via WhatsApp.",
        },
    )
    assert auth_feedback_res.status_code == 201
    auth_data = auth_feedback_res.json()
    assert auth_data["user_id"] == u_id
    assert auth_data["category"] == "SUGGESTION"

    # 3. Regular users cannot list feedback (contains reporters' contact emails)
    forbidden_res = await client.get("/api/v1/feedback", headers=u_headers)
    assert forbidden_res.status_code == 403

    anon_list_res = await client.get("/api/v1/feedback")
    assert anon_list_res.status_code == 401

    # 4. Admin can list feedback
    await client.post(
        "/api/v1/auth/register",
        json={"email": "beta.admin@example.com", "password": "Password123!", "full_name": "Beta Admin"},
    )
    await set_user_role("beta.admin@example.com", UserRole.ADMIN)
    admin_login = await client.post(
        "/api/v1/auth/login", json={"email": "beta.admin@example.com", "password": "Password123!"}
    )
    admin_headers = {"Authorization": f"Bearer {admin_login.json()['access_token']}"}

    list_res = await client.get("/api/v1/feedback", headers=admin_headers)
    assert list_res.status_code == 200
    items = list_res.json()
    assert len(items) >= 2

    paged_res = await client.get("/api/v1/feedback?limit=1", headers=admin_headers)
    assert paged_res.status_code == 200
    assert len(paged_res.json()) == 1


@pytest.mark.asyncio
async def test_feedback_validation_errors(client: AsyncClient):
    """Verifies that invalid feedback submissions are rejected cleanly."""
    res = await client.post(
        "/api/v1/feedback",
        json={
            "category": "BUG",
            "title": "Hi",  # Too short (min 3 chars)
            "message": "No",  # Too short (min 5 chars)
        },
    )
    assert res.status_code == 422
