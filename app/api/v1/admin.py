from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_role
from app.core.database import get_db
from app.modules.monitoring.schemas import MonitoringSnapshot
from app.modules.monitoring.service import MonitoringService
from app.modules.users.models import User, UserRole

router = APIRouter(prefix="/admin", tags=["Admin"])


@router.get(
    "/monitoring",
    response_model=MonitoringSnapshot,
    status_code=status.HTTP_200_OK,
    summary="Operational snapshot: API/DB health, live WebSocket viewers, rate-limit hits, recent errors (Admin only)",
)
async def get_monitoring_snapshot(
    current_user: User = Depends(require_role(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Metrics are per API worker process and reset when the process restarts."""
    return await MonitoringService(db).get_snapshot()
