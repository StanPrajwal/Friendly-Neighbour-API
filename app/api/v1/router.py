from fastapi import APIRouter
from app.api.v1.auth import router as auth_router
from app.api.v1.health import router as health_router
from app.api.v1.users import router as users_router
from app.api.v1.teams import router as teams_router
from app.api.v1.matches import router as matches_router
from app.api.v1.venues import router as venues_router
from app.api.v1.cricket import router as cricket_router
from app.api.v1.football import router as football_router
from app.api.v1.notifications import router as notifications_router
from app.api.v1.history import router as history_router
from app.api.v1.feedback import router as feedback_router
from app.api.v1.admin import router as admin_router
from app.api.v1.match_requests import router as match_requests_router
from app.api.v1.tournaments import router as tournaments_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(auth_router)
api_router.include_router(users_router)
api_router.include_router(teams_router)
api_router.include_router(matches_router)
api_router.include_router(venues_router)
api_router.include_router(cricket_router)
api_router.include_router(football_router)
api_router.include_router(notifications_router)
api_router.include_router(history_router)
api_router.include_router(feedback_router)
api_router.include_router(admin_router)
api_router.include_router(match_requests_router)
api_router.include_router(tournaments_router)


