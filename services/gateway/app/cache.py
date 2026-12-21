"""Shared response cache + fixed-window rate limiter.

Uses Redis when REDIS_URL is set, so several gateway replicas share one cache and one
set of rate-limit counters. If Redis is missing or goes down, it falls back to a
per-process dict instead of failing requests.
"""
import json
import logging
import os
import time

log = logging.getLogger("gateway.cache")

REDIS_URL = os.getenv("REDIS_URL", "")


class Cache:
    def __init__(self, url: str = REDIS_URL):
        self.memory: dict[str, tuple[float, dict]] = {}
        self.windows: dict[str, tuple[float, int]] = {}
        self.redis = None
        if url:
            import redis.asyncio as aioredis

            self.redis = aioredis.from_url(url, socket_connect_timeout=1, socket_timeout=1)

    @property
    def backend(self) -> str:
        return "redis" if self.redis is not None else "memory"

    async def get(self, key: str) -> dict | None:
        if self.redis is not None:
            try:
                raw = await self.redis.get(key)
                return json.loads(raw) if raw else None
            except Exception as exc:
                log.warning("redis get failed, using memory: %s", exc)
        hit = self.memory.get(key)
        if hit and time.time() < hit[0]:
            return hit[1]
        return None

    async def set(self, key: str, value: dict, ttl: int) -> None:
        if self.redis is not None:
            try:
                await self.redis.set(key, json.dumps(value), ex=ttl)
                return
            except Exception as exc:
                log.warning("redis set failed, using memory: %s", exc)
        self.memory[key] = (time.time() + ttl, value)

    async def hit(self, key: str, window: int = 60) -> int:
        """Count one event in the current window and return the running total."""
        if self.redis is not None:
            try:
                bucket = f"rl:{key}:{int(time.time() // window)}"
                pipe = self.redis.pipeline()
                pipe.incr(bucket)
                pipe.expire(bucket, window)
                return int((await pipe.execute())[0])
            except Exception as exc:
                log.warning("redis rate limit failed, using memory: %s", exc)
        now = time.time()
        start, count = self.windows.get(key, (now, 0))
        if now - start >= window:
            start, count = now, 0
        self.windows[key] = (start, count + 1)
        return count + 1

    async def ping(self) -> bool:
        if self.redis is None:
            return True
        try:
            return bool(await self.redis.ping())
        except Exception:
            return False
