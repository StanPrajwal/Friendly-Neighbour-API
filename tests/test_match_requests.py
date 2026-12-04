from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import update

from app.modules.match_requests import service as request_service
from app.modules.match_requests.models import MatchRequest
from app.modules.match_requests.service import availability_slot, distance_band


def _next_tuesday_morning() -> str:
    """A Tuesday 11:30 IST at least a week ahead -> a weekday-morning game that is always in the future."""
    day = datetime.now(timezone.utc).date() + timedelta(days=7)
    day += timedelta(days=(1 - day.weekday()) % 7)
    return f"{day.isoformat()}T06:00:00Z"


MATCH_START = _next_tuesday_morning()
VENUE = (12.9352, 77.6245)  # Koramangala


async def _user(client: AsyncClient, email: str, name: str) -> dict:
    res = await client.post(
        "/api/v1/auth/register", json={"email": email, "password": "Password123!", "full_name": name}
    )
    h = {"Authorization": f"Bearer {res.json()['access_token']}"}
    me = (await client.get("/api/v1/users/me", headers=h)).json()
    return {"id": me["id"], "h": h}


async def _cricket_id(client: AsyncClient) -> str:
    return next(s["id"] for s in (await client.get("/api/v1/sports")).json() if s["slug"] == "cricket")


async def _findable(client: AsyncClient, p: dict, sport_id: str, **settings) -> None:
    tags = settings.pop("tags", [])
    skill = settings.pop("skill", "INTERMEDIATE")
    res = await client.put(
        "/api/v1/users/me/profile",
        headers=p["h"],
        json={
            "is_discoverable": True,
            "sport_preferences": [{"sport_id": sport_id, "skill_level": skill, "strength_tags": tags}],
            **settings,
        },
    )
    assert res.status_code == 200, res.text


async def _match(client: AsyncClient, org: dict, sport_id: str, total_slots: int = 10) -> str:
    res = await client.post(
        "/api/v1/matches",
        headers=org["h"],
        json={
            "title": "Tuesday Box Cricket",
            "sport_id": sport_id,
            "match_format": "Box Cricket",
            "team_size": 5,
            "total_slots": total_slots,
            "venue_name": "Koramangala Turf",
            "city": "Bengaluru",
            "latitude": VENUE[0],
            "longitude": VENUE[1],
            "skill_level": "INTERMEDIATE",
            "scheduled_start_time": MATCH_START,
        },
    )
    assert res.status_code == 201, res.text
    return res.json()["id"]


@pytest.fixture
async def world(client: AsyncClient):
    sport = await _cricket_id(client)
    org = await _user(client, "org@req.com", "Organizer")
    near = await _user(client, "near@req.com", "Near Pacer")
    same_city = await _user(client, "city@req.com", "City Opener")
    hidden = await _user(client, "hidden@req.com", "Hidden Player")
    far = await _user(client, "far@req.com", "Mumbai Player")

    await _findable(
        client, near, sport, tags=["fast_bowler", "finisher"], city="Bengaluru",
        home_lat=12.9441, home_lng=77.6262, availability=["WEEKDAY_MORNING"], area_label="Koramangala 5th Block",
    )
    await _findable(client, same_city, sport, tags=["opener"], city="bengaluru")
    await _findable(client, far, sport, tags=["fast_bowler"], city="Mumbai", home_lat=19.07, home_lng=72.87)
    # hidden plays cricket but never opted in
    await client.put(
        "/api/v1/users/me/profile", headers=hidden["h"],
        json={"city": "Bengaluru", "sport_preferences": [{"sport_id": sport, "strength_tags": ["spinner"]}]},
    )
    match_id = await _match(client, org, sport)
    return {"sport": sport, "org": org, "near": near, "city": same_city, "hidden": hidden, "far": far, "match": match_id}


@pytest.mark.asyncio
async def test_profile_saves_strengths_and_keeps_home_location_private(client: AsyncClient, world):
    w = world
    me = (await client.get("/api/v1/users/me/profile", headers=w["near"]["h"])).json()
    assert me["is_discoverable"] is True
    assert (me["home_lat"], me["home_lng"]) == (12.94, 77.63)  # rounded to ~1 km
    assert me["sport_preferences"][0]["strength_tags"] == ["fast_bowler", "finisher"]
    assert me["availability"] == ["WEEKDAY_MORNING"]

    # Other people never see the location, even through a match roster
    await client.post(f"/api/v1/matches/{w['match']}/join", headers=w["near"]["h"])
    roster = (await client.get(f"/api/v1/matches/{w['match']}")).json()["participants"]
    near_public = next(p for p in roster if p["user_id"] == w["near"]["id"])["user"]["profile"]
    assert "home_lat" not in near_public and "home_lng" not in near_public
    assert near_public["area_label"] == "Koramangala 5th Block"

    tags = (await client.get("/api/v1/sports/cricket/strength-tags")).json()
    assert {"key": "fast_bowler", "label": "Fast bowler"} in tags
    assert (await client.get("/api/v1/sports/chess/strength-tags")).status_code == 404

    bad_tag = await client.put(
        "/api/v1/users/me/profile", headers=w["city"]["h"],
        json={"sport_preferences": [{"sport_id": w["sport"], "strength_tags": ["goalkeeper"]}]},
    )
    assert bad_tag.status_code == 400
    too_many = await client.put(
        "/api/v1/users/me/profile", headers=w["city"]["h"],
        json={"sport_preferences": [{"sport_id": w["sport"], "strength_tags": ["opener", "anchor", "finisher", "spinner"]}]},
    )
    assert too_many.status_code == 422

    guest = (await client.post(f"/api/v1/matches/{w['match']}/guest-join", json={"full_name": "Guest"})).json()
    guest_h = {"Authorization": f"Bearer {guest['tokens']['access_token']}"}
    res = await client.put("/api/v1/users/me/profile", headers=guest_h, json={"is_discoverable": True})
    assert res.status_code == 400


