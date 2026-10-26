import time
from collections import defaultdict
from typing import Dict, List
from fastapi import Request
from app.core.exceptions import AppException
from app.core.monitoring import monitoring


class InMemoryRateLimiter:
    """Lightweight in-memory sliding-window rate limiter for beta release.
    Does not require external infrastructure like Redis.

    Note: state is per-process, so with multiple workers each worker enforces
    its own window. Move to a shared store (Redis) before scaling out.
    """

    def __init__(self, name: str, requests_per_minute: int = 20, skip_in_testing: bool = True):
        self.name = name
        self.requests_per_minute = requests_per_minute
        self.window_seconds = 60
        self.skip_in_testing = skip_in_testing
        # mapping: key (e.g. client IP) -> list of timestamps
        self.requests: Dict[str, List[float]] = defaultdict(list)
        self._last_sweep = 0.0

    def _cleanup(self, now: float, key: str) -> None:
        cutoff = now - self.window_seconds
        self.requests[key] = [ts for ts in self.requests[key] if ts > cutoff]

    def _sweep(self, now: float) -> None:
        """Drop idle keys so the map doesn't grow without bound."""
        if now - self._last_sweep < self.window_seconds:
            return
        cutoff = now - self.window_seconds
        for key in [k for k, stamps in self.requests.items() if not stamps or stamps[-1] <= cutoff]:
            del self.requests[key]
        self._last_sweep = now

    @staticmethod
    def _client_ip(request: Request) -> str:
        from app.core.config import settings

        peer = request.client.host if request.client else "unknown"
        # Only honour X-Forwarded-For when the direct peer is a proxy we trust;
        # otherwise any client could rotate the header to dodge the limit.
        if peer in settings.TRUSTED_PROXIES:
            forwarded = request.headers.get("X-Forwarded-For")
            if forwarded:
                return forwarded.split(",")[0].strip()
        return peer

    async def __call__(self, request: Request) -> None:
        from app.core.config import settings
        if self.skip_in_testing and settings.ENVIRONMENT == "testing":
            return

        client_ip = self._client_ip(request)

        now = time.time()
        self._sweep(now)
        self._cleanup(now, client_ip)

        if len(self.requests[client_ip]) >= self.requests_per_minute:
            monitoring.record_rate_limit_hit(self.name)
            raise AppException(
                status_code=429,
                code="RATE_LIMITED",
                message=f"Rate limit exceeded. Maximum {self.requests_per_minute} requests per minute allowed.",
            )

        self.requests[client_ip].append(now)


# Pre-configured rate limiters for sensitive routes
auth_rate_limiter = InMemoryRateLimiter("auth", requests_per_minute=15)
refresh_rate_limiter = InMemoryRateLimiter("token-refresh", requests_per_minute=30)
feedback_rate_limiter = InMemoryRateLimiter("feedback", requests_per_minute=10)
# Guest joins need no account, so cap them to stop one client filling a match with fake names
guest_join_rate_limiter = InMemoryRateLimiter("guest-join", requests_per_minute=5)

ALL_RATE_LIMITERS = [auth_rate_limiter, refresh_rate_limiter, feedback_rate_limiter, guest_join_rate_limiter]
