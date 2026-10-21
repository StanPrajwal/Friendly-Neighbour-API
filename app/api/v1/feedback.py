from typing import List, Optional
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.rate_limit import feedback_rate_limiter
from app.api.deps import get_optional_current_user, require_role
from app.modules.users.models import User, UserRole
from app.modules.feedback.schemas import FeedbackCreate, FeedbackResponse
from app.modules.feedback.service import FeedbackService

router = APIRouter(prefix="/feedback", tags=["Feedback"])


@router.post(
    "",
    response_model=FeedbackResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(feedback_rate_limiter)],
    summary="Submit user feedback or bug report",
)
async def submit_feedback(
    payload: FeedbackCreate,
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Allows beta users to submit bug reports, scoreboard feedback, and feature suggestions."""
    service = FeedbackService(db)
    user_id = current_user.id if current_user else None
    feedback = await service.submit_feedback(payload, user_id=user_id)
    await db.commit()
    return feedback


@router.get(
    "",
    response_model=List[FeedbackResponse],
    summary="List feedback submissions (Admin only)",
)
async def list_feedback(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(require_role(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    service = FeedbackService(db)
    return await service.get_recent_feedback(limit=limit, offset=offset)
