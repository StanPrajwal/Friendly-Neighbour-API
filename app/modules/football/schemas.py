import uuid
from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, Field

from app.modules.football.models import (
    MatchPeriod,
    ClockStatus,
    FootballEventType,
    TeamSide,
)


class FootballMatchConfigCreate(BaseModel):
    half_duration_minutes: int = Field(45, ge=5, le=60)
    halves_count: int = Field(2, ge=1, le=4)
    extra_time_enabled: bool = False
    extra_time_half_minutes: int = Field(15, ge=2, le=30)
    penalty_shootout_enabled: bool = False
    max_substitutions: Optional[int] = Field(None, ge=1, le=15)
    team_a_name: str = Field("Team A", min_length=1, max_length=64)
    team_b_name: str = Field("Team B", min_length=1, max_length=64)
    allowed_scorekeeper_ids: List[str] = Field(default_factory=list)


class FootballMatchClockAction(BaseModel):
    action: str = Field(..., description="START, PAUSE, RESUME, END_PERIOD, START_NEXT_PERIOD, FULL_TIME, ADJUST_TIME")
    adjust_minute: Optional[int] = Field(None, ge=0, le=150)
    stoppage_time_minutes: Optional[int] = Field(None, ge=0, le=15)


class FootballMatchEventCreate(BaseModel):
    event_type: FootballEventType
    team_side: Optional[TeamSide] = None
    player_id: Optional[uuid.UUID] = None
    secondary_player_id: Optional[uuid.UUID] = None
    notes: Optional[str] = Field(None, max_length=255)
    is_shootout: bool = False
    shootout_scored: Optional[bool] = None


class FootballEventRead(BaseModel):
    id: uuid.UUID
    sequence_number: int
    event_type: FootballEventType
    period: MatchPeriod
    team_side: Optional[TeamSide] = None
    match_minute: int
    stoppage_minute: Optional[int] = None
    display_minute: str
    player_id: Optional[uuid.UUID] = None
    player_name: Optional[str] = None
    secondary_player_id: Optional[uuid.UUID] = None
    secondary_player_name: Optional[str] = None
    notes: Optional[str] = None
    is_shootout: bool
    shootout_scored: Optional[bool] = None
    is_undone: bool
    scorekeeper_id: uuid.UUID
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class FootballClockRead(BaseModel):
    period: MatchPeriod
    status: ClockStatus
    current_seconds: int
    current_minute: int
    display_time: str
    is_running: bool
    stoppage_time_minutes: int


class FootballLiveScoreRead(BaseModel):
    match_id: uuid.UUID
    match_title: str
    team_a_name: str
    team_b_name: str
    team_a_score: int
    team_b_score: int
    team_a_shootout_score: int
    team_b_shootout_score: int
    clock: FootballClockRead
    recent_events: List[FootballEventRead]
    team_a_events: List[FootballEventRead]
    team_b_events: List[FootballEventRead]
    is_match_completed: bool
    final_result: Optional[str] = None
    is_configured: bool = True
