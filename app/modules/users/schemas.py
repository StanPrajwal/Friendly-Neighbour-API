import uuid
from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from app.modules.users.models import UserRole, SkillLevel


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


# --- Player Sport Preference Schemas ---
class PlayerSportPreferenceCreate(BaseModel):
    sport_id: uuid.UUID
    skill_level: SkillLevel = SkillLevel.INTERMEDIATE
    primary_position: Optional[str] = Field(None, max_length=64)
    secondary_position: Optional[str] = Field(None, max_length=64)


class PlayerSportPreferenceRead(BaseModel):
    id: uuid.UUID
    sport_id: uuid.UUID
    skill_level: SkillLevel
    primary_position: Optional[str] = None
    secondary_position: Optional[str] = None
    sport: Optional[SportRead] = None

    model_config = ConfigDict(from_attributes=True)


# --- Player Profile Schemas ---
class PlayerProfileUpdate(BaseModel):
    bio: Optional[str] = None
    city: Optional[str] = None
    avatar_url: Optional[str] = None
    preferred_side: Optional[str] = None
    sport_preferences: Optional[List[PlayerSportPreferenceCreate]] = None


class PlayerProfileRead(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    bio: Optional[str] = None
    city: Optional[str] = None
    avatar_url: Optional[str] = None
    preferred_side: Optional[str] = None
    sport_preferences: List[PlayerSportPreferenceRead] = []
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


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
    profile: Optional[PlayerProfileRead] = None

    model_config = ConfigDict(from_attributes=True)
