import enum
import uuid
from datetime import date, datetime, timezone

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.modules.users.models import GUID, Sport, User


class TournamentFormat(str, enum.Enum):
    KNOCKOUT = "KNOCKOUT"  # straight bracket
    LEAGUE = "LEAGUE"  # everyone plays everyone, top 2 play the final
    POOLS_KNOCKOUT = "POOLS_KNOCKOUT"  # one or more pools, then a bracket


class TournamentStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    REGISTRATION_OPEN = "REGISTRATION_OPEN"
    REGISTRATION_CLOSED = "REGISTRATION_CLOSED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class TieResolution(str, enum.Enum):
    SUPER_OVER = "SUPER_OVER"  # cricket default; football uses penalties
    ORGANIZER_DECIDES = "ORGANIZER_DECIDES"


class FixtureStage(str, enum.Enum):
    POOL = "POOL"
    KNOCKOUT = "KNOCKOUT"


class TournamentTeamStatus(str, enum.Enum):
    PENDING = "PENDING"  # waiting for the organizer
    APPROVED = "APPROVED"
    WAITLIST = "WAITLIST"  # approved but over the team cap
    REJECTED = "REJECTED"
    WITHDRAWN = "WITHDRAWN"


class Tournament(Base):
    __tablename__ = "tournaments"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    organizer_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("users.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    sport_id: Mapped[uuid.UUID] = mapped_column(GUID, ForeignKey("sports.id", ondelete="RESTRICT"), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    city: Mapped[str | None] = mapped_column(String(128), index=True, nullable=True)
    venue_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    match_format: Mapped[str] = mapped_column(String(64), nullable=False)  # e.g. "Box Cricket, 6 overs"

    format: Mapped[TournamentFormat] = mapped_column(
        Enum(TournamentFormat, name="tournament_format_enum", native_enum=False), nullable=False
    )
    pool_count: Mapped[int | None] = mapped_column(Integer, nullable=True)  # pools format only; 1 = one pool
    advance_per_pool: Mapped[int | None] = mapped_column(Integer, nullable=True)
    team_cap: Mapped[int] = mapped_column(Integer, nullable=False)
    roster_min: Mapped[int] = mapped_column(Integer, nullable=False)
    roster_max: Mapped[int] = mapped_column(Integer, nullable=False)
    auto_approve: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    tie_resolution: Mapped[TieResolution] = mapped_column(
        Enum(TieResolution, name="tie_resolution_enum", native_enum=False),
        default=TieResolution.SUPER_OVER,
        nullable=False,
    )
    registration_closes_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Capacity planner inputs, kept for the scheduler
    grounds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    match_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    slots_per_day: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Schedule settings, remembered from the last time fixtures were made
    first_match_time: Mapped[str | None] = mapped_column(String(5), nullable=True)  # "07:00", local time
    slot_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)

    status: Mapped[TournamentStatus] = mapped_column(
        Enum(TournamentStatus, name="tournament_status_enum", native_enum=False),
        default=TournamentStatus.DRAFT,
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    sport: Mapped["Sport"] = relationship("Sport", lazy="selectin")
    organizer: Mapped["User"] = relationship("User", lazy="selectin")
    teams: Mapped[list["TournamentTeam"]] = relationship(
        "TournamentTeam", back_populates="tournament", cascade="all, delete-orphan", lazy="selectin"
    )


class TournamentTeam(Base):
    __tablename__ = "tournament_teams"
    __table_args__ = (UniqueConstraint("tournament_id", "captain_id", name="uq_tournament_captain"),)

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tournament_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("tournaments.id", ondelete="CASCADE"), index=True, nullable=False
    )
    captain_id: Mapped[uuid.UUID] = mapped_column(GUID, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[TournamentTeamStatus] = mapped_column(
        Enum(TournamentTeamStatus, name="tournament_team_status_enum", native_enum=False),
        default=TournamentTeamStatus.PENDING,
        nullable=False,
    )
    seed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pool: Mapped[str | None] = mapped_column(String(2), nullable=True)  # "A", "B"... once drawn
    # The app-wide team this entry plays as, so matches, scorecards and team history work as usual
    team_id: Mapped[uuid.UUID | None] = mapped_column(GUID, ForeignKey("teams.id", ondelete="SET NULL"), nullable=True)
    registered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    # When the team got its current place in line (approved or waitlisted); orders the waitlist
    status_changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    tournament: Mapped["Tournament"] = relationship("Tournament", back_populates="teams")
    captain: Mapped["User"] = relationship("User", lazy="selectin")
    players: Mapped[list["TournamentPlayer"]] = relationship(
        "TournamentPlayer",
        back_populates="team",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="TournamentPlayer.added_at",
    )


class TournamentPlayer(Base):
    """A roster entry. The user is often an unclaimed guest profile the captain created by name."""

    __tablename__ = "tournament_players"
    __table_args__ = (
        # One player, one team per tournament
        UniqueConstraint("tournament_id", "user_id", name="uq_tournament_player"),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tournament_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("tournaments.id", ondelete="CASCADE"), index=True, nullable=False
    )
    team_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("tournament_teams.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(GUID, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    display_name: Mapped[str] = mapped_column(String(64), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)  # only captain and organizer see it
    jersey_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_captain: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_vice_captain: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    team: Mapped["TournamentTeam"] = relationship("TournamentTeam", back_populates="players")
    user: Mapped["User"] = relationship("User", lazy="selectin")


class TournamentFixture(Base):
    """One scheduled game in a tournament. The game itself is an ordinary match, scored as usual."""

    __tablename__ = "tournament_fixtures"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tournament_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("tournaments.id", ondelete="CASCADE"), index=True, nullable=False
    )
    stage: Mapped[FixtureStage] = mapped_column(
        Enum(FixtureStage, name="fixture_stage_enum", native_enum=False), nullable=False
    )
    pool: Mapped[str | None] = mapped_column(String(2), nullable=True)
    round: Mapped[int] = mapped_column(Integer, nullable=False)
    number: Mapped[int] = mapped_column(Integer, nullable=False)  # match number in the tournament, 1, 2, 3...
    home_team_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID, ForeignKey("tournament_teams.id", ondelete="SET NULL"), nullable=True
    )
    away_team_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID, ForeignKey("tournament_teams.id", ondelete="SET NULL"), nullable=True
    )
    # Where a knockout side comes from before it is known, e.g. "A1" or "W-QF1"
    home_source: Mapped[str | None] = mapped_column(String(16), nullable=True)
    away_source: Mapped[str | None] = mapped_column(String(16), nullable=True)
    match_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID, ForeignKey("matches.id", ondelete="SET NULL"), unique=True, nullable=True
    )
    ground: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 1-based
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    home_team: Mapped["TournamentTeam | None"] = relationship("TournamentTeam", foreign_keys=[home_team_id], lazy="selectin")
    away_team: Mapped["TournamentTeam | None"] = relationship("TournamentTeam", foreign_keys=[away_team_id], lazy="selectin")
