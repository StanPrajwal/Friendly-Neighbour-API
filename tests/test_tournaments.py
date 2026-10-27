import pytest
from httpx import AsyncClient

from app.modules.tournaments.models import TournamentFormat
from app.modules.tournaments.planner import check_capacity, pool_sizes
from app.modules.tournaments.schemas import CapacityCheck


async def _user(client: AsyncClient, email: str, name: str, phone: str | None = None) -> dict:
    body = {"email": email, "password": "Password123!", "full_name": name}
    if phone:
        body["phone"] = phone
    res = await client.post("/api/v1/auth/register", json=body)
    h = {"Authorization": f"Bearer {res.json()['access_token']}"}
    me = (await client.get("/api/v1/users/me", headers=h)).json()
    return {"id": me["id"], "h": h}


async def _tournament(client: AsyncClient, org: dict, open_now: bool = True, **overrides) -> dict:
    cricket = next(s["id"] for s in (await client.get("/api/v1/sports")).json() if s["slug"] == "cricket")
    body = {
        "name": "Koramangala Box Cricket Cup",
        "sport_id": cricket,
        "city": "Bengaluru",
        "start_date": "2026-12-05",
        "end_date": "2026-12-06",
        "match_format": "Box Cricket, 6 overs",
        "format": "POOLS_KNOCKOUT",
        "pool_count": 2,
        "advance_per_pool": 2,
        "team_cap": 2,
        "roster_min": 3,
        "roster_max": 4,
        **overrides,
    }
    res = await client.post("/api/v1/tournaments", headers=org["h"], json=body)
    assert res.status_code == 201, res.text
    t = res.json()
    if open_now:
        res = await client.post(f"/api/v1/tournaments/{t['id']}/status", headers=org["h"], json={"status": "REGISTRATION_OPEN"})
        assert res.status_code == 200, res.text
        t = res.json()
    return t


async def _register(client: AsyncClient, t: dict, captain: dict, name: str, players: str | None = None):
    body = {"name": name}
    if players is not None:
        body["players"] = players
    return await client.post(f"/api/v1/tournaments/{t['id']}/teams", headers=captain["h"], json=body)


# --- Capacity planner ---

def test_pools_stay_balanced():
    assert pool_sizes(30, 7) == [5, 5, 4, 4, 4, 4, 4]
    assert pool_sizes(30, 6) == [5] * 6
    assert pool_sizes(3, 5) == [1, 1, 1]  # never more pools than teams


def test_capacity_counts_matches_and_says_when_it_does_not_fit():
    big = check_capacity(CapacityCheck(
        teams=100, format=TournamentFormat.POOLS_KNOCKOUT, pool_count=25, advance_per_pool=2,
        grounds=4, match_days=3, slots_per_day=6,
    ))
    assert big.pool_matches == 150  # 25 pools of 4 x 6 matches
    assert big.knockout_teams == 50 and big.knockout_matches == 49
    assert big.matches_needed == 199
    assert big.slots_available == 72 and big.fits is False
    assert any("bye" in n for n in big.notes) and any("Short by 127" in n for n in big.notes)

    league = check_capacity(CapacityCheck(teams=6, format=TournamentFormat.LEAGUE))
    assert league.matches_needed == 15 + 1  # everyone plays everyone, then the final
    assert league.fits is None  # no grounds or days given yet
    assert league.suggested.format == TournamentFormat.LEAGUE

    one_pool = check_capacity(CapacityCheck(teams=6, format=TournamentFormat.POOLS_KNOCKOUT, pool_count=1, advance_per_pool=2))
    assert one_pool.pool_sizes == [6] and one_pool.matches_needed == 16

    knockout = check_capacity(CapacityCheck(teams=16, format=TournamentFormat.KNOCKOUT, grounds=2, match_days=1, slots_per_day=8))
    assert knockout.matches_needed == 15 and knockout.fits is True


@pytest.mark.asyncio
async def test_capacity_endpoint_needs_no_login(client: AsyncClient):
    res = await client.post("/api/v1/tournaments/capacity-check", json={"teams": 30, "format": "POOLS_KNOCKOUT", "pool_count": 6})
    assert res.status_code == 200
    assert res.json()["pool_sizes"] == [5] * 6


