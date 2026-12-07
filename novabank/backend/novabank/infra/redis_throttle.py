"""Login lockout shared by every instance (Redis/Upstash). Same interface as the in-memory LoginThrottle."""

from __future__ import annotations

import hashlib

from ..errors import RateLimited


class RedisLoginThrottle:
    def __init__(self, client, max_failures: int, lockout_seconds: int, prefix: str = "novabank:login:"):
        self._r, self._max, self._window, self._prefix = client, max_failures, lockout_seconds, prefix

    def _key(self, key: str) -> str:
        return self._prefix + hashlib.sha256(key.encode()).hexdigest()  # no raw emails in Redis keys

    def check(self, key: str) -> None:
        n = self._r.get(self._key(key))
        if n is not None and int(n) >= self._max:
            raise RateLimited("Too many failed attempts. Try again in a few minutes.")

    def failed(self, key: str) -> None:
        k = self._key(key)
        pipe = self._r.pipeline()
        pipe.incr(k)
        pipe.expire(k, self._window)  # the window restarts on each failure, as in the in-memory version
        pipe.execute()

    def succeeded(self, key: str) -> None:
        self._r.delete(self._key(key))
