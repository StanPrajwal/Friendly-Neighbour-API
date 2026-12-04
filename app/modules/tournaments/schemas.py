import uuid
from datetime import date, datetime
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.modules.tournaments.models import (
    FixtureStage,
    TieResolution,
    TournamentFormat,
    TournamentStatus,
    TournamentTeamStatus,
)
from app.modules.users.schemas import SportRead

MAX_TEAMS = 256


# --- Capacity planner ---
class CapacityCheck(BaseModel):
    teams: int = Field(..., ge=2, le=MAX_TEAMS)
    format: TournamentFormat
    pool_count: Optional[int] = Field(None, ge=1, le=64)
    advance_per_pool: Optional[int] = Field(None, ge=1, le=8)
    grounds: Optional[int] = Field(None, ge=1, le=50)
    match_days: Optional[int] = Field(None, ge=1, le=60)
    slots_per_day: Optional[int] = Field(None, ge=1, le=24)


class SuggestedSetup(BaseModel):
    format: TournamentFormat
    pool_count: Optional[int] = None
    advance_per_pool: Optional[int] = None


class CapacityResult(BaseModel):
    teams: int
    format: TournamentFormat
    pool_sizes: Optional[List[int]] = None
    pool_matches: int
    knockout_teams: int
    knockout_matches: int
    matches_needed: int
    slots_available: Optional[int] = None
    fits: Optional[bool] = None  # None until grounds, days and slots are given
    notes: List[str] = []
    suggested: SuggestedSetup


# --- Tournament ---
class TournamentBase(BaseModel):
    name: str = Field(..., min_length=3, max_length=128)
    description: Optional[str] = Field(None, max_length=2000)
    city: Optional[str] = Field(None, max_length=128)
    venue_name: Optional[str] = Field(None, max_length=255)
    start_date: date
    end_date: date
    match_format: str = Field(..., min_length=2, max_length=64)
    format: TournamentFormat
    pool_count: Optional[int] = Field(None, ge=1, le=64)
    advance_per_pool: Optional[int] = Field(None, ge=1, le=8)
    team_cap: int = Field(..., ge=2, le=MAX_TEAMS)
    roster_min: int = Field(..., ge=1, le=30)
    roster_max: int = Field(..., ge=1, le=40)
    auto_approve: bool = False
    tie_resolution: TieResolution = TieResolution.SUPER_OVER
    registration_closes_at: Optional[datetime] = None
    grounds: Optional[int] = Field(None, ge=1, le=50)
    match_days: Optional[int] = Field(None, ge=1, le=60)
    slots_per_day: Optional[int] = Field(None, ge=1, le=24)

    @model_validator(mode="after")
    def consistent(self):
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        if self.roster_max < self.roster_min:
            raise ValueError("roster_max must be at least roster_min")
        if self.format == TournamentFormat.POOLS_KNOCKOUT and not self.pool_count:
            self.pool_count = 1  # pools are optional: one pool is fine
        if self.format != TournamentFormat.POOLS_KNOCKOUT:
            self.pool_count = None
            self.advance_per_pool = None
        elif not self.advance_per_pool:
            self.advance_per_pool = 2
        return self


class TournamentCreate(TournamentBase):
    sport_id: uuid.UUID


class TournamentUpdate(BaseModel):
    """Everything optional; the service refuses changes that no longer make sense (see service)."""

    name: Optional[str] = Field(None, min_length=3, max_length=128)
    description: Optional[str] = Field(None, max_length=2000)
    city: Optional[str] = Field(None, max_length=128)
    venue_name: Optional[str] = Field(None, max_length=255)
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    match_format: Optional[str] = Field(None, min_length=2, max_length=64)
    format: Optional[TournamentFormat] = None
    pool_count: Optional[int] = Field(None, ge=1, le=64)
    advance_per_pool: Optional[int] = Field(None, ge=1, le=8)
    team_cap: Optional[int] = Field(None, ge=2, le=MAX_TEAMS)
    roster_min: Optional[int] = Field(None, ge=1, le=30)
    roster_max: Optional[int] = Field(None, ge=1, le=40)
    auto_approve: Optional[bool] = None
    tie_resolution: Optional[TieResolution] = None
    registration_closes_at: Optional[datetime] = None
    grounds: Optional[int] = Field(None, ge=1, le=50)
    match_days: Optional[int] = Field(None, ge=1, le=60)
    slots_per_day: Optional[int] = Field(None, ge=1, le=24)


class TournamentStatusChange(BaseModel):
    status: Literal[
        TournamentStatus.REGISTRATION_OPEN,
        TournamentStatus.REGISTRATION_CLOSED,
        TournamentStatus.IN_PROGRESS,  # start, once fixtures are out
        TournamentStatus.CANCELLED,
    ]


class TeamCounts(BaseModel):
    approved: int = 0
    pending: int = 0
    waitlist: int = 0


class TournamentRead(TournamentBase):
    id: uuid.UUID
    sport_id: uuid.UUID
    organizer_id: uuid.UUID
    organizer_name: str
    status: TournamentStatus
    sport: Optional[SportRead] = None
    counts: TeamCounts
    spots_left: int
    registration_open: bool  # open status and not past the closing time
    created_at: datetime
    first_match_time: Optional[str] = None  # schedule settings from the last time fixtures were made
    slot_minutes: Optional[int] = None
    # Set for the signed-in viewer
    is_organizer: bool = False
    my_team_id: Optional[uuid.UUID] = None