@pytest.mark.asyncio
async def test_find_players_ranks_nearby_fits_first_and_respects_opt_in(client: AsyncClient, world):
    w = world
    url = f"/api/v1/matches/{w['match']}/find-players"
    cards = (await client.get(url, headers=w["org"]["h"])).json()
    names = [c["full_name"] for c in cards]
    assert names == ["Near Pacer", "City Opener"]  # hidden never opted in, Mumbai is too far

    near = cards[0]
    assert near["distance_band"] == "<2 km"
    assert near["available_at_match_time"] is True
    assert near["area_label"] == "Koramangala 5th Block"
    assert "home_lat" not in near and "email" not in near and "phone" not in near
    assert cards[1]["distance_band"] is None  # no saved location, matched on city

    only_bowlers = (await client.get(url, headers=w["org"]["h"], params={"tags": ["fast_bowler", "spinner"]})).json()
    assert [c["full_name"] for c in only_bowlers] == ["Near Pacer"]
    within_5km = (await client.get(url, headers=w["org"]["h"], params={"max_distance_km": 5})).json()
    assert [c["full_name"] for c in within_5km] == ["Near Pacer"]
    assert (await client.get(url, headers=w["org"]["h"], params={"min_rating": 6})).json() == []  # nobody rated yet

    assert (await client.get(url, headers=w["near"]["h"])).status_code == 403

    # Players already in the match drop out of the results
    await client.post(f"/api/v1/matches/{w['match']}/join", headers=w["near"]["h"])
    names = [c["full_name"] for c in (await client.get(url, headers=w["org"]["h"])).json()]
    assert names == ["City Opener"]


