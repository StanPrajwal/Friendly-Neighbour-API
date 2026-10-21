import pytest
from httpx import AsyncClient


# -------------------------------------------------------------
# Helper function to create users with specific roles
# -------------------------------------------------------------
async def create_test_user(client: AsyncClient, email: str, name: str, role: str = "PLAYER") -> tuple[dict, str, dict]:
    reg_res = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "Password123!",
            "full_name": name,
            "role": role,
        },
    )
    assert reg_res.status_code == 201, reg_res.text
    data = reg_res.json()
    token = data["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    me_res = await client.get("/api/v1/users/me", headers=headers)
    assert me_res.status_code == 200
    return me_res.json(), token, headers


# -------------------------------------------------------------
# Scenario 1: Authentication, Token Refresh & Bad Credentials
# -------------------------------------------------------------
@pytest.mark.asyncio
async def test_scenario_1_auth_lifecycle(client: AsyncClient):
    # 1. Register User
    reg_payload = {
        "email": "e2e.auth@test.com",
        "password": "Password123!",
        "full_name": "E2E Auth User",
        "role": "PLAYER",
    }
    reg_res = await client.post("/api/v1/auth/register", json=reg_payload)
    assert reg_res.status_code == 201
    auth_data = reg_res.json()
    assert "access_token" in auth_data
    assert "refresh_token" in auth_data

    # 2. Duplicate registration rejected
    dup_res = await client.post("/api/v1/auth/register", json=reg_payload)
    assert dup_res.status_code == 409

    # 3. Successful Login
    login_res = await client.post(
        "/api/v1/auth/login",
        json={"email": "e2e.auth@test.com", "password": "Password123!"},
    )
    assert login_res.status_code == 200
    login_tokens = login_res.json()
    assert "access_token" in login_tokens

    # 4. Wrong password rejected
    bad_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "e2e.auth@test.com", "password": "WrongPassword!"},
    )
    assert bad_login.status_code == 401

    # 5. Token refresh works
    ref_res = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": login_tokens["refresh_token"]},
    )
    assert ref_res.status_code == 200
    assert "access_token" in ref_res.json()


# -------------------------------------------------------------
# Scenario 2: Profile & Multi-Sport Preferences
# -------------------------------------------------------------
@pytest.mark.asyncio
async def test_scenario_2_profile_and_sports_preferences(client: AsyncClient):
    user, _, headers = await create_test_user(client, "profile.user@test.com", "Profile Tester")

    # Get Sports
    sports = (await client.get("/api/v1/sports")).json()
    cricket = next(s for s in sports if s["slug"] == "cricket")
    football = next(s for s in sports if s["slug"] == "football")

    # Update User Name & Phone
    update_user_res = await client.put(
        "/api/v1/users/me",
        headers=headers,
        json={"full_name": "Updated Profile Tester", "phone": "+919876543219"},
    )
    assert update_user_res.status_code == 200
    assert update_user_res.json()["full_name"] == "Updated Profile Tester"

    # Update Profile with preferences for both Cricket and Football
    profile_payload = {
        "bio": "Competitive sports lover playing cricket on weekends and turf football on Fridays.",
        "city": "Bengaluru",
        "avatar_url": "https://example.com/avatar.png",
        "preferred_side": "Right-handed",
        "sport_preferences": [
            {
                "sport_id": cricket["id"],
                "skill_level": "ADVANCED",
                "primary_position": "Opening Batsman",
                "secondary_position": "Wicketkeeper",
            },
            {
                "sport_id": football["id"],
                "skill_level": "INTERMEDIATE",
                "primary_position": "Midfielder",
            },
        ],
    }
    update_prof_res = await client.put("/api/v1/users/me/profile", headers=headers, json=profile_payload)
    assert update_prof_res.status_code == 200
    prof_data = update_prof_res.json()
    assert prof_data["city"] == "Bengaluru"
    assert len(prof_data["sport_preferences"]) == 2

    # Fetch Profile and confirm persistence
    get_prof = await client.get("/api/v1/users/me/profile", headers=headers)
    assert get_prof.status_code == 200
    assert len(get_prof.json()["sport_preferences"]) == 2


