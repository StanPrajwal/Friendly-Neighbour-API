import uuid
from datetime import datetime
from typing import Optional
from pydantic import BaseModel, EmailStr, Field, ConfigDict


class FeedbackCreate(BaseModel):
    category: str = Field(default="GENERAL", description="Category: BUG, MATCH_ISSUE, SCOREBOARD, SUGGESTION, OTHER")
    title: str = Field(..., min_length=3, max_length=200)
    message: str = Field(..., min_length=5, max_length=5000)
    contact_email: Optional[EmailStr] = None


class FeedbackResponse(BaseModel):
    id: uuid.UUID
    user_id: Optional[uuid.UUID] = None
    category: str
    title: str
    message: str
    contact_email: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
