import time
from collections import defaultdict, deque
from typing import Deque, Dict, Optional

# Admin polling should not inflate the traffic it reports on
EXCLUDED_PATHS = {"/api/v1/admin/monitoring"}
MAX_ERROR_MESSAGE_LENGTH = 300


class MonitoringRegistry:
    """In-process operational metrics for the admin monitoring page.

    Counters live in this worker's memory: they reset on restart and each worker
    process keeps its own. Move to a shared store (Redis/Prometheus) before scaling out.
    """

    def __init__(self, max_errors: int = 50):
        self.max_errors = max_errors
        self.reset()

    def reset(self) -> None:
        self.started_at = time.time()
        self.requests_total = 0
        self.total_latency_ms = 0.0
        self.by_status_class: Dict[str, int] = {"2xx": 0, "3xx": 0, "4xx": 0, "5xx": 0}
        self.rate_limit_hits: Dict[str, int] = defaultdict(int)
        self.rate_limit_last_hit: Dict[str, float] = {}
        self.recent_errors: Deque[dict] = deque(maxlen=self.max_errors)

    def record_request(self, path: str, status_code: int, latency_ms: float) -> None:
        if path in EXCLUDED_PATHS:
            return
        self.requests_total += 1
        self.total_latency_ms += latency_ms
        bucket = f"{status_code // 100}xx"
        if bucket in self.by_status_class:
            self.by_status_class[bucket] += 1

    def record_rate_limit_hit(self, limiter_name: str) -> None:
        self.rate_limit_hits[limiter_name] += 1
        self.rate_limit_last_hit[limiter_name] = time.time()

    def record_error(
        self,
        method: str,
        path: str,
        status_code: int,
        error_type: str,
        message: Optional[str] = None,
    ) -> None:
        if message and len(message) > MAX_ERROR_MESSAGE_LENGTH:
            message = message[:MAX_ERROR_MESSAGE_LENGTH] + "…"
        self.recent_errors.appendleft(
            {
                "occurred_at": time.time(),
                "method": method,
                "path": path,
                "status_code": status_code,
                "error_type": error_type,
                "message": message,
            }
        )

    @property
    def uptime_seconds(self) -> float:
        return time.time() - self.started_at

    @property
    def avg_latency_ms(self) -> float:
        return self.total_latency_ms / self.requests_total if self.requests_total else 0.0


monitoring = MonitoringRegistry()