# --- Setup and status ---

@pytest.mark.asyncio
async def test_setup_and_registration_window(client: AsyncClient):
    org = await _user(client, "org@cup.com", "Cup Organizer")
    captain = await _user(client, "cap@cup.com", "Captain One")
    draft = await _tournament(client, org, open_now=False)
    assert draft["status"] == "DRAFT" and draft["registration_open"] is False and draft["is_organizer"] is True

    assert (await _register(client, draft, captain, "Strikers")).status_code == 400  # not open yet
    bad = await client.post(f"/api/v1/tournaments/{draft['id']}/status", headers=org["h"], json={"status": "REGISTRATION_CLOSED"})
    assert bad.status_code == 400
    assert (await client.post(
        f"/api/v1/tournaments/{draft['id']}/status", headers=captain["h"], json={"status": "REGISTRATION_OPEN"}
    )).status_code == 403

    opened = (await client.post(
        f"/api/v1/tournaments/{draft['id']}/status", headers=org["h"], json={"status": "REGISTRATION_OPEN"}
    )).json()
    public = (await client.get(f"/api/v1/tournaments/{draft['id']}")).json()
    assert public["registration_open"] is True and public["spots_left"] == 2 and public["is_organizer"] is False
    assert public["organizer_name"] == "Cup Organizer"
    assert any(t["id"] == opened["id"] for t in (await client.get("/api/v1/tournaments")).json())

    # Pools are optional: switching to one pool is fine; bad dates are refused
    one_pool = await client.put(f"/api/v1/tournaments/{draft['id']}", headers=org["h"], json={"pool_count": 1})
    assert one_pool.status_code == 200 and one_pool.json()["pool_count"] == 1
    assert (await client.put(
        f"/api/v1/tournaments/{draft['id']}", headers=org["h"], json={"end_date": "2026-12-01"}
    )).status_code == 422

    mine = (await client.get("/api/v1/tournaments/mine", headers=org["h"])).json()
    assert [t["id"] for t in mine] == [draft["id"]]


@pytest.mark.asyncio
async def test_guests_cannot_organize_or_captain(client: AsyncClient):
    org = await _user(client, "org2@cup.com", "Organizer Two")
    t = await _tournament(client, org)
    sports = (await client.get("/api/v1/sports")).json()
    m = (await client.post("/api/v1/matches", headers=org["h"], json={
        "title": "Any match", "sport_id": sports[0]["id"], "match_format": "Box", "team_size": 5,
        "total_slots": 10, "venue_name": "Ground", "scheduled_start_time": "2026-12-01T06:00:00Z",
    })).json()
    guest = (await client.post(f"/api/v1/matches/{m['id']}/guest-join", json={"full_name": "Guest Person"})).json()
    gh = {"Authorization": f"Bearer {guest['tokens']['access_token']}"}

    res = await client.post(f"/api/v1/tournaments/{t['id']}/teams", headers=gh, json={"name": "Guest XI"})
    assert res.status_code == 400 and res.json()["error"]["code"] == "CAPTAIN_ACCOUNT_REQUIRED"
    res = await client.post("/api/v1/tournaments", headers=gh, json={})
    assert res.status_code in (400, 422)


# --- Registration, cap and waitlist ---

