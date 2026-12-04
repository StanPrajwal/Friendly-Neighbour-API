import uuid
from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.modules.auth.schemas import TokenResponse
from app.modules.matches.models import MatchType, MatchStatus, ParticipantStatus, ChallengeStatus, RuleMode
from app.modules.users.schemas import PublicUserRead, SportRead
from app.modules.teams.schemas import TeamRead
from app.modules.venues.schemas import VenueRead


class MatchBase(BaseModel):
    title: str = Field(..., min_length=3, max_length=128)
    match_type: MatchType = MatchType.OPEN_COMMUNITY
    match_format: str = Field(..., max_length=64, description="e.g. T20, 5-a-side, Box Cricket")
    team_size: int = Field(11, ge=1, le=25)
    total_slots: int = Field(22, ge=2, le=50)
    venue_id: Optional[uuid.UUID] = None
    venue_name: str = Field(..., min_length=2, max_length=255)
    venue_address: Optional[str] = Field(None, max_length=512)
    city: Optional[str] = Field(None, max_length=128)
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    scheduled_start_time: datetime
    scheduled_end_time: Optional[datetime] = None
    skill_level: str = Field("ALL", max_length=32)
    rule_mode: RuleMode = RuleMode.STANDARD
    time_limit_minutes: Optional[int] = Field(None, ge=10, le=360, description="Match duration/time limit in minutes")
    custom_rules: Optional[dict] = Field(default_factory=dict, description="Flexible house rules, overs, wickets, subs")
    rules_or_notes: Optional[str] = None



class MatchCreate(MatchBase):
    sport_id: uuid.UUID
    host_team_id: Optional[uuid.UUID] = None
    opposing_team_id: Optional[uuid.UUID] = None


class MatchUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=3, max_length=128)
    status: Optional[MatchStatus] = None
    match_format: Optional[str] = Field(None, max_length=64)
    team_size: Optional[int] = Field(None, ge=1, le=25)
    total_slots: Optional[int] = Field(None, ge=2, le=50)
    rule_mode: Optional[RuleMode] = None
    time_limit_minutes: Optional[int] = Field(None, ge=10, le=360)
    custom_rules: Optional[dict] = None
    venue_id: Optional[uuid.UUID] = None
    venue_name: Optional[str] = Field(None, min_length=2, max_length=255)
    venue_address: Optional[str] = Field(None, max_length=512)
    city: Optional[str] = Field(None, max_length=128)
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    scheduled_start_time: Optional[datetime] = None
    scheduled_end_time: Optional[datetime] = None
    rules_or_notes: Optional[str] = None


class MatchRulesUpdate(BaseModel):
    rule_mode: RuleMode
    match_format: Optional[str] = Field(None, max_length=64)
    team_size: Optional[int] = Field(None, ge=1, le=25)
    total_slots: Optional[int] = Field(None, ge=2, le=50)
    time_limit_minutes: Optional[int] = Field(None, ge=10, le=360)
    custom_rules: Optional[dict] = None
    rules_or_notes: Optional[str] = None


class MatchParticipantRead(BaseModel):
    id: uuid.UUID
    match_id: uuid.UUID
    user_id: uuid.UUID
    team_side: str
    status: ParticipantStatus
    joined_at: datetime
    user: Optional[PublicUserRead] = None

    model_config = ConfigDict(from_attributes=True)


class MatchTournamentRef(BaseModel):
    """Set when the match is a tournament fixture: rosters come from the teams, nobody joins."""

    id: uuid.UUID
    name: str
    fixture_number: int
    pool: Optional[str] = None
    stage: str


class MatchRead(MatchBase):
    id: uuid.UUID
    sport_id: uuid.UUID
    creator_id: uuid.UUID
    host_team_id: Optional[uuid.UUID] = None
    opposing_team_id: Optional[uuid.UUID] = None
    status: MatchStatus
    available_slots: int
    created_at: datetime
    updated_at: datetime
    sport: Optional[SportRead] = None
    creator: Optional[PublicUserRead] = None
    venue: Optional[VenueRead] = None
    host_team: Optional[TeamRead] = None
    opposing_team: Optional[TeamRead] = None
    participants: List[MatchParticipantRead] = []
    participant_count: int = 0
    tournament: Optional[MatchTournamentRef] = None

    model_config = ConfigDict(from_attributes=True)


class MatchJoinResponse(BaseModel):
    message: str
    match_id: uuid.UUID
    participant: MatchParticipantRead
    remaining_slots: int
    match_status: MatchStatus


class GuestJoinRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=64)
    phone: Optional[str] = Field(None, max_length=32)

    @field_validator("full_name")
    @classmethod
    def strip_name(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 2:
            raise ValueError("Name must be at least 2 characters")
        return v


class GuestJoinResponse(BaseModel):
    """The join result plus tokens for the new guest account, so the browser can stay signed in."""

    join: MatchJoinResponse
    tokens: TokenResponse


# --- Match Challenges ---
class MatchChallengeCreate(BaseModel):
    challenged_team_id: uuid.UUID
    message: Optional[str] = None


class MatchChallengeRead(BaseModel):
    id: uuid.UUID
    match_id: uuid.UUID
    challenger_team_id: uuid.UUID
    challenged_team_id: uuid.UUID
    status: ChallengeStatus
    message: Optional[str] = None
    created_at: datetime
    responded_at: Optional[datetime] = None
    challenger_team: Optional[TeamRead] = None
    challenged_team: Optional[TeamRead] = None

    model_config = ConfigDict(from_attributes=True)
