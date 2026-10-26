import uuid
from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field

from app.modules.match_requests.models import DeclineReason, MatchRequestStatus

DistanceBand = Literal["<2 km", "2-5 km", "5-10 km", "10+ km"]


class PlayerCard(BaseModel):
    """What an organizer sees about a findable player. Never phone, email or location."""

    user_id: uuid.UUID
    full_name: str
    avatar_url: Optional[str] = None
    area_label: Optional[str] = None
    city: Optional[str] = None
    distance_band: Optional[DistanceBand] = None  # None when either side has no location
    skill_level: Optional[str] = None
    primary_position: Optional[str] = None
    strength_tags: List[str] = []
    matches_played: int = 0
    rating: Optional[float] = None
    played_with_you: int = 0
    available_at_match_time: bool = False
    request_status: Optional[MatchRequestStatus] = None  # already asked for this match?


class MatchRequestCreate(BaseModel):
    player_ids: List[uuid.UUID] = Field(..., min_length=1, max_length=10)
    message: Optional[str] = Field(None, max_length=200)


class MatchRequestRead(BaseModel):
    id: uuid.UUID
    match_id: uuid.UUID
    organizer_id: uuid.UUID
    organizer_name: str
    player_id: uuid.UUID
    player_name: str
    message: Optional[str] = None
    status: MatchRequestStatus
    decline_reason: Optional[DeclineReason] = None
    resulting_participant_status: Optional[str] = None
    expires_at: datetime
    created_at: datetime
    responded_at: Optional[datetime] = None
    # Match summary so the player can decide without another request
    match_title: str
    match_format: str
    sport_slug: Optional[str] = None
    venue_name: str
    city: Optional[str] = None
    scheduled_start_time: datetime
    available_slots: int


class SkippedPlayer(BaseModel):
    player_id: uuid.UUID
    reason: str


class MatchRequestSendResult(BaseModel):
    sent: List[MatchRequestRead] = []
    skipped: List[SkippedPlayer] = []


class MatchRequestResponse(BaseModel):
    status: Literal[MatchRequestStatus.ACCEPTED, MatchRequestStatus.DECLINED]
    decline_reason: Optional[DeclineReason] = None
