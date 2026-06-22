import time

from fastapi import HTTPException, status
from redis import Redis
from redis.exceptions import RedisError

from app.config import settings


class RateLimiter:
    def __init__(self, client: Redis, limit: int) -> None:
        self.client = client
        self.limit = limit

    def check(self, user_id: str) -> None:
        hour = int(time.time() // 3600)
        key = f"rate-limit:{user_id}:{hour}"
        try:
            with self.client.pipeline(transaction=True) as pipe:
                pipe.incr(key)
                pipe.expire(key, 3700)
                count, _ = pipe.execute()
        except RedisError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Rate limiting service is unavailable",
            ) from exc
        if count > self.limit:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="User notification rate limit exceeded",
                headers={"Retry-After": "3600"},
            )


redis_client = Redis.from_url(settings.redis_url, decode_responses=True)
rate_limiter = RateLimiter(redis_client, settings.rate_limit_per_hour)
