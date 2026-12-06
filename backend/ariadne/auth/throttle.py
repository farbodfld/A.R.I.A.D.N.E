"""Slows down password guessing: after too many failures for an email or a client address,
login is refused for a while. In memory, per process (one api process per install)."""
import time
from collections import defaultdict, deque


class Throttle:
    def __init__(self, max_failures: int = 10, window_seconds: int = 900, clock=time.monotonic):
        self.max = max_failures
        self.window = window_seconds
        self.clock = clock
        self._fails: dict[str, deque] = defaultdict(deque)

    def _prune(self, key: str) -> deque:
        q = self._fails[key]
        cutoff = self.clock() - self.window
        while q and q[0] < cutoff:
            q.popleft()
        return q

    def blocked(self, *keys: str) -> bool:
        return any(len(self._prune(k)) >= self.max for k in keys if k)

    def fail(self, *keys: str) -> None:
        for k in keys:
            if k:
                self._prune(k).append(self.clock())

    def reset(self, *keys: str) -> None:
        for k in keys:
            self._fails.pop(k, None)


login_throttle = Throttle()
