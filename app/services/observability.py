"""Process-local counters and rolling-window admission control."""
from collections import deque
from math import ceil
from threading import Lock
from time import monotonic


class RequestControls:
    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.lock = Lock()
        self.clients: dict[str, deque[float]] = {}
        self.requests = 0
        self.refusals = 0
        self.errors = 0
        self.total_latency_ms = 0.0

    def admit(self, ip: str) -> int:
        now = monotonic()
        with self.lock:
            stale = [key for key, times in self.clients.items() if times[-1] <= now - 60]
            for key in stale:
                del self.clients[key]
            if ip not in self.clients and len(self.clients) >= 10000:
                return 60
            times = self.clients.setdefault(ip, deque())
            while times and times[0] <= now - 60:
                times.popleft()
            if len(times) >= self.limit:
                return max(1, ceil(60 - (now - times[0])))
            times.append(now)
            return 0

    def record(self, status: int, latency_ms: float, refused: bool) -> None:
        with self.lock:
            self.requests += 1
            self.errors += int(status >= 400)
            self.refusals += int(refused)
            self.total_latency_ms += latency_ms

    def snapshot(self) -> dict[str, int | float]:
        with self.lock:
            return {
                "requests": self.requests,
                "refusals": self.refusals,
                "avg_latency_ms": round(self.total_latency_ms / self.requests, 2) if self.requests else 0.0,
                "errors": self.errors,
            }