# --- Teams and rosters ---
class TeamRegister(BaseModel):
    name: str = Field(..., min_length=2, max_length=64)
    # Optional: paste the squad straight away, one player per line ("Name" or "Name, phone")
    players: Optional[str] = Field(None, max_length=4000)

    @field_validator("name")
    @classmethod
    def strip_name(cls, v: str) -> str:
        v = " ".join(v.split())
        if len(v) < 2:
            raise ValueError("Team name must be at least 2 characters")
        return v


class TeamStatusChange(BaseModel):
    status: Literal[TournamentTeamStatus.APPROVED, TournamentTeamStatus.REJECTED]


class PlayersAdd(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000, description="One player per line: 'Name' or 'Name, phone'")


class PlayerUpdate(BaseModel):
    jersey_number: Optional[int] = Field(None, ge=0, le=999)
    is_vice_captain: Optional[bool] = None


class PlayerRead(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    display_name: str
    phone: Optional[str] = None  # only for the captain and organizer
    jersey_number: Optional[int] = None
    is_captain: bool
    is_vice_captain: bool
    claimed: bool  # has their own account (not an unclaimed profile)

    model_config = ConfigDict(from_attributes=True)


class TeamRead(BaseModel):
    id: uuid.UUID
    tournament_id: uuid.UUID
    name: str
    status: TournamentTeamStatus
    captain_id: uuid.UUID
    captain_name: str
    registered_at: datetime
    player_count: int
    roster_complete: bool  # at least roster_min players
    waitlist_position: Optional[int] = None
    pool: Optional[str] = None
    players: Optional[List[PlayerRead]] = None  # roster, when the viewer may see it


class PlayersAddResult(BaseModel):
    added: List[PlayerRead] = []
    skipped: List[str] = []  # lines that were not added, with the reason
    warnings: List[str] = []  # added, but worth a look (e.g. same name in another team)


class TeamRegisterResult(BaseModel):
    team: TeamRead
    players: PlayersAddResult  # what happened to any squad pasted at registration


class ClaimLink(BaseModel):
    token: str
    expires_at: datetime



# --- Pools ---
class PoolDraw(BaseModel):
    method: Literal["RANDOM", "SEEDED", "MANUAL"]
    # SEEDED: optional organizer seeds (1 = strongest); unseeded teams follow, strongest player ratings first
    seeds: Optional[Dict[uuid.UUID, int]] = None
    # MANUAL: every approved team's pool letter
    assignments: Optional[Dict[uuid.UUID, str]] = None


class PoolTeam(BaseModel):
    id: uuid.UUID
    name: str
    seed: Optional[int] = None
    rating: Optional[float] = None  # average match rating of rated players, if any


class PoolRead(BaseModel):
    name: str
    teams: List[PoolTeam]


class PoolsRead(BaseModel):
    pools: List[PoolRead]
    unassigned: List[PoolTeam]  # approved teams not in a pool yet (e.g. approved after the draw)
    can_draw: bool  # organizer view: the draw can be (re)done now
    fixtures_made: bool


# --- Fixtures ---
HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"


class FixturesCreate(BaseModel):
    first_match_time: str = Field(..., pattern=HHMM, description="Local time of the first slot each day, e.g. 07:00")
    slot_minutes: int = Field(..., ge=15, le=600, description="Minutes from one slot's start to the next")
    grounds: int = Field(..., ge=1, le=50)
    slots_per_day: int = Field(..., ge=1, le=48)

    @model_validator(mode="after")
    def fits_in_a_day(self) -> "FixturesCreate":
        hours, minutes = map(int, self.first_match_time.split(":"))
        if hours * 60 + minutes + (self.slots_per_day - 1) * self.slot_minutes >= 24 * 60:
            raise ValueError("The last slot of the day would start after midnight; use fewer slots or start earlier")
        return self


class FixtureSide(BaseModel):
    team_id: Optional[uuid.UUID] = None
    name: Optional[str] = None
    source: Optional[str] = None  # e.g. "A1" before a knockout side is known
    score: Optional[str] = None  # "84/3 (5.4)" or "2"


class FixtureRead(BaseModel):
    id: uuid.UUID
    number: int
    stage: FixtureStage
    pool: Optional[str] = None
    round: int
    home: FixtureSide
    away: FixtureSide
    match_id: Optional[uuid.UUID] = None
    match_status: Optional[str] = None
    scheduled_at: Optional[datetime] = None
    ground: Optional[int] = None
    winner_team_id: Optional[uuid.UUID] = None
    result: Optional[str] = None  # "Strikers won by 12 runs", "Tied", "No result"


class FixturesRead(BaseModel):
    fixtures: List[FixtureRead]
    warnings: List[str] = []


class FixtureUpdate(BaseModel):
    scheduled_at: Optional[datetime] = None
    ground: Optional[int] = Field(None, ge=1, le=50)


# --- Standings ---
class StandingRow(BaseModel):
    team_id: uuid.UUID
    team_name: str
    position: int
    played: int
    won: int
    lost: int
    tied: int  # draws in football
    no_result: int
    points: int
    scored: int  # runs or goals for
    conceded: int
    net_run_rate: Optional[float] = None  # cricket
    goal_difference: int = 0  # football
    form: List[str] = []
    note: Optional[str] = None  # tie-breaker that placed the team
    in_qualifying_place: bool = False


class PoolStandings(BaseModel):
    pool: str
    rows: List[StandingRow]
    played: int  # games finished (or called off) in this pool
    total: int
    complete: bool
    advance: int  # how many go through


class StandingsRead(BaseModel):
    sport: str
    pools: List[PoolStandings]
