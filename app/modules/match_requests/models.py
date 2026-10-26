import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, Enum, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.modules.matches.models import Match
from app.modules.users.models import GUID, User


class MatchRequestStatus(str, enum.Enum):
    PENDING = "PENDING"
    ACCEPTED = "ACCEPTED"
    DECLINED = "DECLINED"
    CANCELLED = "CANCELLED"  # withdrawn by the organizer, or the match was cancelled
    EXPIRED = "EXPIRED"


class DeclineReason(str, enum.Enum):
    NOT_FREE = "NOT_FREE"
    TOO_FAR = "TOO_FAR"
    NOT_MY_LEVEL = "NOT_MY_LEVEL"


class MatchRequest(Base):
    """An organizer asking a findable player to join their match."""

    __tablename__ = "match_requests"
    __table_args__ = (
        # One row per match and player; re-sending after a cancel/expiry reuses it
        UniqueConstraint("match_id", "player_id", name="uq_match_request"),
        Index("ix_match_requests_player_status", "player_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    match_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("matches.id", ondelete="CASCADE"), index=True, nullable=False
    )
    organizer_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    player_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[MatchRequestStatus] = mapped_column(
        Enum(MatchRequestStatus, name="match_request_status_enum", native_enum=False),
        default=MatchRequestStatus.PENDING,
        nullable=False,
    )
    decline_reason: Mapped[DeclineReason | None] = mapped_column(
        Enum(DeclineReason, name="decline_reason_enum", native_enum=False), nullable=True
    )
    # CONFIRMED or WAITLIST, once accepted
    resulting_participant_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    match: Mapped["Match"] = relationship("Match", lazy="selectin")
    organizer: Mapped["User"] = relationship("User", foreign_keys=[organizer_id], lazy="selectin")
    player: Mapped["User"] = relationship("User", foreign_keys=[player_id], lazy="selectin")
