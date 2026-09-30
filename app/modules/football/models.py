import uuid
from datetime import datetime, timezone
import enum
from sqlalchemy import (
    String,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    Enum,
    JSON,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.modules.users.models import GUID, User


class MatchPeriod(str, enum.Enum):
    PRE_MATCH = "PRE_MATCH"
    FIRST_HALF = "FIRST_HALF"
    HALF_TIME = "HALF_TIME"
    SECOND_HALF = "SECOND_HALF"
    EXTRA_TIME_1 = "EXTRA_TIME_1"
    EXTRA_TIME_BREAK = "EXTRA_TIME_BREAK"
    EXTRA_TIME_2 = "EXTRA_TIME_2"
    PENALTY_SHOOTOUT = "PENALTY_SHOOTOUT"
    FULL_TIME = "FULL_TIME"


class ClockStatus(str, enum.Enum):
    STOPPED = "STOPPED"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"


class FootballEventType(str, enum.Enum):
    GOAL = "GOAL"
    OWN_GOAL = "OWN_GOAL"
    PENALTY_GOAL = "PENALTY_GOAL"
    YELLOW_CARD = "YELLOW_CARD"
    RED_CARD = "RED_CARD"
    SUBSTITUTION = "SUBSTITUTION"
    PERIOD_TRANSITION = "PERIOD_TRANSITION"
    CLOCK_ADJUSTMENT = "CLOCK_ADJUSTMENT"
    SHOOTOUT_KICK = "SHOOTOUT_KICK"


class TeamSide(str, enum.Enum):
    TEAM_A = "TEAM_A"
    TEAM_B = "TEAM_B"


class FootballMatchConfig(Base):
    __tablename__ = "football_match_configs"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    match_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("matches.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    half_duration_minutes: Mapped[int] = mapped_column(Integer, default=45, nullable=False)
    halves_count: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    extra_time_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    extra_time_half_minutes: Mapped[int] = mapped_column(Integer, default=15, nullable=False)
    penalty_shootout_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    max_substitutions: Mapped[int | None] = mapped_column(Integer, nullable=True)  # None = unlimited/rolling
    team_a_name: Mapped[str] = mapped_column(String(64), default="Team A", nullable=False)
    team_b_name: Mapped[str] = mapped_column(String(64), default="Team B", nullable=False)
    allowed_scorekeeper_ids: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)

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


class FootballMatchClock(Base):
    __tablename__ = "football_match_clocks"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    match_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("matches.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    period: Mapped[MatchPeriod] = mapped_column(
        Enum(MatchPeriod, name="football_period_enum", native_enum=False),
        default=MatchPeriod.PRE_MATCH,
        nullable=False,
    )
    status: Mapped[ClockStatus] = mapped_column(
        Enum(ClockStatus, name="football_clock_status_enum", native_enum=False),
        default=ClockStatus.STOPPED,
        nullable=False,
    )
    running_since: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    elapsed_seconds: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    stoppage_time_minutes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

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


class FootballMatchEvent(Base):
    __tablename__ = "football_match_events"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    match_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("matches.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sequence_number: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[FootballEventType] = mapped_column(
        Enum(FootballEventType, name="football_event_type_enum", native_enum=False),
        nullable=False,
    )
    period: Mapped[MatchPeriod] = mapped_column(
        Enum(MatchPeriod, name="football_period_enum", native_enum=False),
        nullable=False,
    )
    team_side: Mapped[TeamSide | None] = mapped_column(
        Enum(TeamSide, name="football_team_side_enum", native_enum=False),
        nullable=True,
    )
    match_minute: Mapped[int] = mapped_column(Integer, nullable=False)
    stoppage_minute: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Players involved
    player_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    secondary_player_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    notes: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_shootout: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    shootout_scored: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    is_undone: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    scorekeeper_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relationships
    player: Mapped["User | None"] = relationship("User", foreign_keys=[player_id], lazy="selectin")
    secondary_player: Mapped["User | None"] = relationship("User", foreign_keys=[secondary_player_id], lazy="selectin")
    scorekeeper: Mapped["User"] = relationship("User", foreign_keys=[scorekeeper_id], lazy="selectin")

    __table_args__ = (
        UniqueConstraint("match_id", "sequence_number", name="uq_football_match_event_sequence"),
    )
