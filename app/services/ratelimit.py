"""Fixed-window rate limit in Redis, applied to login, register and support."""
import time

from fastapi import Request

from .. import config
from ..errors import APIError
from ..redis_client import r


def limit(name: str):
    def check(request: Request) -> None:
        # The last X-Forwarded-For hop is added by the platform proxy, not the caller.
        forwarded = request.headers.get("x-forwarded-for", "").split(",")[-1].strip()
        ip = forwarded or (request.client.host if request.client else "unknown")
        key = f"rate:{name}:{ip}:{int(time.time() // 60)}"
        pipe = r.pipeline()
        pipe.incr(key)
        pipe.expire(key, 120)
        if pipe.execute()[0] > config.RATE_LIMIT_PER_MINUTE:
            raise APIError(429, "RATE_LIMITED", "Too many requests, retry in a minute")
    return check
