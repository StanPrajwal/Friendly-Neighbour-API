import uuid
from datetime import datetime
from typing import Dict, List, Optional
from pydantic import BaseModel, ConfigDict


class CricketFormItem(BaseModel):
    match_id: uuid.UUID
    match_date: datetime
    match_format: str
    batted: bool
    runs: int
    balls_faced: int
    not_out: bool
    balls_bowled: int
    wickets: int
    runs_conceded: int
    performance_rating: Optional[float] = None


class FootballFormItem(BaseModel):
    match_id: uuid.UUID
    match_date: datetime
    match_format: str
    goals: int
    assists: int
    yellow_cards: int
    red_cards: int
    performance_rating: Optional[float] = None


class CricketPlayerStats(BaseModel):
    matches_played: int = 0
    # System rating (0-10), recency-weighted over recent rated matches; None until 3 are rated
    rating: Optional[float] = None
    rated_matches: int = 0
    # Batting
    innings_batted: int = 0
    not_outs: int = 0
    total_runs: int = 0
    balls_faced: int = 0
    strike_rate: float = 0.0
    batting_average: Optional[float] = None  # None until the player has been out
    highest_score: int = 0
    highest_score_not_out: bool = False
    fours: int = 0
    sixes: int = 0
    thirties: int = 0
    fifties: int = 0
    hundreds: int = 0
    ducks: int = 0
    dot_ball_percentage: float = 0.0
    boundary_percentage: float = 0.0
    # Bowling
    innings_bowled: int = 0
    balls_bowled: int = 0
    overs_bowled: float = 0.0  # cricket notation: 12.3 = 12 overs and 3 balls
    maidens: int = 0
    runs_conceded: int = 0
    wickets_taken: int = 0
    best_bowling: Optional[str] = None  # e.g. "3/12"
    bowling_average: Optional[float] = None
    bowling_strike_rate: Optional[float] = None
    bowling_economy: float = 0.0
    bowling_dot_ball_percentage: float = 0.0
    wides: int = 0
    no_balls: int = 0
    three_wicket_hauls: int = 0
    # Fielding
    catches: int = 0
    run_outs: int = 0
    stumpings: int = 0
    recent_form: List[CricketFormItem] = []


class FootballPlayerStats(BaseModel):
    matches_played: int = 0
    rating: Optional[float] = None
    rated_matches: int = 0
    goals: int = 0
    penalty_goals: int = 0
    own_goals: int = 0
    assists: int = 0
    goal_contributions: int = 0
    goals_per_match: float = 0.0
    yellow_cards: int = 0
    red_cards: int = 0
    substitutions_in: int = 0
    recent_form: List[FootballFormItem] = []


class PlayerCareerStatsRead(BaseModel):
    user_id: uuid.UUID
    user_name: str
    match_format: Optional[str] = None  # filter applied, None = all formats
    period: str = "all"
    # Every format the player has played per sport, for the filter chips
    formats: Dict[str, List[str]] = {}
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
    # This player's own numbers, e.g. "42* (28) · 2/18 (3 ov) · 1 ct"
    player_line: Optional[str] = None
    performance_rating: Optional[float] = None


class MatchPlayerStatLine(BaseModel):
    user_id: uuid.UUID
    full_name: str
    line: Optional[str] = None  # e.g. "42* (28) · 2/18 (3 ov)"
    performance_rating: Optional[float] = None


class MatchPlayerStatsRead(BaseModel):
    """Everyone's numbers from one completed match, best rated first."""

    match_id: uuid.UUID
    player_of_the_match: Optional[MatchPlayerStatLine] = None
    players: List[MatchPlayerStatLine] = []
