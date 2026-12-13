"""Small in-memory TTL cache and an interval rate limiter (both single-process)."""
import asyncio
import functools
import time
from typing import Any, Awaitable, Callable


class TTLCache:
    def __init__(self, max_items: int = 512):
        self._data: dict[str, tuple[float, Any]] = {}
        self._max = max_items

    def get(self, key: str) -> Any | None:
        item = self._data.get(key)
        if not item:
            return None
        expires, value = item
        if expires < time.monotonic():
            self._data.pop(key, None)
            return None
        return value

    def set(self, key: str, value: Any, ttl: float) -> None:
        if len(self._data) >= self._max:
            # evict the entry closest to expiry
            oldest = min(self._data, key=lambda k: self._data[k][0])
            self._data.pop(oldest, None)
        self._data[key] = (time.monotonic() + ttl, value)

    def clear(self) -> None:
        self._data.clear()


CACHE = TTLCache()


def cached(ttl: float) -> Callable:
    """Cache an async tool's result for `ttl` seconds. Only results with status == 'ok' are cached."""

    def deco(fn: Callable[..., Awaitable[dict]]):
        @functools.wraps(fn)
        async def wrapper(*args, **kwargs):
            key = f"{fn.__module__}.{fn.__qualname__}|{args!r}|{sorted(kwargs.items())!r}"
            hit = CACHE.get(key)
            if hit is not None:
                return hit
            result = await fn(*args, **kwargs)
            if isinstance(result, dict) and result.get("status") == "ok":
                CACHE.set(key, result, ttl)
            return result

        return wrapper

    return deco


class RateLimiter:
    """Spaces calls at least 1/per_second apart. No locks needed: the slot is claimed synchronously."""

    def __init__(self, per_second: float):
        self.interval = 1.0 / per_second
        self._next = 0.0

    async def wait(self) -> None:
        now = time.monotonic()
        slot = max(now, self._next)
        self._next = slot + self.interval
        if slot > now:
            await asyncio.sleep(slot - now)
