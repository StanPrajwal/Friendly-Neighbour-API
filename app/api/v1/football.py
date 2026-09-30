import uuid
from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.core.websocket import football_ws_manager
from app.modules.football.schemas import (
    FootballMatchConfigCreate,
    FootballMatchClockAction,
    FootballMatchEventCreate,
    FootballLiveScoreRead,
)
from app.modules.football.service import FootballScoringService
from app.modules.users.models import User

router = APIRouter(tags=["Football Scoring Engine & Live Scoreboard"])


@router.post(
    "/matches/{match_id}/football/config",
    response_model=FootballLiveScoreRead,
    status_code=status.HTTP_200_OK,
    summary="Initialize or update football match configuration and lineup constraints",
)
async def configure_football_match(
    match_id: uuid.UUID,
    payload: FootballMatchConfigCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = FootballScoringService(db)
    await service.setup_match_config(match_id, current_user, payload)
    live_score = await service.get_live_scoreboard(match_id)
    await football_ws_manager.broadcast_score(match_id, live_score.model_dump(mode="json"))
    return live_score


@router.post(
    "/matches/{match_id}/football/clock",
    response_model=FootballLiveScoreRead,
    status_code=status.HTTP_200_OK,
    summary="Update authoritative match clock state (start, pause, resume, end period, full time, adjust)",
)
async def handle_football_clock_action(
    match_id: uuid.UUID,
    payload: FootballMatchClockAction,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = FootballScoringService(db)
    live_score = await service.handle_clock_action(match_id, current_user, payload)
    await football_ws_manager.broadcast_score(match_id, live_score.model_dump(mode="json"))
    return live_score


@router.post(
    "/matches/{match_id}/football/events",
    response_model=FootballLiveScoreRead,
    status_code=status.HTTP_201_CREATED,
    summary="Record a football match event (goal, own goal, card, substitution, shootout kick)",
)
async def record_football_event(
    match_id: uuid.UUID,
    payload: FootballMatchEventCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = FootballScoringService(db)
    live_score = await service.record_event(match_id, current_user, payload)
    await football_ws_manager.broadcast_score(match_id, live_score.model_dump(mode="json"))
    return live_score


@router.post(
    "/matches/{match_id}/football/undo",
    response_model=FootballLiveScoreRead,
    status_code=status.HTTP_200_OK,
    summary="Undo the last recorded football event and restore scoreboard state",
)
async def undo_football_event(
    match_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = FootballScoringService(db)
    live_score = await service.undo_last_event(match_id, current_user)
    await football_ws_manager.broadcast_score(match_id, live_score.model_dump(mode="json"))
    return live_score


@router.get(
    "/matches/{match_id}/football/live",
    response_model=FootballLiveScoreRead,
    status_code=status.HTTP_200_OK,
    summary="Get authoritative live football scoreboard, clock and timeline",
)
async def get_football_live_score(
    match_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    service = FootballScoringService(db)
    return await service.get_live_scoreboard(match_id)


@router.websocket("/matches/{match_id}/football/ws")
async def football_live_websocket(
    websocket: WebSocket,
    match_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    """Real-time WebSocket connection streaming live football scoreboard and event updates."""
    await football_ws_manager.connect(match_id, websocket)
    try:
        # Send initial live state on connection
        service = FootballScoringService(db)
        live_score = await service.get_live_scoreboard(match_id)
        await websocket.send_json(live_score.model_dump(mode="json"))

        # Keep connection open for incoming broadcasts / heartbeats
        while True:
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        football_ws_manager.disconnect(match_id, websocket)
    except Exception:
        football_ws_manager.disconnect(match_id, websocket)