# -------------------------------------------------------------
# Scenario 3: Venues Discovery, Search & Filters
# -------------------------------------------------------------
@pytest.mark.asyncio
async def test_scenario_3_venues_discovery(client: AsyncClient):
    # Fetch all venues
    res_all = await client.get("/api/v1/venues")
    assert res_all.status_code == 200
    venues = res_all.json()
    assert len(venues) > 0

    # Filter venues by city
    bengaluru_res = await client.get("/api/v1/venues?city=Bengaluru")
    assert bengaluru_res.status_code == 200
    b_venues = bengaluru_res.json()
    assert len(b_venues) > 0
    assert all("bengaluru" in v["city"].lower() for v in b_venues)

    # Search venue by keyword
    search_res = await client.get("/api/v1/venues?search=Turf")
    assert search_res.status_code == 200

    # Get specific venue details
    venue_id = venues[0]["id"]
    detail_res = await client.get(f"/api/v1/venues/{venue_id}")
    assert detail_res.status_code == 200
    assert detail_res.json()["id"] == venue_id


# -------------------------------------------------------------
# Scenario 4: Team Lifecycle, Roster & Permissions
# -------------------------------------------------------------
@pytest.mark.asyncio
async def test_scenario_4_team_management(client: AsyncClient):
    captain, _, cap_headers = await create_test_user(client, "team.cap@test.com", "Team Captain", role="CAPTAIN")
    player1, _, p1_headers = await create_test_user(client, "team.p1@test.com", "Player One")

    sports = (await client.get("/api/v1/sports")).json()
    cricket = next(s for s in sports if s["slug"] == "cricket")

    # Captain creates a Team
    team_payload = {
        "name": "Koramangala Knights",
        "sport_id": cricket["id"],
        "city": "Bengaluru",
        "description": "Casual neighborhood cricket club.",
        "is_recruiting": True,
    }
    team_res = await client.post("/api/v1/teams", headers=cap_headers, json=team_payload)
    assert team_res.status_code == 201
    team = team_res.json()
    team_id = team["id"]
    assert team["name"] == "Koramangala Knights"

    # Search Team
    search_res = await client.get("/api/v1/teams?search=knights")
    assert search_res.status_code == 200
    assert len(search_res.json()) >= 1

    # Team Captain updates team description
    update_res = await client.put(
        f"/api/v1/teams/{team_id}",
        headers=cap_headers,
        json={"description": "Updated friendly neighborhood cricket team."},
    )
    assert update_res.status_code == 200
    assert update_res.json()["description"] == "Updated friendly neighborhood cricket team."


# -------------------------------------------------------------
# Scenario 5: Match Lifecycle, Casual Rules & Capacity Management
# -------------------------------------------------------------
@pytest.mark.asyncio
async def test_scenario_5_match_lifecycle_and_joining(client: AsyncClient):
    host, _, host_headers = await create_test_user(client, "match.host@test.com", "Match Host")
    player1, _, p1_headers = await create_test_user(client, "match.p1@test.com", "Joiner One")
    player2, _, p2_headers = await create_test_user(client, "match.p2@test.com", "Joiner Two")
    player3, _, p3_headers = await create_test_user(client, "match.p3@test.com", "Joiner Three")

    sports = (await client.get("/api/v1/sports")).json()
    cricket = next(s for s in sports if s["slug"] == "cricket")

    # Create match with total_slots = 3 (Host takes 1, available = 2)
    match_payload = {
        "title": "Evening 3-Player Quick Match",
        "sport_id": cricket["id"],
        "match_type": "OPEN_COMMUNITY",
        "match_format": "Box Cricket",
        "team_size": 2,
        "total_slots": 3,
        "venue_name": "Aura Sports Turf",
        "city": "Bengaluru",
        "scheduled_start_time": "2026-10-25T18:00:00Z",
    }
    create_res = await client.post("/api/v1/matches", headers=host_headers, json=match_payload)
    assert create_res.status_code == 201
    match = create_res.json()
    match_id = match["id"]
    assert match["available_slots"] == 2

    # Player 1 joins (available -> 1)
    j1 = await client.post(f"/api/v1/matches/{match_id}/join", headers=p1_headers)
    assert j1.status_code == 200
    assert j1.json()["participant"]["status"] == "CONFIRMED"

    # Player 2 joins (available -> 0, Match becomes FULL)
    j2 = await client.post(f"/api/v1/matches/{match_id}/join", headers=p2_headers)
    assert j2.status_code == 200
    assert j2.json()["participant"]["status"] == "CONFIRMED"

    # Player 3 joins when full -> goes to WAITLIST
    j3 = await client.post(f"/api/v1/matches/{match_id}/join", headers=p3_headers)
    assert j3.status_code == 200
    assert j3.json()["participant"]["status"] == "WAITLIST"

    # Player 2 withdraws -> Player 3 on waitlist is auto-promoted to CONFIRMED!
    leave_res = await client.post(f"/api/v1/matches/{match_id}/withdraw", headers=p2_headers)
    assert leave_res.status_code == 204

    match_after = (await client.get(f"/api/v1/matches/{match_id}", headers=host_headers)).json()
    p3_participant = next(p for p in match_after["participants"] if p["user_id"] == player3["id"])
    assert p3_participant["status"] == "CONFIRMED"


