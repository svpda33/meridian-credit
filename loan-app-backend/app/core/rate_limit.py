"""Lightweight sliding-window rate limiter dependency for sensitive FastAPI endpoints."""

from __future__ import annotations

from collections import defaultdict, deque
from threading import Lock
import time

from fastapi import HTTPException, Request, status


class SlidingWindowRateLimiter:
    def __init__(self, max_requests: int, window_seconds: int, scope: str) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.scope = scope
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def check(self, key: str) -> None:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            bucket = self._hits[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Rate limit exceeded for {self.scope}. Please retry shortly.",
                )
            bucket.append(now)


login_rate_limiter = SlidingWindowRateLimiter(max_requests=20, window_seconds=60, scope="login")
ml_rate_limiter = SlidingWindowRateLimiter(max_requests=30, window_seconds=60, scope="ml_prediction")
export_rate_limiter = SlidingWindowRateLimiter(max_requests=20, window_seconds=60, scope="csv_export")


def rate_limit(limiter: SlidingWindowRateLimiter):
    async def _dependency(request: Request) -> None:
        host = request.client.host if request.client else "unknown"
        actor = getattr(request.state, "actor", None)
        ident = f"user:{actor.user.user_id}" if actor else f"ip:{host}"
        limiter.check(ident)

    return _dependency
