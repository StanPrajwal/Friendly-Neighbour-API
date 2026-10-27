import uuid
from datetime import date, datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.modules.tournaments.models import (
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