# -------------------------------------------------------------
# Scenario 6: Live Cricket Scoring Flow & Undo
# -------------------------------------------------------------
@pytest.mark.asyncio
async def test_scenario_6_cricket_live_scoring(client: AsyncClient):
    org, _, org_headers = await create_test_user(client, "cric.org@test.com", "Cricket Org")
    batsman1, _, _ = await create_test_user(client, "cric.bat1@test.com", "Batsman One")
    batsman2, _, _ = await create_test_user(client, "cric.bat2@test.com", "Batsman Two")
    bowler, _, _ = await create_test_user(client, "cric.bowl@test.com", "Bowler One")

    sports = (await client.get("/api/v1/sports")).json()
    cricket = next(s for s in sports if s["slug"] == "cricket")

    # Create match
    match_res = await client.post(
        "/api/v1/matches",
        headers=org_headers,
        json={
            "title": "Live Cricket Cup",
            "sport_id": cricket["id"],
            "match_type": "OPEN_COMMUNITY",
            "match_format": "5-Over Gully Match",
            "team_size": 4,
            "total_slots": 8,
            "venue_name": "Play Arena",
            "city": "Bengaluru",
            "scheduled_start_time": "2026-10-26T15:00:00Z",
        },
    )
    match_id = match_res.json()["id"]

    # Configure cricket innings
    config_res = await client.post(
        f"/api/v1/matches/{match_id}/cricket/config",
        headers=org_headers,
        json={
            "overs_per_innings": 5,
            "wickets_per_innings": 3,
            "total_innings": 2,
            "opening_striker_id": batsman1["id"],
            "opening_non_striker_id": batsman2["id"],
            "opening_bowler_id": bowler["id"],
        },
    )
    assert config_res.status_code == 200

    # Ball 1: 1 run off bat -> strike rotates!
    b1 = await client.post(
        f"/api/v1/matches/{match_id}/cricket/ball",
        headers=org_headers,
        json={"runs_off_bat": 1},
    )
    assert b1.status_code == 201
    live1 = b1.json()
    assert live1["total_runs"] == 1
    assert live1["striker"]["user_id"] == batsman2["id"]

    # Ball 2: Boundary 4 runs -> score becomes 5
    b2 = await client.post(
        f"/api/v1/matches/{match_id}/cricket/ball",
        headers=org_headers,
        json={"runs_off_bat": 4},
    )
    assert b2.status_code == 201
    assert b2.json()["total_runs"] == 5

    # Ball 3: Wide extra (+1 run, no legal ball counted)
    b3 = await client.post(
        f"/api/v1/matches/{match_id}/cricket/ball",
        headers=org_headers,
        json={"extras_type": "WIDE", "extras_runs": 1},
    )
    assert b3.status_code == 201
    assert b3.json()["total_runs"] == 6
    assert b3.json()["overs_completed"] == "0.2"

    # Undo last ball (reverts wide delivery)
    undo_res = await client.post(f"/api/v1/matches/{match_id}/cricket/undo", headers=org_headers)
    assert undo_res.status_code == 200
    assert undo_res.json()["total_runs"] == 5


