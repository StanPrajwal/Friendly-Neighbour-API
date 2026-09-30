import uuid
from typing import List
from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.modules.history.schemas import (
    PlayerCareerStatsRead,
    PlayerMatchHistoryItem,
    TeamMatchHistoryItem,
    TeamPerformanceStatsRead,
)
from app.modules.history.service import HistoryService

router = APIRouter(tags=["Match History & Performance Statistics"])


@router.get(
    "/users/{user_id}/matches",
    response_model=List[PlayerMatchHistoryItem],
    status_code=status.HTTP_200_OK,
    summary="Get user match participation history with results and scorecards",
)
async def get_user_match_history(
    user_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    service = HistoryService(db)
    return await service.get_player_match_history(user_id)


@router.get(
    "/users/{user_id}/stats",
    response_model=PlayerCareerStatsRead,
    status_code=status.HTTP_200_OK,
    summary="Get verified sports statistics aggregated from completed matches",
)
async def get_user_career_stats(
    user_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    service = HistoryService(db)
    return await service.get_player_career_stats(user_id)


@router.get(
    "/teams/{team_id}/matches",
    response_model=List[TeamMatchHistoryItem],
    status_code=status.HTTP_200_OK,
    summary="Get team fixture and match history",
)
async def get_team_match_history(
    team_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    service = HistoryService(db)
    return await service.get_team_match_history(team_id)


@router.get(
    "/teams/{team_id}/stats",
    response_model=TeamPerformanceStatsRead,
    status_code=status.HTTP_200_OK,
    summary="Get team performance statistics from completed fixtures",
)
async def get_team_performance_stats(
    team_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    service = HistoryService(db)
    return await service.get_team_performance_stats(team_id)
