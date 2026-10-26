import uuid
from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from app.modules.users.models import UserRole, SkillLevel
from app.modules.users.strengths import AVAILABILITY_SLOTS, MAX_STRENGTH_TAGS


# --- Sport Schemas ---
class SportBase(BaseModel):
    name: str
    slug: str
    icon_url: Optional[str] = None
    description: Optional[str] = None


class SportCreate(SportBase):
    pass


class SportRead(SportBase):
    id: uuid.UUID
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class StrengthTagRead(BaseModel):
    key: str
    label: str


# --- Player Sport Preference Schemas ---
class PlayerSportPreferenceCreate(BaseModel):
    sport_id: uuid.UUID
    skill_level: SkillLevel = SkillLevel.INTERMEDIATE
    primary_position: Optional[str] = Field(None, max_length=64)
    secondary_position: Optional[str] = Field(None, max_length=64)
    # Keys from app.modules.users.strengths; checked against the sport in ProfileService
    strength_tags: List[str] = Field(default_factory=list)

    @field_validator("strength_tags")
    @classmethod
    def at_most_three(cls, v: List[str]) -> List[str]:
        v = list(dict.fromkeys(v))  # drop duplicates, keep order
        if len(v) > MAX_STRENGTH_TAGS:
            raise ValueError(f"Pick at most {MAX_STRENGTH_TAGS} strengths per sport")
        return v


class PlayerSportPreferenceRead(BaseModel):
    id: uuid.UUID
    sport_id: uuid.UUID
    skill_level: SkillLevel
    primary_position: Optional[str] = None
    secondary_position: Optional[str] = None
    strength_tags: List[str] = []
    sport: Optional[SportRead] = None

    model_config = ConfigDict(from_attributes=True)


# --- Player Profile Schemas ---
class PlayerProfileUpdate(BaseModel):
    bio: Optional[str] = None
    city: Optional[str] = None
    avatar_url: Optional[str] = None
    preferred_side: Optional[str] = None
    sport_preferences: Optional[List[PlayerSportPreferenceCreate]] = None
    # "Let organizers find you"
    is_discoverable: Optional[bool] = None
    accepts_match_requests: Optional[bool] = None
    area_label: Optional[str] = Field(None, max_length=64)
    home_lat: Optional[float] = Field(None, ge=-90, le=90)
    home_lng: Optional[float] = Field(None, ge=-180, le=180)
    clear_home_location: bool = False
    availability: Optional[List[str]] = None

    @field_validator("availability")
    @classmethod
    def known_slots(cls, v: Optional[List[str]]) -> Optional[List[str]]:
        if v is None:
            return v
        unknown = [slot for slot in v if slot not in AVAILABILITY_SLOTS]
        if unknown:
            raise ValueError(f"Unknown availability: {unknown}. Use {AVAILABILITY_SLOTS}")
        return list(dict.fromkeys(v))


class PublicPlayerProfileRead(BaseModel):
    """A profile as other people see it: no home location."""

    id: uuid.UUID
    user_id: uuid.UUID
    bio: Optional[str] = None
    city: Optional[str] = None
    avatar_url: Optional[str] = None
    preferred_side: Optional[str] = None
    area_label: Optional[str] = None
    sport_preferences: List[PlayerSportPreferenceRead] = []
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PlayerProfileRead(PublicPlayerProfileRead):
    """The player's own profile, including their findable settings."""

    is_discoverable: bool = False
    accepts_match_requests: bool = True
    home_lat: Optional[float] = None
    home_lng: Optional[float] = None
    availability: List[str] = []


# --- User Schemas ---
class UserBase(BaseModel):
    email: EmailStr
    full_name: str
    phone: Optional[str] = None
    role: UserRole = UserRole.PLAYER


class UserUpdate(BaseModel):
    full_name: Optional[str] = Field(None, min_length=2, max_length=128)
    phone: Optional[str] = Field(None, max_length=32)


class UserRead(UserBase):
    id: uuid.UUID
    is_active: bool
    is_guest: bool = False
    created_at: datetime
    profile: Optional[PlayerProfileRead] = None

    model_config = ConfigDict(from_attributes=True)


class PublicUserRead(BaseModel):
    """A user as shown to other people: no email or phone number."""

    id: uuid.UUID
    full_name: str
    role: UserRole = UserRole.PLAYER
    is_active: bool
    created_at: datetime
    profile: Optional[PublicPlayerProfileRead] = None

    model_config = ConfigDict(from_attributes=True)
