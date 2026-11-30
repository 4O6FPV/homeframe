"""In-memory rate limiting — FR-SEC-7 (resource exhaustion).

FR-SEC-7 is a P1 scheduled for M6, but the login endpoint gets it now: an
unthrottled password form on a LAN appliance is the cheapest possible attack,
and M0's adversarial pass is explicitly "auth bypass".

Sliding-window counters in process memory. Single-process deployment (one
uvicorn container) makes that correct; if we ever run multiple
workers this needs to move to shared state, and the limiter is isolated here so
that swap is one file.

The bucket map is capped so that a spray across forged keys evicts old entries
instead of growing until the process dies — the limiter must not itself be the
exhaustion vector.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict, deque

MAX_TRACKED_KEYS = 4096


class RateLimiter:
    def __init__(self, max_events: int, window_seconds: float) -> None:
        self._max_events = max_events
        self._window = window_seconds
        self._buckets: OrderedDict[str, deque[float]] = OrderedDict()
        self._lock = threading.Lock()

    def check(self, key: str, *, now: float | None = None) -> bool:
        """Record an attempt. Returns True if allowed, False if over the limit.

        A rejected attempt is still recorded, so hammering the endpoint keeps
        the window rolling rather than letting an attacker slip a request
        through the moment the oldest one ages out.
        """
        now = time.monotonic() if now is None else now
        cutoff = now - self._window
        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = deque()
                self._buckets[key] = bucket
                if len(self._buckets) > MAX_TRACKED_KEYS:
                    self._buckets.popitem(last=False)  # evict least-recently-created
            self._buckets.move_to_end(key)

            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            bucket.append(now)
            return len(bucket) <= self._max_events

    def allows(self, key: str, *, now: float | None = None) -> bool:
        """Whether one more attempt would be allowed, without recording one.

        For a limit on *failures*: asked before the attempt, and `check` is
        called only when the attempt failed (panels/pairing.py).
        """
        now = time.monotonic() if now is None else now
        cutoff = now - self._window
        with self._lock:
            bucket = self._buckets.get(key)
            if not bucket:
                return True
            return sum(1 for at in bucket if at > cutoff) < self._max_events

    def reset(self, key: str) -> None:
        """Clear a key — called on successful login so a legitimate user who
        fat-fingered their password a few times isn't left throttled."""
        with self._lock:
            self._buckets.pop(key, None)

    def retry_after(self, key: str, *, now: float | None = None) -> int:
        """Seconds until the oldest event in the window ages out."""
        now = time.monotonic() if now is None else now
        with self._lock:
            bucket = self._buckets.get(key)
            if not bucket:
                return 0
            return max(1, int(bucket[0] + self._window - now) + 1)
