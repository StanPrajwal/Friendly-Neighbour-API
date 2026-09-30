import uuid
from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, ConfigDict


class CricketPlayerStats(BaseModel):
    matches_played: int = 0
    innings_batted: int = 0
    total_runs: int = 0
    balls_faced: int = 0
    strike_rate: float = 0.0
    fours: int = 0
    sixes: int = 0
    highest_score: int = 0
    overs_bowled: float = 0.0
    wickets_taken: int = 0
    runs_conceded: int = 0
    bowling_economy: float = 0.0


class FootballPlayerStats(BaseModel):
    matches_played: int = 0
    goals: int = 0
    own_goals: int = 0
    yellow_cards: int = 0
    red_cards: int = 0
    substitutions_in: int = 0


class PlayerCareerStatsRead(BaseModel):
    user_id: uuid.UUID
    user_name: str
    cricket: CricketPlayerStats
    football: FootballPlayerStats


class TeamMatchHistoryItem(BaseModel):
    match_id: uuid.UUID
    title: str
    sport_name: str
    sport_slug: str
    opponent_team_name: Optional[str] = None
    venue_name: str
    city: Optional[str] = None
    scheduled_start_time: datetime
    status: str
    score_summary: Optional[str] = None
    result: Optional[str] = None  # WIN, LOSS, DRAW, TIED, or CANCELLED


class TeamPerformanceStatsRead(BaseModel):
    team_id: uuid.UUID
    team_name: str
    matches_played: int = 0
    wins: int = 0
    losses: int = 0
    draws: int = 0


class PlayerMatchHistoryItem(BaseModel):
    match_id: uuid.UUID
    title: str
    sport_name: str
    sport_slug: str
    match_type: str
    match_format: str
    venue_name: str
    city: Optional[str] = None
    scheduled_start_time: datetime
    status: str  # COMPLETED, CANCELLED, LIVE, SCHEDULED
    team_side: Optional[str] = None
    score_summary: Optional[str] = None
    final_result: Optional[str] = None
    has_scorecard: bool = False
