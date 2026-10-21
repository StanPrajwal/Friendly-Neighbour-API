import uuid
from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.core.websocket import cricket_ws_manager
from app.modules.cricket.schemas import (
    CricketMatchConfigCreate,
    CricketBallEventCreate,
    CricketInningsStart,
    CricketBowlerChange,
    CricketLiveScoreRead,
    CricketFullScorecardRead,
)
from app.modules.cricket.service import CricketScoringService
from app.modules.users.models import User

router = APIRouter(tags=["Cricket Scoring Engine & Live Scoreboard"])


@router.post(
    "/matches/{match_id}/cricket/config",
    response_model=CricketLiveScoreRead,
    status_code=status.HTTP_200_OK,
    summary="Initialize cricket match configuration, toss and opening pair",
)
async def configure_cricket_match(
    match_id: uuid.UUID,
    payload: CricketMatchConfigCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = CricketScoringService(db)
    await service.setup_match_config(match_id, current_user, payload)
    live_score = await service.get_live_scoreboard(match_id)
    await cricket_ws_manager.broadcast_score(match_id, live_score.model_dump(mode="json"))
    return live_score


@router.post(
    "/matches/{match_id}/cricket/ball",
    response_model=CricketLiveScoreRead,
    status_code=status.HTTP_201_CREATED,
    summary="Record a delivery (dot, runs, extras, wicket, over end)",
)
async def record_delivery(
    match_id: uuid.UUID,
    payload: CricketBallEventCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = CricketScoringService(db)
    live_score = await service.record_ball_delivery(match_id, current_user, payload)
    await cricket_ws_manager.broadcast_score(match_id, live_score.model_dump(mode="json"))
    return live_score


@router.post(
    "/matches/{match_id}/cricket/innings",
    response_model=CricketLiveScoreRead,
    status_code=status.HTTP_201_CREATED,
    summary="Start the next innings with the new batting side's openers and bowler",
)
async def start_next_innings(
    match_id: uuid.UUID,
    payload: CricketInningsStart,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = CricketScoringService(db)
    live_score = await service.start_next_innings(match_id, current_user, payload)
    await cricket_ws_manager.broadcast_score(match_id, live_score.model_dump(mode="json"))
    return live_score


@router.put(
    "/matches/{match_id}/cricket/bowler",
    response_model=CricketLiveScoreRead,
    status_code=status.HTTP_200_OK,
    summary="Change the current bowler (e.g. at the start of a new over)",
)
async def change_bowler(
    match_id: uuid.UUID,
    payload: CricketBowlerChange,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = CricketScoringService(db)
    live_score = await service.change_bowler(match_id, current_user, payload)
    await cricket_ws_manager.broadcast_score(match_id, live_score.model_dump(mode="json"))
    return live_score


@router.post(
    "/matches/{match_id}/cricket/undo",
    response_model=CricketLiveScoreRead,
    status_code=status.HTTP_200_OK,
    summary="Undo the last recorded delivery and restore state",
)
async def undo_delivery(
    match_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = CricketScoringService(db)
    live_score = await service.undo_last_delivery(match_id, current_user)
    await cricket_ws_manager.broadcast_score(match_id, live_score.model_dump(mode="json"))
    return live_score


@router.get(
    "/matches/{match_id}/cricket/live",
    response_model=CricketLiveScoreRead,
    status_code=status.HTTP_200_OK,
    summary="Get current live scoreboard with recent deliveries, active batsmen & bowler",
)
async def get_live_score(
    match_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    service = CricketScoringService(db)
    return await service.get_live_scoreboard(match_id)


@router.get(
    "/matches/{match_id}/cricket/scorecard",
    response_model=CricketFullScorecardRead,
    status_code=status.HTTP_200_OK,
    summary="Get full detailed multi-innings scorecard",
)
async def get_full_scorecard(
    match_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    service = CricketScoringService(db)
    return await service.get_full_scorecard(match_id)


@router.websocket("/matches/{match_id}/cricket/ws")
async def cricket_live_websocket(
    websocket: WebSocket,
    match_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    """Real-time WebSocket connection streaming instantaneous ball-by-ball updates."""
    await cricket_ws_manager.connect(match_id, websocket)
    try:
        # Send initial live state on connection
        service = CricketScoringService(db)
        live_score = await service.get_live_scoreboard(match_id)
        await websocket.send_json(live_score.model_dump(mode="json"))

        # Keep connection open for incoming broadcasts
        while True:
            # Client can send ping / heartbeat
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        cricket_ws_manager.disconnect(match_id, websocket)
    except Exception:
        cricket_ws_manager.disconnect(match_id, websocket)
