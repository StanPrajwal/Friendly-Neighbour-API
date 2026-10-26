import uuid
from datetime import datetime, timezone
import enum
from sqlalchemy import JSON, String, Boolean, DateTime, Float, ForeignKey, Enum, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator, CHAR

from app.core.database import Base


# Universal UUID type decorator compatible with both PostgreSQL & SQLite (for unit tests)
class GUID(TypeDecorator):
    impl = CHAR
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(PG_UUID(as_uuid=True))
        else:
            return dialect.type_descriptor(CHAR(36))

    def process_bind_param(self, value, dialect):
        if value is None:
            return value
        elif dialect.name == "postgresql":
            return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))
        else:
            return str(value)

    def process_result_value(self, value, dialect):
        if value is None:
            return value
        if not isinstance(value, uuid.UUID):
            return uuid.UUID(value)
        return value


class UserRole(str, enum.Enum):
    PLAYER = "PLAYER"
    CAPTAIN = "CAPTAIN"
    ADMIN = "ADMIN"


class SkillLevel(str, enum.Enum):
    BEGINNER = "BEGINNER"
    INTERMEDIATE = "INTERMEDIATE"
    ADVANCED = "ADVANCED"


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(128), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    role: Mapped[UserRole] = mapped_column(
        Enum(UserRole, name="user_role_enum", native_enum=False),
        default=UserRole.PLAYER,
        nullable=False,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Guests joined a match from a shared link with just a name; their email and
    # password are placeholders until they claim the account.
    is_guest: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relationships
    profile: Mapped["PlayerProfile"] = relationship(
        "PlayerProfile",
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class Sport(Base):
    __tablename__ = "sports"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    slug: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    icon_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relationships
    player_preferences: Mapped[list["PlayerSportPreference"]] = relationship(
        "PlayerSportPreference",
        back_populates="sport",
        cascade="all, delete-orphan",
    )


class PlayerProfile(Base):
    __tablename__ = "player_profiles"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID,
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    bio: Mapped[str | None] = mapped_column(Text, nullable=True)
    city: Mapped[str | None] = mapped_column(String(128), nullable=True)
    avatar_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    preferred_side: Mapped[str | None] = mapped_column(String(32), nullable=True)  # e.g., Right-handed, Left-footed
    # "Let organizers find you": all off until the player opts in
    is_discoverable: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    accepts_match_requests: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    area_label: Mapped[str | None] = mapped_column(String(64), nullable=True)  # e.g. "Koramangala"
    # Rounded to ~1 km before saving and never shown to anyone; only used for distance
    home_lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    home_lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    availability: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="profile")
    sport_preferences: Mapped[list["PlayerSportPreference"]] = relationship(
        "PlayerSportPreference",
        back_populates="profile",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class PlayerSportPreference(Base):
    __tablename__ = "player_sport_preferences"
    __table_args__ = (
        UniqueConstraint("profile_id", "sport_id", name="uq_profile_sport"),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    profile_id: Mapped[uuid.UUID] = mapped_column(
        GUID,
        ForeignKey("player_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    sport_id: Mapped[uuid.UUID] = mapped_column(
        GUID,
        ForeignKey("sports.id", ondelete="CASCADE"),
        nullable=False,
    )
    skill_level: Mapped[SkillLevel] = mapped_column(
        Enum(SkillLevel, name="skill_level_enum", native_enum=False),
        default=SkillLevel.INTERMEDIATE,
        nullable=False,
    )
    primary_position: Mapped[str | None] = mapped_column(String(64), nullable=True)
    secondary_position: Mapped[str | None] = mapped_column(String(64), nullable=True)
    strength_tags: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)  # keys from strengths.py
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relationships
    profile: Mapped["PlayerProfile"] = relationship("PlayerProfile", back_populates="sport_preferences")
    sport: Mapped["Sport"] = relationship("Sport", back_populates="player_preferences", lazy="selectin")
