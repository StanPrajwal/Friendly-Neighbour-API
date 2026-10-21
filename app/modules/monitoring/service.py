import time
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Tuple
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.monitoring import MonitoringRegistry, monitoring
from app.core.rate_limit import ALL_RATE_LIMITERS, InMemoryRateLimiter
from app.core.websocket import ConnectionManager, cricket_ws_manager, football_ws_manager
from app.modules.matches.models import Match
from app.modules.monitoring.schemas import (
    DatabaseHealth,
    LiveMatchConnections,
    MonitoringSnapshot,
    RateLimiterStats,
    RecentError,
    RequestStats,
    WebSocketStats,
)


def _to_datetime(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, tz=timezone.utc)


class MonitoringService:
    def __init__(
        self,
        session: AsyncSession,
        registry: MonitoringRegistry = monitoring,
        ws_managers: Dict[str, ConnectionManager] = None,
        rate_limiters: List[InMemoryRateLimiter] = None,
    ):
        self.session = session
        self.registry = registry
        self.ws_managers = ws_managers or {"cricket": cricket_ws_manager, "football": football_ws_manager}
        self.rate_limiters = rate_limiters if rate_limiters is not None else ALL_RATE_LIMITERS

    async def get_snapshot(self) -> MonitoringSnapshot:
        database = await self._check_database()
        return MonitoringSnapshot(
            status="ok" if database.ok else "degraded",
            environment=settings.ENVIRONMENT,
            generated_at=datetime.now(timezone.utc),
            uptime_seconds=round(self.registry.uptime_seconds, 1),
            database=database,
            requests=RequestStats(
                total=self.registry.requests_total,
                by_status_class=dict(self.registry.by_status_class),
                avg_latency_ms=round(self.registry.avg_latency_ms, 2),
            ),
            websockets=await self._websocket_stats() if database.ok else self._websocket_stats_without_titles(),
            rate_limits=[
                RateLimiterStats(
                    name=limiter.name,
                    requests_per_minute=limiter.requests_per_minute,
                    hits=self.registry.rate_limit_hits.get(limiter.name, 0),
                    last_hit_at=_to_datetime(self.registry.rate_limit_last_hit[limiter.name])
                    if limiter.name in self.registry.rate_limit_last_hit
                    else None,
                    tracked_clients=len(limiter.requests),
                )
                for limiter in self.rate_limiters
            ],
            recent_errors=[
                RecentError(**{**err, "occurred_at": _to_datetime(err["occurred_at"])})
                for err in self.registry.recent_errors
            ],
        )

    async def _check_database(self) -> DatabaseHealth:
        dialect = self.session.bind.dialect.name if self.session.bind else "unknown"
        started = time.perf_counter()
        try:
            await self.session.execute(text("SELECT 1"))
        except Exception as exc:
            return DatabaseHealth(ok=False, dialect=dialect, error=type(exc).__name__)
        return DatabaseHealth(ok=True, dialect=dialect, latency_ms=round((time.perf_counter() - started) * 1000, 2))

    def _connection_counts(self) -> List[Tuple[str, uuid.UUID, int]]:
        return [
            (sport, match_id, len(sockets))
            for sport, manager in self.ws_managers.items()
            for match_id, sockets in list(manager.active_connections.items())
            if sockets
        ]

    def _websocket_stats_without_titles(self) -> WebSocketStats:
        counts = self._connection_counts()
        return WebSocketStats(
            total_connections=sum(c for _, _, c in counts),
            matches=[LiveMatchConnections(match_id=m, sport=s, connections=c) for s, m, c in counts],
        )

    async def _websocket_stats(self) -> WebSocketStats:
        counts = self._connection_counts()
        details: Dict[uuid.UUID, Tuple[str, str]] = {}
        if counts:
            rows = await self.session.execute(
                select(Match.id, Match.title, Match.status).where(Match.id.in_({m for _, m, _ in counts}))
            )
            details = {row.id: (row.title, row.status.value) for row in rows}

        matches = [
            LiveMatchConnections(
                match_id=match_id,
                sport=sport,
                title=details.get(match_id, (None, None))[0],
                status=details.get(match_id, (None, None))[1],
                connections=count,
            )
            for sport, match_id, count in counts
        ]
        matches.sort(key=lambda m: m.connections, reverse=True)
        return WebSocketStats(total_connections=sum(m.connections for m in matches), matches=matches)
