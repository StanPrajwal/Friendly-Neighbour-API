import uuid
from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, Field
from app.modules.teams.models import TeamRole, RequestStatus
from app.modules.users.schemas import PublicUserRead, SportRead


class TeamBase(BaseModel):
    name: str = Field(..., min_length=2, max_length=128)
    description: Optional[str] = None
    city: Optional[str] = Field(None, max_length=128)
    logo_url: Optional[str] = Field(None, max_length=512)
    is_recruiting: bool = True


class TeamCreate(TeamBase):
    sport_id: uuid.UUID


class TeamUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=128)
    description: Optional[str] = None
    city: Optional[str] = Field(None, max_length=128)
    logo_url: Optional[str] = Field(None, max_length=512)
    is_recruiting: Optional[bool] = None


class TeamMemberRead(BaseModel):
    id: uuid.UUID
    team_id: uuid.UUID
    user_id: uuid.UUID
    role: TeamRole
    joined_at: datetime
    user: Optional[PublicUserRead] = None

    model_config = ConfigDict(from_attributes=True)


class TeamRead(TeamBase):
    id: uuid.UUID
    slug: str
    sport_id: uuid.UUID
    captain_id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    sport: Optional[SportRead] = None
    captain: Optional[PublicUserRead] = None
    members: List[TeamMemberRead] = []
    member_count: int = 0

    model_config = ConfigDict(from_attributes=True)


# --- Invitations ---
class TeamInvitationCreate(BaseModel):
    invitee_id: uuid.UUID
    message: Optional[str] = None


class TeamInvitationRead(BaseModel):
    id: uuid.UUID
    team_id: uuid.UUID
    inviter_id: uuid.UUID
    invitee_id: uuid.UUID
    message: Optional[str] = None
    status: RequestStatus
    created_at: datetime
    responded_at: Optional[datetime] = None
    team: Optional[TeamRead] = None
    inviter: Optional[PublicUserRead] = None
    invitee: Optional[PublicUserRead] = None

    model_config = ConfigDict(from_attributes=True)


# --- Membership Requests ---
class TeamMembershipRequestCreate(BaseModel):
    message: Optional[str] = None


class TeamMembershipRequestRead(BaseModel):
    id: uuid.UUID
    team_id: uuid.UUID
    user_id: uuid.UUID
    message: Optional[str] = None
    status: RequestStatus
    created_at: datetime
    responded_at: Optional[datetime] = None
    team: Optional[TeamRead] = None
    user: Optional[PublicUserRead] = None

    model_config = ConfigDict(from_attributes=True)


class RequestStatusUpdate(BaseModel):
    status: RequestStatus = Field(..., description="ACCEPTED or REJECTED")


class CaptaincyTransferRequest(BaseModel):
    new_captain_user_id: uuid.UUID