# -------------------------------------------------------------
# Scenario 7: Live Football Scoring & Events Flow
# -------------------------------------------------------------
@pytest.mark.asyncio
async def test_scenario_7_football_live_scoring(client: AsyncClient):
    org, _, org_headers = await create_test_user(client, "fb.org@test.com", "Football Org")
    scorer, _, _ = await create_test_user(client, "fb.scorer@test.com", "Star Striker")
    assist, _, _ = await create_test_user(client, "fb.assist@test.com", "Playmaker")

    sports = (await client.get("/api/v1/sports")).json()
    football = next(s for s in sports if s["slug"] == "football")

    # Create match
    match_res = await client.post(
        "/api/v1/matches",
        headers=org_headers,
        json={
            "title": "Championship 5v5 Turf League",
            "sport_id": football["id"],
            "match_type": "OPEN_COMMUNITY",
            "match_format": "5-a-side",
            "team_size": 5,
            "total_slots": 10,
            "venue_name": "Decathlon Turf",
            "city": "Bengaluru",
            "scheduled_start_time": "2026-10-27T19:00:00Z",
        },
    )
    match_id = match_res.json()["id"]

    # Configure football match
    config_res = await client.post(
        f"/api/v1/matches/{match_id}/football/config",
        headers=org_headers,
        json={
            "half_duration_minutes": 25,
            "team_a_name": "Lions FC",
            "team_b_name": "Tigers FC",
        },
    )
    assert config_res.status_code == 200

    # Start 1st Half via authoritative clock action
    start_res = await client.post(
        f"/api/v1/matches/{match_id}/football/clock",
        headers=org_headers,
        json={"action": "START"},
    )
    assert start_res.status_code == 200
    assert start_res.json()["clock"]["period"] == "FIRST_HALF"

    # Record Goal for Team A
    goal_res = await client.post(
        f"/api/v1/matches/{match_id}/football/events",
        headers=org_headers,
        json={
            "event_type": "GOAL",
            "team_side": "TEAM_A",
            "player_id": scorer["id"],
            "assist_player_id": assist["id"],
        },
    )
    assert goal_res.status_code == 201
    assert goal_res.json()["team_a_score"] == 1
    assert goal_res.json()["team_b_score"] == 0

    # Record Yellow Card
    card_res = await client.post(
        f"/api/v1/matches/{match_id}/football/events",
        headers=org_headers,
        json={
            "event_type": "YELLOW_CARD",
            "team_side": "TEAM_A",
            "player_id": scorer["id"],
        },
    )
    assert card_res.status_code == 201


# -------------------------------------------------------------
# Scenario 8: Notifications Lifecycle
# -------------------------------------------------------------
@pytest.mark.asyncio
async def test_scenario_8_notifications_lifecycle(client: AsyncClient):
    user, _, headers = await create_test_user(client, "notif.user@test.com", "Notif User")

    # Fetch initial notifications
    n_res = await client.get("/api/v1/notifications", headers=headers)
    assert n_res.status_code == 200
    assert "items" in n_res.json()
    assert "unread_count" in n_res.json()

    # Check unread count endpoint
    unread_res = await client.get("/api/v1/notifications/unread-count", headers=headers)
    assert unread_res.status_code == 200
    assert "unread_count" in unread_res.json()

    # Mark all notifications as read
    mark_res = await client.post("/api/v1/notifications/mark-all-read", headers=headers)
    assert mark_res.status_code == 200


# -------------------------------------------------------------
# Scenario 9: Beta Feedback & Health Check
# -------------------------------------------------------------
@pytest.mark.asyncio
async def test_scenario_9_beta_feedback_and_health(client: AsyncClient):
    # Top-level and API health checks
    h1 = await client.get("/health")
    assert h1.status_code == 200
    assert h1.json()["status"] == "ok"

    h2 = await client.get("/api/v1/health")
    assert h2.status_code == 200
    assert h2.json()["status"] == "ok"

    # Submit Beta Feedback
    fb_res = await client.post(
        "/api/v1/feedback",
        json={
            "category": "SUGGESTION",
            "title": "Add WhatsApp Match Share",
            "message": "It would be great to invite friends via WhatsApp directly with a 1-click link.",
            "contact_email": "e2e.tester@friendlyneighbour.com",
        },
    )
    assert fb_res.status_code == 201
    assert fb_res.json()["title"] == "Add WhatsApp Match Share"
