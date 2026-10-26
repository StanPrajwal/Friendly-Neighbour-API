import uuid
from typing import List, Literal, Optional
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.modules.history.schemas import (
    MatchPlayerStatsRead,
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
    match_format: Optional[str] = Query(None, max_length=64, description="Only matches of this format, e.g. Box Cricket"),
    period: Literal["all", "year", "last10"] = Query("all", description="all, this calendar year, or last 10 matches"),
    db: AsyncSession = Depends(get_db),
):
    service = HistoryService(db)
    return await service.get_player_career_stats(user_id, match_format=match_format, period=period)


@router.get(
    "/matches/{match_id}/player-stats",
    response_model=MatchPlayerStatsRead,
    status_code=status.HTTP_200_OK,
    summary="Every player's numbers and rating from a completed match, with player of the match",
)
async def get_match_player_stats(
    match_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    service = HistoryService(db)
    return await service.get_match_player_stats(match_id)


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
