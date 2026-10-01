from typing import List, Optional
import uuid
from sqlalchemy.ext.asyncio import AsyncSession
from app.modules.feedback.repository import FeedbackRepository
from app.modules.feedback.schemas import FeedbackCreate
from app.modules.feedback.models import Feedback
from app.core.logging import logger


class FeedbackService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.repo = FeedbackRepository(session)

    async def submit_feedback(
        self, feedback_data: FeedbackCreate, user_id: Optional[uuid.UUID] = None
    ) -> Feedback:
        feedback = await self.repo.create(feedback_data, user_id)
        logger.info(
            f"Beta Feedback submitted: category={feedback.category}, title={feedback.title}, user_id={user_id}"
        )
        return feedback

    async def get_recent_feedback(self, limit: int = 50, offset: int = 0) -> List[Feedback]:
        return await self.repo.list_all(limit, offset)