@pytest.mark.asyncio
async def test_cap_waitlist_and_withdrawal_promotes_next_team(client: AsyncClient):
    org = await _user(client, "org3@cup.com", "Organizer Three")
    caps = [await _user(client, f"c{i}@cup.com", f"Captain {i}") for i in range(3)]
    t = await _tournament(client, org)

    teams = []
    for i, cap in enumerate(caps):
        res = await _register(client, t, cap, f"Team {i}")
        assert res.status_code == 201, res.text
        assert res.json()["team"]["status"] == "PENDING"
        teams.append(res.json()["team"])

    assert (await _register(client, t, caps[0], "Another")).status_code == 409  # one team per captain
    dup = await _register(client, t, await _user(client, "c9@cup.com", "Captain 9"), "team 0")
    assert dup.status_code == 409  # names are unique, ignoring case

    # Pending teams are private: the public sees none yet, the organizer sees all
    assert (await client.get(f"/api/v1/tournaments/{t['id']}/teams")).json() == []
    assert len((await client.get(f"/api/v1/tournaments/{t['id']}/teams", headers=org["h"])).json()) == 3
    assert (await client.get(f"/api/v1/tournaments/{t['id']}/teams/{teams[0]['id']}")).status_code == 404

    statuses = []
    for team in teams:
        res = await client.put(
            f"/api/v1/tournaments/{t['id']}/teams/{team['id']}/status", headers=org["h"], json={"status": "APPROVED"}
        )
        statuses.append(res.json()["status"])
    assert statuses == ["APPROVED", "APPROVED", "WAITLIST"]
    listed = {x["id"]: x for x in (await client.get(f"/api/v1/tournaments/{t['id']}/teams")).json()}
    assert listed[teams[2]["id"]]["waitlist_position"] == 1

    res = await client.post(f"/api/v1/tournaments/{t['id']}/teams/{teams[0]['id']}/withdraw", headers=caps[0]["h"])
    assert res.json()["status"] == "WITHDRAWN"
    listed = {x["id"]: x for x in (await client.get(f"/api/v1/tournaments/{t['id']}/teams")).json()}
    assert listed[teams[2]["id"]]["status"] == "APPROVED"  # moved up from the waitlist
    notes = (await client.get("/api/v1/notifications", headers=caps[2]["h"])).json()["items"]
    assert any("moved up from the waitlist" in n["message"] for n in notes)

    # Someone else can't withdraw a team
    res = await client.post(f"/api/v1/tournaments/{t['id']}/teams/{teams[1]['id']}/withdraw", headers=caps[2]["h"])
    assert res.status_code == 403


@pytest.mark.asyncio
async def test_auto_approve_and_raising_the_cap(client: AsyncClient):
    org = await _user(client, "org4@cup.com", "Organizer Four")
    t = await _tournament(client, org, auto_approve=True, team_cap=2)
    results = []
    for i in range(3):
        cap = await _user(client, f"auto{i}@cup.com", f"Auto Captain {i}")
        results.append((await _register(client, t, cap, f"Auto {i}")).json()["team"])
    assert [r["status"] for r in results] == ["APPROVED", "APPROVED", "WAITLIST"]

    res = await client.put(f"/api/v1/tournaments/{t['id']}", headers=org["h"], json={"team_cap": 3})
    assert res.json()["counts"] == {"approved": 3, "pending": 0, "waitlist": 0}
    # ...but the cap can't drop below the teams already in
    res = await client.put(f"/api/v1/tournaments/{t['id']}", headers=org["h"], json={"team_cap": 2})
    assert res.status_code == 400 and res.json()["error"]["code"] == "CAP_BELOW_APPROVED"


# --- Rosters ---

