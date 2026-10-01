from typing import List, Optional
import uuid
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc
from app.modules.feedback.models import Feedback
from app.modules.feedback.schemas import FeedbackCreate


class FeedbackRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(self, feedback_data: FeedbackCreate, user_id: Optional[uuid.UUID] = None) -> Feedback:
        feedback = Feedback(
            user_id=user_id,
            category=feedback_data.category.upper(),
            title=feedback_data.title,
            message=feedback_data.message,
            contact_email=str(feedback_data.contact_email) if feedback_data.contact_email else None,
        )
        self.session.add(feedback)
        await self.session.flush()
        await self.session.refresh(feedback)
        return feedback

    async def list_all(self, limit: int = 50, offset: int = 0) -> List[Feedback]:
        stmt = select(Feedback).order_by(desc(Feedback.created_at)).offset(offset).limit(limit)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
