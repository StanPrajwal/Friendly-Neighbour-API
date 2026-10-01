import time
from collections import defaultdict
from typing import Dict, List
from fastapi import Request
from app.core.exceptions import AppException


class InMemoryRateLimiter:
    """Lightweight in-memory sliding-window rate limiter for beta release.
    Does not require external infrastructure like Redis.
    """

    def __init__(self, requests_per_minute: int = 20):
        self.requests_per_minute = requests_per_minute
        self.window_seconds = 60
        # mapping: key (e.g. client IP) -> list of timestamps
        self.requests: Dict[str, List[float]] = defaultdict(list)

    def _cleanup(self, now: float, key: str) -> None:
        cutoff = now - self.window_seconds
        self.requests[key] = [ts for ts in self.requests[key] if ts > cutoff]

    async def __call__(self, request: Request) -> None:
        from app.core.config import settings
        if settings.ENVIRONMENT == "testing":
            return

        # Extract client IP (handle proxies if X-Forwarded-For is present)
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            client_ip = forwarded.split(",")[0].strip()
        else:
            client_ip = request.client.host if request.client else "unknown"

        now = time.time()
        self._cleanup(now, client_ip)

        if len(self.requests[client_ip]) >= self.requests_per_minute:
            raise AppException(
                status_code=429,
                detail=f"Rate limit exceeded. Maximum {self.requests_per_minute} requests per minute allowed.",
            )

        self.requests[client_ip].append(now)


# Pre-configured rate limiters for sensitive routes
auth_rate_limiter = InMemoryRateLimiter(requests_per_minute=15)
feedback_rate_limiter = InMemoryRateLimiter(requests_per_minute=10)
