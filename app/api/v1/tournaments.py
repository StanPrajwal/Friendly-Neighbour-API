import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db, get_optional_current_user
from app.core.exceptions import EntityNotFoundException
from app.modules.tournaments.fixture_service import FixtureService
from app.modules.tournaments.planner import check_capacity
from app.modules.tournaments.schemas import (
    CapacityCheck,
    CapacityResult,
    ClaimLink,
    FixturesCreate,
    FixturesRead,
    FixtureUpdate,
    PlayersAdd,
    PlayersAddResult,
    PlayerUpdate,
    PoolDraw,
    PoolsRead,
    StandingsRead,
    TeamRead,
    TeamRegister,
    TeamRegisterResult,
    TeamStatusChange,
    TournamentCreate,
    TournamentRead,
    TournamentStatusChange,
    TournamentUpdate,
)
from app.modules.tournaments.service import TournamentService
from app.modules.users.models import User

router = APIRouter(prefix="/tournaments", tags=["Tournaments"])


@router.post(
    "/capacity-check",
    response_model=CapacityResult,
    summary="How many matches a format needs, and whether they fit the grounds, days and slots",
)
async def capacity_check(payload: CapacityCheck):
    """Stateless, so the create form can call it as the organizer types."""
    return check_capacity(payload)


@router.post("", response_model=TournamentRead, status_code=status.HTTP_201_CREATED, summary="Create a tournament")
async def create_tournament(
    payload: TournamentCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = TournamentService(db)
    return service.to_read(await service.create(current_user, payload), current_user)


@router.get("", response_model=List[TournamentRead], summary="Tournaments open to the public")
async def list_tournaments(
    city: Optional[str] = Query(None, max_length=128),
    sport_id: Optional[uuid.UUID] = Query(None),
    viewer: Optional[User] = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = TournamentService(db)
    return [service.to_read(t, viewer) for t in await service.list_public(city, sport_id)]


@router.get("/mine", response_model=List[TournamentRead], summary="Tournaments I organize or play in")
async def my_tournaments(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = TournamentService(db)
    return [service.to_read(t, current_user) for t in await service.list_mine(current_user)]


@router.get("/{tournament_id}", response_model=TournamentRead, summary="Tournament details (the registration page)")
async def get_tournament(
    tournament_id: uuid.UUID,
    viewer: Optional[User] = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = TournamentService(db)
    return service.to_read(await service.get_or_404(tournament_id), viewer)


@router.put("/{tournament_id}", response_model=TournamentRead, summary="Edit settings (organizer)")
async def update_tournament(
    tournament_id: uuid.UUID,
    payload: TournamentUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = TournamentService(db)
    return service.to_read(await service.update(current_user, tournament_id, payload), current_user)


@router.post(
    "/{tournament_id}/status",
    response_model=TournamentRead,
    summary="Open or close registration, or cancel (organizer)",
)
async def change_tournament_status(
    tournament_id: uuid.UUID,
    payload: TournamentStatusChange,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = TournamentService(db)
    return service.to_read(await service.change_status(current_user, tournament_id, payload), current_user)


# --- Teams ---
@router.get("/{tournament_id}/teams", response_model=List[TeamRead], summary="Teams (organizer sees every status)")
async def list_teams(
    tournament_id: uuid.UUID,
    viewer: Optional[User] = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = TournamentService(db)
    tournament = await service.get_or_404(tournament_id)
    return [service.team_read(tournament, t, viewer, with_players=False) for t in service.visible_teams(tournament, viewer)]


@router.post(
    "/{tournament_id}/teams",
    response_model=TeamRegisterResult,
    status_code=status.HTTP_201_CREATED,
    summary="Register a team as its captain (optionally with the squad pasted in)",
)
async def register_team(
    tournament_id: uuid.UUID,
    payload: TeamRegister,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = TournamentService(db)
    team, players = await service.register_team(current_user, tournament_id, payload)
    tournament = await service.get_or_404(tournament_id)
    return TeamRegisterResult(team=service.team_read(tournament, team, current_user, with_players=True), players=players)


@router.get("/{tournament_id}/teams/{team_id}", response_model=TeamRead, summary="A team and its roster")
async def get_team(
    tournament_id: uuid.UUID,
    team_id: uuid.UUID,
    viewer: Optional[User] = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = TournamentService(db)
    tournament = await service.get_or_404(tournament_id)
    team = await service.get_team_or_404(tournament, team_id)
    if team not in service.visible_teams(tournament, viewer):
        # Pending, rejected and withdrawn teams are private to their captain and the organizer
        raise EntityNotFoundException("Team", team_id)
    return service.team_read(tournament, team, viewer, with_players=True)


@router.put("/{tournament_id}/teams/{team_id}/status", response_model=TeamRead, summary="Approve or reject (organizer)")
async def set_team_status(
    tournament_id: uuid.UUID,
    team_id: uuid.UUID,
    payload: TeamStatusChange,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Approving past the team cap puts the team on the waitlist."""
    service = TournamentService(db)
    team = await service.set_team_status(current_user, tournament_id, team_id, payload)
    return service.team_read(await service.get_or_404(tournament_id), team, current_user, with_players=False)


@router.post("/{tournament_id}/teams/{team_id}/withdraw", response_model=TeamRead, summary="Withdraw a team")
async def withdraw_team(
    tournament_id: uuid.UUID,
    team_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """The first waitlisted team moves up into the freed spot."""
    service = TournamentService(db)
    team = await service.withdraw_team(current_user, tournament_id, team_id)
    return service.team_read(await service.get_or_404(tournament_id), team, current_user, with_players=False)


# --- Rosters ---
@router.post(
    "/{tournament_id}/teams/{team_id}/players",
    response_model=PlayersAddResult,
    status_code=status.HTTP_201_CREATED,
    summary="Add players by pasting names, one per line ('Name' or 'Name, phone')",
)
async def add_players(
    tournament_id: uuid.UUID,
    team_id: uuid.UUID,
    payload: PlayersAdd,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Players don't need accounts: each name becomes a profile they can claim later."""
    service = TournamentService(db)
    return await service.add_players(current_user, tournament_id, team_id, payload)


@router.patch(
    "/{tournament_id}/teams/{team_id}/players/{player_id}",
    response_model=TeamRead,
    summary="Set a jersey number or the vice-captain",
)
async def update_player(
    tournament_id: uuid.UUID,
    team_id: uuid.UUID,
    player_id: uuid.UUID,
    payload: PlayerUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = TournamentService(db)
    team = await service.update_player(current_user, tournament_id, team_id, player_id, payload)
    return service.team_read(await service.get_or_404(tournament_id), team, current_user, with_players=True)


@router.delete(
    "/{tournament_id}/teams/{team_id}/players/{player_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a player",
)
async def remove_player(
    tournament_id: uuid.UUID,
    team_id: uuid.UUID,
    player_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = TournamentService(db)
    await service.remove_player(current_user, tournament_id, team_id, player_id)


@router.post(
    "/{tournament_id}/teams/{team_id}/players/{player_id}/claim-link",
    response_model=ClaimLink,
    summary="A link the captain sends a player to claim their profile and stats",
)
async def player_claim_link(
    tournament_id: uuid.UUID,
    team_id: uuid.UUID,
    player_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = TournamentService(db)
    return await service.claim_link(current_user, tournament_id, team_id, player_id)


# --- Pools, fixtures and tables (T1 week 2) ---
@router.get("/{tournament_id}/pools", response_model=PoolsRead, summary="Pools and the teams in each")
async def get_pools(
    tournament_id: uuid.UUID,
    viewer: Optional[User] = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = TournamentService(db)
    tournament = await service.get_or_404(tournament_id)
    return await FixtureService(db).pools(tournament, service.is_organizer(tournament, viewer))


@router.post("/{tournament_id}/pools/draw", response_model=PoolsRead, summary="Draw the pools (organizer)")
async def draw_pools(
    tournament_id: uuid.UUID,
    payload: PoolDraw,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """RANDOM, SEEDED (organizer seeds, then player ratings, dealt in a snake) or MANUAL. Can be redone until fixtures are out."""
    service = TournamentService(db)
    tournament = await service.get_or_404(tournament_id)
    service.require_organizer(tournament, current_user)
    fixtures = FixtureService(db)
    await fixtures.draw(tournament, payload)
    return await fixtures.pools(await service.get_or_404(tournament_id), True)


@router.get("/{tournament_id}/fixtures", response_model=FixturesRead, summary="Fixtures with scores and results")
async def list_fixtures(tournament_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    tournament = await TournamentService(db).get_or_404(tournament_id)
    return await FixtureService(db).list_fixtures(tournament)


@router.post(
    "/{tournament_id}/fixtures",
    response_model=FixturesRead,
    status_code=status.HTTP_201_CREATED,
    summary="Make the pool fixtures and schedule them (organizer)",
)
async def create_fixtures(
    tournament_id: uuid.UUID,
    payload: FixturesCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Everyone in a pool plays everyone once. Each fixture becomes a match both rosters are in."""
    service = TournamentService(db)
    tournament = await service.get_or_404(tournament_id)
    service.require_organizer(tournament, current_user)
    fixtures = FixtureService(db)
    warnings = await fixtures.create_fixtures(tournament, payload)
    result = await fixtures.list_fixtures(await service.get_or_404(tournament_id))
    result.warnings = warnings
    return result


@router.delete(
    "/{tournament_id}/fixtures",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Clear the fixtures before any is played (organizer)",
)
async def clear_fixtures(
    tournament_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = TournamentService(db)
    tournament = await service.get_or_404(tournament_id)
    service.require_organizer(tournament, current_user)
    await FixtureService(db).clear_fixtures(tournament)


@router.patch(
    "/{tournament_id}/fixtures/{fixture_id}",
    response_model=FixturesRead,
    summary="Move a fixture to another time or ground (organizer)",
)
async def update_fixture(
    tournament_id: uuid.UUID,
    fixture_id: uuid.UUID,
    payload: FixtureUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = TournamentService(db)
    tournament = await service.get_or_404(tournament_id)
    service.require_organizer(tournament, current_user)
    fixtures = FixtureService(db)
    await fixtures.update_fixture(tournament, fixture_id, payload)
    return await fixtures.list_fixtures(tournament)


@router.get("/{tournament_id}/standings", response_model=StandingsRead, summary="Points table for each pool")
async def get_standings(tournament_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    tournament = await TournamentService(db).get_or_404(tournament_id)
    return await FixtureService(db).standings(tournament)
