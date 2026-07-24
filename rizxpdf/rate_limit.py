import time
from collections import defaultdict, deque
from threading import Lock


class FixedWindowRateLimiter:
    def __init__(self, limit_per_minute: int):
        self.limit_per_minute = limit_per_minute
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def allow(self, identity: str) -> tuple[bool, int]:
        now = time.monotonic()
        window_start = now - 60
        with self._lock:
            hits = self._hits[identity]
            while hits and hits[0] < window_start:
                hits.popleft()
            remaining = self.limit_per_minute - len(hits)
            if remaining <= 0:
                return False, 0
            hits.append(now)
            return True, remaining - 1

