import uuid
from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.modules.users.models import GUID


class PlayerMatchStats(Base):
    """
    One player's numbers from one completed match, worked out from the ball-by-ball /
    event log when the match ends. Career stats are sums over these rows, which keeps
    profile pages fast and makes format/date filters simple.
    """

    __tablename__ = "player_match_stats"
    __table_args__ = (UniqueConstraint("match_id", "user_id", name="uq_player_match_stats"),)

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    match_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("matches.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    # Copied from the match so career queries don't need joins
    sport_slug: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    match_format: Mapped[str] = mapped_column(String(64), nullable=False)
    match_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    # --- Cricket: batting ---
    batted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    runs: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    balls_faced: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    fours: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    sixes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    dots_faced: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_out: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    dismissal_type: Mapped[str | None] = mapped_column(String(32), nullable=True)

    # --- Cricket: bowling ---
    balls_bowled: Mapped[int] = mapped_column(Integer, default=0, nullable=False)  # legal deliveries
    runs_conceded: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    wickets: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    maidens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    dots_bowled: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    wides: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    no_balls: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    # --- Cricket: fielding ---
    catches: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    run_outs: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    stumpings: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    # --- Football ---
    goals: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    penalty_goals: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    own_goals: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    assists: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    yellow_cards: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    red_cards: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    subbed_on: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    subbed_off: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # System performance rating for this match, 0-10. Null when the match wasn't scored
    # or the player didn't do anything the scorer recorded.
    performance_rating: Mapped[float | None] = mapped_column(Float, nullable=True)

    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
