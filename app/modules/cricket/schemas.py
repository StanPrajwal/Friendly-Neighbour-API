import uuid
from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, Field

from app.modules.cricket.models import TossDecision, ExtrasType, DismissalType


class CricketMatchConfigCreate(BaseModel):
    overs_per_innings: int = Field(20, ge=1, le=50)
    wickets_per_innings: int = Field(10, ge=1, le=20)
    total_innings: int = Field(2, ge=1, le=4)
    toss_winner_team_id: Optional[uuid.UUID] = None
    toss_decision: Optional[TossDecision] = None
    batting_team_id: Optional[uuid.UUID] = None
    bowling_team_id: Optional[uuid.UUID] = None
    opening_striker_id: uuid.UUID
    opening_non_striker_id: uuid.UUID
    opening_bowler_id: uuid.UUID
    allowed_scorekeeper_ids: List[str] = Field(default_factory=list)
    wide_penalty_runs: int = Field(1, ge=1, le=5)
    no_ball_penalty_runs: int = Field(1, ge=1, le=5)
    reball_on_wide: bool = True
    reball_on_no_ball: bool = True


class CricketBallEventCreate(BaseModel):
    runs_off_bat: int = Field(0, ge=0, le=6)
    extras_type: ExtrasType = ExtrasType.NONE
    extras_runs: int = Field(0, ge=0, le=7)
    is_wicket: bool = False
    dismissal_type: Optional[DismissalType] = None
    dismissed_player_id: Optional[uuid.UUID] = None
    fielder_id: Optional[uuid.UUID] = None
    incoming_batsman_id: Optional[uuid.UUID] = None
    next_bowler_id: Optional[uuid.UUID] = None


class CricketBallEventRead(BaseModel):
    id: uuid.UUID
    innings_id: uuid.UUID
    match_id: uuid.UUID
    sequence_number: int
    over_number: int
    ball_in_over: int
    is_legal_delivery: bool
    striker_id: uuid.UUID
    non_striker_id: uuid.UUID
    bowler_id: uuid.UUID
    runs_off_bat: int
    extras_type: ExtrasType
    extras_runs: int
    is_wicket: bool
    dismissal_type: Optional[DismissalType] = None
    dismissed_player_id: Optional[uuid.UUID] = None
    fielder_id: Optional[uuid.UUID] = None
    is_undone: bool
    scorekeeper_id: uuid.UUID
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CricketLiveBatsman(BaseModel):
    user_id: uuid.UUID
    name: str
    runs: int = 0
    balls: int = 0
    fours: int = 0
    sixes: int = 0
    strike_rate: float = 0.0
    is_striker: bool = False


class CricketLiveBowler(BaseModel):
    user_id: uuid.UUID
    name: str
    overs: str = "0.0"
    maidens: int = 0
    runs_conceded: int = 0
    wickets: int = 0
    economy: float = 0.0


class CricketDeliveryBadge(BaseModel):
    sequence: int
    over: int
    ball: int
    label: str
    runs: int
    is_wicket: bool
    is_extra: bool


class CricketLiveScoreRead(BaseModel):
    match_id: uuid.UUID
    innings_number: int
    batting_team_name: Optional[str] = None
    bowling_team_name: Optional[str] = None
    total_runs: int
    total_wickets: int
    overs_completed: str  # e.g. "14.3"
    legal_balls_bowled: int
    max_overs: int
    max_wickets: int
    current_run_rate: float
    target_runs: Optional[int] = None
    required_run_rate: Optional[float] = None
    striker: Optional[CricketLiveBatsman] = None
    non_striker: Optional[CricketLiveBatsman] = None
    current_bowler: Optional[CricketLiveBowler] = None
    recent_deliveries: List[CricketDeliveryBadge] = Field(default_factory=list)
    is_innings_completed: bool
    is_match_completed: bool
    match_result: Optional[str] = None


class CricketBattingScorecardEntry(BaseModel):
    user_id: uuid.UUID
    name: str
    runs: int
    balls: int
    fours: int
    sixes: int
    strike_rate: float
    dismissal: str  # e.g. "b Bowler", "c Fielder b Bowler", "not out"


class CricketBowlingScorecardEntry(BaseModel):
    user_id: uuid.UUID
    name: str
    overs: str
    maidens: int
    runs: int
    wickets: int
    wides: int
    no_balls: int
    economy: float


class CricketInningsScorecardRead(BaseModel):
    innings_number: int
    batting_team_name: Optional[str] = None
    bowling_team_name: Optional[str] = None
    total_runs: int
    total_wickets: int
    overs: str
    extras: dict
    batting: List[CricketBattingScorecardEntry]
    bowling: List[CricketBowlingScorecardEntry]


class CricketFullScorecardRead(BaseModel):
    match_id: uuid.UUID
    match_title: str
    match_result: Optional[str] = None
    innings: List[CricketInningsScorecardRead]