@pytest.mark.asyncio
async def test_roster_paste_rules_and_privacy(client: AsyncClient):
    org = await _user(client, "org5@cup.com", "Organizer Five")
    known = await _user(client, "known@cup.com", "Known Player", phone="98000 00001")  # stored as typed
    cap_a = await _user(client, "capa@cup.com", "Captain A")
    cap_b = await _user(client, "capb@cup.com", "Captain B")
    t = await _tournament(client, org, auto_approve=True, roster_max=4)

    res = await _register(client, t, cap_a, "Alpha", players="Ravi Kumar, +91 98765 43210\nArjun\nKiran, not-a-phone\n")
    body = res.json()
    assert [p["display_name"] for p in body["players"]["added"]] == ["Ravi Kumar", "Arjun"]
    assert body["players"]["skipped"] == ["'Kiran, not-a-phone': couldn't read the phone number"]
    team_a = body["team"]
    assert team_a["player_count"] == 3 and team_a["roster_complete"] is True  # captain counts
    assert team_a["players"][0]["is_captain"] is True

    url = f"/api/v1/tournaments/{t['id']}/teams/{team_a['id']}/players"
    res = (await client.post(url, headers=cap_a["h"], json={"text": "Arjun\nSomeone Known, +919800000001\nFifth Player"})).json()
    assert res["skipped"][0] == "Arjun: already in this team"
    linked = res["added"][0]
    assert linked["user_id"] == known["id"] and linked["claimed"] is True  # already uses the app
    assert res["skipped"][-1] == "Fifth Player: roster is full (max 4)"

    team_b = (await _register(client, t, cap_b, "Bravo", players="Ravi Kumar\nDup Phone, 9876543210")).json()
    assert team_b["players"]["warnings"] == ["Ravi Kumar: a player with the same name is in Alpha"]
    assert team_b["players"]["skipped"] == ["Dup Phone: that phone number is already in Alpha"]

    # Names are public, phone numbers only for the captain and organizer
    public = (await client.get(f"/api/v1/tournaments/{t['id']}/teams/{team_a['id']}")).json()
    assert {p["phone"] for p in public["players"]} == {None}
    own = (await client.get(f"/api/v1/tournaments/{t['id']}/teams/{team_a['id']}", headers=cap_a["h"])).json()
    assert "+919876543210" in {p["phone"] for p in own["players"]}

    captain_row = next(p for p in own["players"] if p["is_captain"])
    arjun = next(p for p in own["players"] if p["display_name"] == "Arjun")
    assert (await client.delete(f"{url}/{captain_row['id']}", headers=cap_a["h"])).status_code == 400
    assert (await client.delete(f"{url}/{arjun['id']}", headers=cap_b["h"])).status_code == 403
    assert (await client.delete(f"{url}/{arjun['id']}", headers=cap_a["h"])).status_code == 204

    ravi = next(p for p in own["players"] if p["display_name"] == "Ravi Kumar")
    res = await client.patch(f"{url}/{ravi['id']}", headers=cap_a["h"], json={"is_vice_captain": True, "jersey_number": 7})
    vcs = [p for p in res.json()["players"] if p["is_vice_captain"]]
    assert [(p["display_name"], p["jersey_number"]) for p in vcs] == [("Ravi Kumar", 7)]


@pytest.mark.asyncio
async def test_player_claims_profile_from_captains_link(client: AsyncClient):
    org = await _user(client, "org6@cup.com", "Organizer Six")
    cap = await _user(client, "cap6@cup.com", "Captain Six")
    t = await _tournament(client, org, auto_approve=True)
    team = (await _register(client, t, cap, "Claimers", players="Neha Singh")).json()
    neha = team["players"]["added"][0]
    assert neha["claimed"] is False
    base = f"/api/v1/tournaments/{t['id']}/teams/{team['team']['id']}/players"

    assert (await client.post(f"{base}/{neha['id']}/claim-link", headers=org["h"])).status_code == 200
    link = (await client.post(f"{base}/{neha['id']}/claim-link", headers=cap["h"])).json()
    token = link["token"]

    # The link itself never signs anyone in
    assert (await client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"})).status_code == 401

    res = await client.post("/api/v1/auth/claim-profile", json={"token": token, "email": "neha@example.com", "password": "Password123!"})
    assert res.status_code == 200, res.text
    me = (await client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {res.json()['access_token']}"})).json()
    assert me["id"] == neha["user_id"] and me["is_guest"] is False and me["email"] == "neha@example.com"

    again = await client.post("/api/v1/auth/claim-profile", json={"token": token, "email": "x@example.com", "password": "Password123!"})
    assert again.status_code == 400
    assert (await client.post(f"{base}/{neha['id']}/claim-link", headers=cap["h"])).status_code == 400
    bad = await client.post("/api/v1/auth/claim-profile", json={"token": "not-a-real-token", "email": "y@example.com", "password": "Password123!"})
    assert bad.status_code == 400

    roster = (await client.get(f"/api/v1/tournaments/{t['id']}/teams/{team['team']['id']}")).json()["players"]
    assert next(p for p in roster if p["user_id"] == neha["user_id"])["claimed"] is True


def test_phone_numbers_typed_differently_match():
    from app.modules.tournaments.service import normalize_phone

    forms = ["+91 98765 43210", "98765-43210", "098765 43210", "919876543210", "(98765) 43210"]
    assert {normalize_phone(f) for f in forms} == {"+919876543210"}
    assert normalize_phone("+44 7700 900123") == "+447700900123"
    assert normalize_phone("call me") is None and normalize_phone("123") is None
