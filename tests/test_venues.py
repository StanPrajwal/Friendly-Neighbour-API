import pytest
from httpx import AsyncClient


async def get_auth_token(client: AsyncClient, email: str, role: str = "CAPTAIN") -> str:
    reg_resp = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "Password123!",
            "full_name": "Test User",
            "role": role,
        },
    )
    assert reg_resp.status_code == 201
    data = reg_resp.json()
    return data["access_token"]




@pytest.mark.asyncio
async def test_list_seeded_venues(client: AsyncClient):
    resp = await client.get("/api/v1/venues")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) >= 10
    names = [v["name"] for v in data]
    assert "Kanteerava Outdoor Stadium" in names
    assert "Shivaji Park Ground" in names


@pytest.mark.asyncio
async def test_filter_venues_by_city(client: AsyncClient):
    resp = await client.get("/api/v1/venues?city=Bengaluru")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) > 0
    for v in data:
        assert v["city"].lower() == "bengaluru"


@pytest.mark.asyncio
async def test_filter_venues_by_sport(client: AsyncClient):
    resp = await client.get("/api/v1/venues?sport=Cricket")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) > 0
    for v in data:
        assert any("cricket" == s.lower() for s in v["supported_sports"])


@pytest.mark.asyncio
async def test_search_venues_by_keyword(client: AsyncClient):
    resp = await client.get("/api/v1/venues?search=Kanteerava")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) >= 1
    assert data[0]["name"] == "Kanteerava Outdoor Stadium"


@pytest.mark.asyncio
async def test_nearby_ground_discovery_haversine(client: AsyncClient):
    # Center of Bengaluru: lat 12.9716, lon 77.5946
    # Kanteerava is ~0.3 km away from this coordinate
    resp = await client.get("/api/v1/venues?latitude=12.9716&longitude=77.5946&radius_km=5.0")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) > 0
    
    # Verify distance_km is present and sorted ascending
    distances = [v["distance_km"] for v in data]
    assert all(d is not None for d in distances)
    assert all(d <= 5.0 for d in distances)
    assert distances == sorted(distances)

    # First venue should be Kanteerava Stadium (very close to center)
    assert data[0]["name"] == "Kanteerava Outdoor Stadium"
    assert data[0]["distance_km"] < 1.0


@pytest.mark.asyncio
async def test_create_custom_venue(client: AsyncClient):
    token = await get_auth_token(client, "groundcreator@example.com")

    venue_payload = {
        "name": "Koramangala Community Turf",
        "address": "5th Block, 80 Feet Road, Koramangala",
        "city": "Bengaluru",
        "latitude": 12.9340,
        "longitude": 77.6220,
        "supported_sports": ["Cricket", "Football"],
        "amenities": ["Parking", "Floodlights", "Cafeteria"],
        "description": "Custom multi-turf ground suitable for box cricket and 5v5 football.",
    }

    resp = await client.post(
        "/api/v1/venues",
        json=venue_payload,
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201
    created = resp.json()
    assert created["name"] == "Koramangala Community Turf"
    assert created["latitude"] == 12.9340
    assert created["is_verified"] is False
    assert "Floodlights" in created["amenities"]

    # Verify retrieval by ID
    get_resp = await client.get(f"/api/v1/venues/{created['id']}")
    assert get_resp.status_code == 200
    assert get_resp.json()["id"] == created["id"]


@pytest.mark.asyncio
async def test_invalid_coordinate_validation(client: AsyncClient):
    token = await get_auth_token(client, "badcoords@example.com")

    # Latitude out of bounds (> 90)
    resp = await client.post(
        "/api/v1/venues",
        json={
            "name": "Invalid Latitude Ground",
            "address": "Anywhere",
            "city": "Bengaluru",
            "latitude": 95.0,
            "longitude": 77.5,
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 422

    # Longitude out of bounds (< -180)
    resp2 = await client.post(
        "/api/v1/venues",
        json={
            "name": "Invalid Longitude Ground",
            "address": "Anywhere",
            "city": "Bengaluru",
            "latitude": 12.9,
            "longitude": -185.0,
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp2.status_code == 422


@pytest.mark.asyncio
async def test_match_creation_with_venue_link(client: AsyncClient):
    token = await get_auth_token(client, "matchhost@example.com", role="CAPTAIN")


    # Get cricket sport ID
    sports_resp = await client.get("/api/v1/sports")
    sport_id = sports_resp.json()[0]["id"]

    # Pick a seeded venue
    venues_resp = await client.get("/api/v1/venues?search=Kanteerava")
    kanteerava = venues_resp.json()[0]

    match_payload = {
        "title": "Weekend Warriors Cricket League",
        "sport_id": sport_id,
        "match_type": "OPEN_COMMUNITY",
        "match_format": "T20",
        "team_size": 11,
        "total_slots": 22,
        "venue_id": kanteerava["id"],
        "venue_name": kanteerava["name"],
        "venue_address": kanteerava["address"],
        "city": kanteerava["city"],
        "latitude": kanteerava["latitude"],
        "longitude": kanteerava["longitude"],
        "scheduled_start_time": "2026-10-15T10:00:00Z",
        "skill_level": "INTERMEDIATE",
        "rules_or_notes": "Bring white cricket kit and personal bat.",
    }

    create_resp = await client.post(
        "/api/v1/matches",
        json=match_payload,
        headers={"Authorization": f"Bearer {token}"},
    )
    assert create_resp.status_code == 201
    created_match = create_resp.json()
    assert created_match["venue_id"] == kanteerava["id"]
    assert created_match["latitude"] == kanteerava["latitude"]
    assert created_match["longitude"] == kanteerava["longitude"]
    assert created_match["venue"] is not None
    assert created_match["venue"]["name"] == "Kanteerava Outdoor Stadium"
