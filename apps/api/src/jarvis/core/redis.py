"""Redis client and a rate limiter that degrades to an in-process counter if Redis is down."""

from __future__ import annotations

import time
from collections import defaultdict

from redis.asyncio import Redis
from redis.exceptions import RedisError

from jarvis.core.logging import get_logger

log = get_logger(__name__)


def create_redis(url: str) -> Redis:
    return Redis.from_url(url, decode_responses=True, socket_timeout=2, socket_connect_timeout=2)


class RateLimiter:
    """Fixed-window counters. Never fails open: if Redis errors, counts are kept in memory."""

    def __init__(self, redis: Redis, prefix: str = "jarvis:rl") -> None:
        self.redis = redis
        self.prefix = prefix
        self._local: dict[str, list[float]] = defaultdict(list)

    def _key(self, name: str) -> str:
        return f"{self.prefix}:{name}"

    async def hits(self, name: str, window_s: int) -> int:
        try:
            value = await self.redis.get(self._key(name))
            return int(value or 0)
        except RedisError:
            log.warning("rate_limiter_redis_unavailable", op="get")
            return self._local_count(name, window_s)

    async def hit(self, name: str, window_s: int) -> int:
        try:
            pipe = self.redis.pipeline()
            pipe.incr(self._key(name))
            pipe.expire(self._key(name), window_s, nx=True)
            count, _ = await pipe.execute()
            return int(count)
        except RedisError:
            log.warning("rate_limiter_redis_unavailable", op="hit")
            self._local[name].append(time.monotonic())
            return self._local_count(name, window_s)

    async def reset(self, name: str) -> None:
        self._local.pop(name, None)
        try:
            await self.redis.delete(self._key(name))
        except RedisError:
            log.warning("rate_limiter_redis_unavailable", op="reset")

    def _local_count(self, name: str, window_s: int) -> int:
        cutoff = time.monotonic() - window_s
        entries = [t for t in self._local[name] if t >= cutoff]
        self._local[name] = entries
        return len(entries)
