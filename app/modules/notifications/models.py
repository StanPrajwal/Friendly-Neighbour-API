import uuid
from datetime import datetime, timezone
import enum
from sqlalchemy import (
    String,
    Boolean,
    DateTime,
    ForeignKey,
    Enum,
    JSON,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.modules.users.models import GUID


class NotificationType(str, enum.Enum):
    TEAM_INVITATION = "TEAM_INVITATION"
    MEMBERSHIP_REQUEST = "MEMBERSHIP_REQUEST"
    MATCH_CHALLENGE = "MATCH_CHALLENGE"
    MATCH_ACCEPTANCE = "MATCH_ACCEPTANCE"
    MATCH_CANCELLATION = "MATCH_CANCELLATION"
    MATCH_DETAILS_UPDATED = "MATCH_DETAILS_UPDATED"
    UPCOMING_MATCH_REMINDER = "UPCOMING_MATCH_REMINDER"
    MATCH_COMPLETED = "MATCH_COMPLETED"
    SCORE_UPDATE = "SCORE_UPDATE"
    MATCH_REQUEST = "MATCH_REQUEST"
    MATCH_REQUEST_ACCEPTED = "MATCH_REQUEST_ACCEPTED"
    MATCH_REQUEST_DECLINED = "MATCH_REQUEST_DECLINED"
    TOURNAMENT_TEAM_REGISTERED = "TOURNAMENT_TEAM_REGISTERED"
    TOURNAMENT_TEAM_STATUS = "TOURNAMENT_TEAM_STATUS"


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[uuid.UUID] = mapped_column(
        GUID(), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    type: Mapped[NotificationType] = mapped_column(
        Enum(NotificationType), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(128), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    data: Mapped[dict] = mapped_column(JSON, nullable=True)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, index=True, nullable=False)
    read_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True,
    )

    user: Mapped["User"] = relationship("User", backref="notifications")
