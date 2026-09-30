import uuid
from typing import List, Optional
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import EntityNotFoundException, ForbiddenException
from app.modules.notifications.models import Notification, NotificationType
from app.modules.notifications.repository import NotificationRepository
from app.modules.notifications.schemas import (
    NotificationRead,
    NotificationListResponse,
    NotificationUnreadCountRead,
)


class NotificationService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.repo = NotificationRepository(session)

    async def send_notification(
        self,
        user_id: uuid.UUID,
        notification_type: NotificationType,
        title: str,
        message: str,
        data: Optional[dict] = None,
    ) -> Notification:
        notification = await self.repo.create(
            user_id=user_id,
            notification_type=notification_type,
            title=title,
            message=message,
            data=data,
        )
        return notification

    async def notify_users(
        self,
        user_ids: List[uuid.UUID],
        notification_type: NotificationType,
        title: str,
        message: str,
        data: Optional[dict] = None,
    ) -> List[Notification]:
        created = []
        for uid in set(user_ids):
            notif = await self.send_notification(
                user_id=uid,
                notification_type=notification_type,
                title=title,
                message=message,
                data=data,
            )
            created.append(notif)
        return created

    async def get_user_notifications(
        self,
        user_id: uuid.UUID,
        unread_only: bool = False,
        skip: int = 0,
        limit: int = 50,
    ) -> NotificationListResponse:
        items, total = await self.repo.list_user_notifications(
            user_id=user_id,
            unread_only=unread_only,
            skip=skip,
            limit=limit,
        )
        unread_count = await self.repo.count_unread(user_id)
        return NotificationListResponse(
            items=[NotificationRead.model_validate(n) for n in items],
            total=total,
            unread_count=unread_count,
        )

    async def get_unread_count(self, user_id: uuid.UUID) -> NotificationUnreadCountRead:
        count = await self.repo.count_unread(user_id)
        return NotificationUnreadCountRead(unread_count=count)

    async def mark_as_read(
        self, notification_id: uuid.UUID, user_id: uuid.UUID
    ) -> NotificationRead:
        notif = await self.repo.mark_as_read(notification_id, user_id)
        if not notif:
            existing = await self.repo.get_by_id(notification_id)
            if not existing:
                raise EntityNotFoundException("Notification", notification_id)
            raise ForbiddenException("You cannot mark another user's notification as read.")
        await self.session.commit()
        return NotificationRead.model_validate(notif)

    async def mark_all_as_read(self, user_id: uuid.UUID) -> int:
        count = await self.repo.mark_all_as_read(user_id)
        await self.session.commit()
        return count
