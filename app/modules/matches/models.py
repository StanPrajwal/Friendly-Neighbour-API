import uuid
from datetime import datetime, timezone
import enum
from sqlalchemy import (
    String,
    Boolean,
    DateTime,
    ForeignKey,
    Enum,
    Integer,
    Text,
    Float,
    JSON,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.modules.users.models import GUID, User, Sport
from app.modules.teams.models import Team
from app.modules.venues.models import Venue


class RuleMode(str, enum.Enum):
    STANDARD = "STANDARD"
    CASUAL = "CASUAL"


class MatchType(str, enum.Enum):
    LOOKING_FOR_PLAYERS = "LOOKING_FOR_PLAYERS"
    LOOKING_FOR_OPPONENT = "LOOKING_FOR_OPPONENT"
    OPEN_COMMUNITY = "OPEN_COMMUNITY"


class MatchStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    OPEN = "OPEN"
    FULL = "FULL"
    LIVE = "LIVE"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class ParticipantStatus(str, enum.Enum):
    CONFIRMED = "CONFIRMED"
    WAITLIST = "WAITLIST"
    WITHDRAWN = "WITHDRAWN"


class ChallengeStatus(str, enum.Enum):
    SENT = "SENT"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    WITHDRAWN = "WITHDRAWN"
    EXPIRED = "EXPIRED"


class Match(Base):
    __tablename__ = "matches"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    title: Mapped[str] = mapped_column(String(128), nullable=False)
    sport_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("sports.id", ondelete="CASCADE"), nullable=False
    )
    creator_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    host_team_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID, ForeignKey("teams.id", ondelete="SET NULL"), nullable=True
    )
    opposing_team_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID, ForeignKey("teams.id", ondelete="SET NULL"), nullable=True
    )

    match_type: Mapped[MatchType] = mapped_column(
        Enum(MatchType, name="match_type_enum", native_enum=False),
        default=MatchType.OPEN_COMMUNITY,
        nullable=False,
    )
    status: Mapped[MatchStatus] = mapped_column(
        Enum(MatchStatus, name="match_status_enum", native_enum=False),
        default=MatchStatus.OPEN,
        nullable=False,
    )
    match_format: Mapped[str] = mapped_column(String(64), nullable=False)  # e.g., "T20", "5-a-side"
    team_size: Mapped[int] = mapped_column(Integer, default=11, nullable=False)
    total_slots: Mapped[int] = mapped_column(Integer, default=22, nullable=False)
    available_slots: Mapped[int] = mapped_column(Integer, default=22, nullable=False)

    venue_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID, ForeignKey("venues.id", ondelete="SET NULL"), nullable=True
    )
    venue_name: Mapped[str] = mapped_column(String(255), nullable=False)
    venue_address: Mapped[str | None] = mapped_column(String(512), nullable=True)
    city: Mapped[str | None] = mapped_column(String(128), index=True, nullable=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)

    scheduled_start_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    scheduled_end_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    skill_level: Mapped[str] = mapped_column(String(32), default="ALL", nullable=False)
    rule_mode: Mapped[RuleMode] = mapped_column(
        Enum(RuleMode, name="rule_mode_enum", native_enum=False),
        default=RuleMode.STANDARD,
        nullable=False,
    )
    time_limit_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    custom_rules: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    rules_or_notes: Mapped[str | None] = mapped_column(Text, nullable=True)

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
    sport: Mapped["Sport"] = relationship("Sport", lazy="selectin")
    creator: Mapped["User"] = relationship("User", foreign_keys=[creator_id], lazy="selectin")
    venue: Mapped["Venue | None"] = relationship("Venue", lazy="selectin")
    host_team: Mapped["Team | None"] = relationship("Team", foreign_keys=[host_team_id], lazy="selectin")

    opposing_team: Mapped["Team | None"] = relationship("Team", foreign_keys=[opposing_team_id], lazy="selectin")
    participants: Mapped[list["MatchParticipant"]] = relationship(
        "MatchParticipant",
        back_populates="match",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    challenges: Mapped[list["MatchChallenge"]] = relationship(
        "MatchChallenge",
        back_populates="match",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class MatchParticipant(Base):
    __tablename__ = "match_participants"
    __table_args__ = (
        UniqueConstraint("match_id", "user_id", name="uq_match_participant"),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    match_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("matches.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    team_side: Mapped[str] = mapped_column(String(32), default="UNASSIGNED", nullable=False)
    status: Mapped[ParticipantStatus] = mapped_column(
        Enum(ParticipantStatus, name="participant_status_enum", native_enum=False),
        default=ParticipantStatus.CONFIRMED,
        nullable=False,
    )
    joined_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relationships
    match: Mapped["Match"] = relationship("Match", back_populates="participants")
    user: Mapped["User"] = relationship("User", lazy="selectin")


class MatchChallenge(Base):
    __tablename__ = "match_challenges"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    match_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("matches.id", ondelete="CASCADE"), nullable=False
    )
    challenger_team_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("teams.id", ondelete="CASCADE"), nullable=False
    )
    challenged_team_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("teams.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[ChallengeStatus] = mapped_column(
        Enum(ChallengeStatus, name="challenge_status_enum", native_enum=False),
        default=ChallengeStatus.SENT,
        nullable=False,
    )
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    responded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # Relationships
    match: Mapped["Match"] = relationship("Match", back_populates="challenges")
    challenger_team: Mapped["Team"] = relationship("Team", foreign_keys=[challenger_team_id], lazy="selectin")
    challenged_team: Mapped["Team"] = relationship("Team", foreign_keys=[challenged_team_id], lazy="selectin")
