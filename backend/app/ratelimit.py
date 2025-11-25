"""Per-IP fixed-window rate limits on the endpoints anyone can hit (spec §3 abuse limits).

One Redis counter per (rule, client IP, window). Over the limit → 429 `rate_limited` with a
Retry-After header. If Redis is unreachable the limiter lets the request through and logs:
abuse protection must never take the site down.
"""

import logging
import time
from collections.abc import Awaitable, Callable

from fastapi import HTTPException, Request

log = logging.getLogger(__name__)

# rule -> (requests allowed, window seconds)
RULES: dict[str, tuple[int, int]] = {
    "signup": (5, 3600),
    "login": (10, 60),
    "join": (10, 60),
    "demo": (10, 3600),
}


def client_ip(request: Request) -> str:
    """The caller's IP: the trusted proxy header when configured and present, else the peer."""
    header = request.app.state.settings.client_ip_header
    if header:
        value = request.headers.get(header)
        if value:
            return value.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def rate_limit(rule: str) -> Callable[[Request], Awaitable[None]]:
    """FastAPI dependency enforcing `RULES[rule]` for the calling IP."""

    async def check(request: Request) -> None:
        if not request.app.state.settings.rate_limits_enabled:
            return
        limit, window = RULES[rule]
        now = int(time.time())
        key = f"rl:{rule}:{client_ip(request)}:{now // window}"
        try:
            redis = request.app.state.redis
            count = int(await redis.incr(key))
            if count == 1:
                await redis.expire(key, window)
        except Exception:
            log.warning("rate limiter unavailable; letting %s through", rule, exc_info=True)
            return
        if count > limit:
            raise HTTPException(
                429, "rate_limited", headers={"Retry-After": str(window - now % window)}
            )

    return check
