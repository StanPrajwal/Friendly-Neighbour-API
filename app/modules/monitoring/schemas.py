import uuid
from datetime import datetime
from typing import Dict, List, Optional
from pydantic import BaseModel


class DatabaseHealth(BaseModel):
    ok: bool
    dialect: str
    latency_ms: Optional[float] = None
    error: Optional[str] = None


class RequestStats(BaseModel):
    total: int
    by_status_class: Dict[str, int]
    avg_latency_ms: float


class LiveMatchConnections(BaseModel):
    match_id: uuid.UUID
    sport: str  # "cricket" | "football"
    title: Optional[str] = None
    status: Optional[str] = None
    connections: int


class WebSocketStats(BaseModel):
    total_connections: int
    matches: List[LiveMatchConnections]


class RateLimiterStats(BaseModel):
    name: str
    requests_per_minute: int
    hits: int
    last_hit_at: Optional[datetime] = None
    tracked_clients: int


class RecentError(BaseModel):
    occurred_at: datetime
    method: str
    path: str
    status_code: int
    error_type: str
    message: Optional[str] = None


class MonitoringSnapshot(BaseModel):
    status: str  # "ok" | "degraded"
    environment: str
    generated_at: datetime
    uptime_seconds: float
    database: DatabaseHealth
    requests: RequestStats
    websockets: WebSocketStats
    rate_limits: List[RateLimiterStats]
    recent_errors: List[RecentError]
