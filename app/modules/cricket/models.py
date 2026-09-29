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


class TossDecision(str, enum.Enum):
    BAT = "BAT"
    BOWL = "BOWL"


class ExtrasType(str, enum.Enum):
    NONE = "NONE"
    WIDE = "WIDE"
    NO_BALL = "NO_BALL"
    BYE = "BYE"
    LEG_BYE = "LEG_BYE"
    PENALTY = "PENALTY"


class DismissalType(str, enum.Enum):
    BOWLED = "BOWLED"
    CAUGHT = "CAUGHT"
    LBW = "LBW"
    RUN_OUT = "RUN_OUT"
    STUMPED = "STUMPED"
    HIT_WICKET = "HIT_WICKET"
    RETIRED_HURT = "RETIRED_HURT"


class CricketMatchConfig(Base):
    __tablename__ = "cricket_match_configs"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    match_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("matches.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    overs_per_innings: Mapped[int] = mapped_column(Integer, default=20, nullable=False)
    wickets_per_innings: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    total_innings: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    toss_winner_team_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID, ForeignKey("teams.id", ondelete="SET NULL"), nullable=True
    )
    toss_decision: Mapped[TossDecision | None] = mapped_column(
        Enum(TossDecision, name="toss_decision_enum", native_enum=False), nullable=True
    )
    # List of allowed scorekeeper user UUIDs as strings. Empty list means any confirmed match participant can score.
    allowed_scorekeeper_ids: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    wide_penalty_runs: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    no_ball_penalty_runs: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    reball_on_wide: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    reball_on_no_ball: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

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


class CricketInnings(Base):
    __tablename__ = "cricket_innings"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    match_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("matches.id", ondelete="CASCADE"), nullable=False, index=True
    )
    innings_number: Mapped[int] = mapped_column(Integer, nullable=False)
    batting_team_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID, ForeignKey("teams.id", ondelete="SET NULL"), nullable=True
    )
    bowling_team_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID, ForeignKey("teams.id", ondelete="SET NULL"), nullable=True
    )

    total_runs: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_wickets: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_legal_balls: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    extras_wides: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    extras_no_balls: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    extras_byes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    extras_leg_byes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    extras_penalty: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    target_runs: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_completed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # Active player pointers on field
    current_striker_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    current_non_striker_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    current_bowler_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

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
    striker: Mapped["User | None"] = relationship("User", foreign_keys=[current_striker_id], lazy="selectin")
    non_striker: Mapped["User | None"] = relationship("User", foreign_keys=[current_non_striker_id], lazy="selectin")
    bowler: Mapped["User | None"] = relationship("User", foreign_keys=[current_bowler_id], lazy="selectin")
    ball_events: Mapped[list["CricketBallEvent"]] = relationship(
        "CricketBallEvent",
        back_populates="innings",
        cascade="all, delete-orphan",
        order_by="CricketBallEvent.sequence_number.asc()",
        lazy="selectin",
    )


class CricketBallEvent(Base):
    __tablename__ = "cricket_ball_events"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    innings_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("cricket_innings.id", ondelete="CASCADE"), nullable=False, index=True
    )
    match_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("matches.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sequence_number: Mapped[int] = mapped_column(Integer, nullable=False)
    over_number: Mapped[int] = mapped_column(Integer, nullable=False)
    ball_in_over: Mapped[int] = mapped_column(Integer, nullable=False)
    is_legal_delivery: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    striker_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    non_striker_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    bowler_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )

    runs_off_bat: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    extras_type: Mapped[ExtrasType] = mapped_column(
        Enum(ExtrasType, name="extras_type_enum", native_enum=False),
        default=ExtrasType.NONE,
        nullable=False,
    )
    extras_runs: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    is_wicket: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    dismissal_type: Mapped[DismissalType | None] = mapped_column(
        Enum(DismissalType, name="dismissal_type_enum", native_enum=False), nullable=True
    )
    dismissed_player_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    fielder_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    # Auditing and Undo support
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
    innings: Mapped["CricketInnings"] = relationship("CricketInnings", back_populates="ball_events")
    striker: Mapped["User"] = relationship("User", foreign_keys=[striker_id], lazy="selectin")
    non_striker: Mapped["User"] = relationship("User", foreign_keys=[non_striker_id], lazy="selectin")
    bowler: Mapped["User"] = relationship("User", foreign_keys=[bowler_id], lazy="selectin")
    scorekeeper: Mapped["User"] = relationship("User", foreign_keys=[scorekeeper_id], lazy="selectin")