@pytest.mark.asyncio
async def test_send_accept_and_decline(client: AsyncClient, world):
    w = world
    send = await client.post(
        f"/api/v1/matches/{w['match']}/requests",
        headers=w["org"]["h"],
        json={"player_ids": [w["near"]["id"], w["city"]["id"], w["hidden"]["id"]], "message": "Need a bowler!"},
    )
    assert send.status_code == 201, send.text
    body = send.json()
    assert {r["player_id"] for r in body["sent"]} == {w["near"]["id"], w["city"]["id"]}
    assert body["skipped"] == [{"player_id": w["hidden"]["id"], "reason": "Not accepting match requests"}]
    assert body["sent"][0]["match_title"] == "Tuesday Box Cricket"

    again = (await client.post(
        f"/api/v1/matches/{w['match']}/requests", headers=w["org"]["h"], json={"player_ids": [w["near"]["id"]]}
    )).json()
    assert again["skipped"][0]["reason"] == "Already requested"

    cards = (await client.get(f"/api/v1/matches/{w['match']}/find-players", headers=w["org"]["h"])).json()
    assert {c["request_status"] for c in cards} == {"PENDING"}

    inbox = (await client.get("/api/v1/match-requests/me", headers=w["near"]["h"])).json()
    assert len(inbox) == 1 and inbox[0]["message"] == "Need a bowler!" and inbox[0]["organizer_name"] == "Organizer"
    notes = (await client.get("/api/v1/notifications", headers=w["near"]["h"])).json()
    assert any(n["type"] == "MATCH_REQUEST" for n in notes["items"])

    accepted = await client.put(
        f"/api/v1/match-requests/{inbox[0]['id']}", headers=w["near"]["h"], json={"status": "ACCEPTED"}
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["resulting_participant_status"] == "CONFIRMED"
    roster = (await client.get(f"/api/v1/matches/{w['match']}")).json()["participants"]
    assert any(p["user_id"] == w["near"]["id"] and p["status"] == "CONFIRMED" for p in roster)

    city_req = (await client.get("/api/v1/match-requests/me", headers=w["city"]["h"])).json()[0]
    declined = await client.put(
        f"/api/v1/match-requests/{city_req['id']}", headers=w["city"]["h"],
        json={"status": "DECLINED", "decline_reason": "TOO_FAR"},
    )
    assert declined.json()["status"] == "DECLINED"

    sent = {r["player_id"]: r for r in (await client.get(f"/api/v1/matches/{w['match']}/requests", headers=w["org"]["h"])).json()}
    assert sent[w["near"]["id"]]["status"] == "ACCEPTED"
    assert sent[w["city"]["id"]]["decline_reason"] == "TOO_FAR"
    org_notes = (await client.get("/api/v1/notifications", headers=w["org"]["h"])).json()["items"]
    assert {"MATCH_REQUEST_ACCEPTED", "MATCH_REQUEST_DECLINED"} <= {n["type"] for n in org_notes}

    # No means no for this match
    resend = (await client.post(
        f"/api/v1/matches/{w['match']}/requests", headers=w["org"]["h"], json={"player_ids": [w["city"]["id"]]}
    )).json()
    assert resend["skipped"][0]["reason"] == "Already declined this match"
    # Someone else's request can't be answered
    other = await client.put(f"/api/v1/match-requests/{city_req['id']}", headers=w["near"]["h"], json={"status": "ACCEPTED"})
    assert other.status_code == 404


@pytest.mark.asyncio
async def test_accepting_a_full_match_joins_the_waitlist(client: AsyncClient, world):
    w = world
    match_id = await _match(client, w["org"], w["sport"], total_slots=2)  # organizer + 1
    await client.post(
        f"/api/v1/matches/{match_id}/requests", headers=w["org"]["h"],
        json={"player_ids": [w["near"]["id"], w["city"]["id"]]},
    )
    for player, expected in ((w["near"], "CONFIRMED"), (w["city"], "WAITLIST")):
        req = (await client.get("/api/v1/match-requests/me", headers=player["h"])).json()[0]
        res = await client.put(f"/api/v1/match-requests/{req['id']}", headers=player["h"], json={"status": "ACCEPTED"})
        assert res.json()["resulting_participant_status"] == expected


@pytest.mark.asyncio
async def test_cancel_expiry_and_match_cancellation(client: AsyncClient, world, session_factory):
    w = world
    send = lambda ids: client.post(  # noqa: E731
        f"/api/v1/matches/{w['match']}/requests", headers=w["org"]["h"], json={"player_ids": ids}
    )
    req_id = (await send([w["near"]["id"]])).json()["sent"][0]["id"]

    assert (await client.delete(f"/api/v1/matches/{w['match']}/requests/{req_id}", headers=w["org"]["h"])).status_code == 204
    late = await client.put(f"/api/v1/match-requests/{req_id}", headers=w["near"]["h"], json={"status": "ACCEPTED"})
    assert late.status_code == 400

    # A withdrawn request can be sent again (same row)
    assert (await send([w["near"]["id"]])).json()["sent"][0]["id"] == req_id

    async with session_factory() as session:
        await session.execute(
            update(MatchRequest).where(MatchRequest.id == req_id)
            .values(expires_at=datetime.now(timezone.utc) - timedelta(minutes=1))
        )
        await session.commit()
    inbox = (await client.get("/api/v1/match-requests/me", headers=w["near"]["h"])).json()
    assert inbox[0]["status"] == "EXPIRED"
    assert (await client.put(f"/api/v1/match-requests/{req_id}", headers=w["near"]["h"], json={"status": "ACCEPTED"})).status_code == 400

    city_id = (await send([w["city"]["id"]])).json()["sent"][0]["id"]
    await client.post(f"/api/v1/matches/{w['match']}/cancel", headers=w["org"]["h"])
    inbox = (await client.get("/api/v1/match-requests/me", headers=w["city"]["h"])).json()
    assert inbox[0]["id"] == city_id and inbox[0]["status"] == "CANCELLED"
    assert (await send([w["city"]["id"]])).status_code == 400  # match no longer open


@pytest.mark.asyncio
async def test_daily_request_limit(client: AsyncClient, world, monkeypatch):
    w = world
    monkeypatch.setattr(request_service, "MAX_REQUESTS_PER_DAY", 1)
    body = (await client.post(
        f"/api/v1/matches/{w['match']}/requests", headers=w["org"]["h"],
        json={"player_ids": [w["near"]["id"], w["city"]["id"]]},
    )).json()
    assert len(body["sent"]) == 1
    assert body["skipped"][0]["reason"] == "Daily limit of 1 requests reached"


def test_availability_slot_uses_local_time():
    # Sat 06:30 IST is still Friday 01:00 UTC
    assert availability_slot(datetime(2026, 10, 24, 1, 0, tzinfo=timezone.utc)) == "WEEKEND_MORNING"
    assert availability_slot(datetime(2026, 10, 23, 13, 0)) == "WEEKDAY_EVENING"  # naive = UTC, 18:30 IST


def test_distance_is_only_shown_in_bands():
    assert [distance_band(km) for km in (None, 0.4, 3, 7.5, 30)] == [None, "<2 km", "2-5 km", "5-10 km", "10+ km"]
