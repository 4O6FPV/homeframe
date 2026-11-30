"""The last day of what each source said — the debug view's lanes.

One lane per source (a person's watch room, phone room, face, sleep and
presence, the room decided for them; each room's occupancy; the stairs), a
point only when the value changes. In memory and bounded: it explains the
last hours, and a restart losing it loses nothing the decision needs.
"""

from __future__ import annotations

from collections import deque

KEEP_SECONDS = 24 * 3600.0
MAX_POINTS = 5000


class Timeline:
    def __init__(self, keep_seconds: float = KEEP_SECONDS, max_points: int = MAX_POINTS) -> None:
        self._keep = keep_seconds
        self._max = max_points
        self._lanes: dict[str, deque[tuple[float, str | None]]] = {}

    def record(self, lane: str, value: str | None, at: float) -> bool:
        """A lane's value from `at`; False (nothing kept) when it is unchanged."""
        points = self._lanes.get(lane)
        if points is None:
            points = self._lanes[lane] = deque(maxlen=self._max)
        if points and points[-1][1] == value:
            return False
        if points and at < points[-1][0]:
            at = points[-1][0]
        points.append((at, value))
        self._prune(points, at)
        return True

    def current(self, lane: str) -> str | None:
        points = self._lanes.get(lane)
        return points[-1][1] if points else None

    def lane(self, lane: str, since: float) -> list[tuple[float, str | None]]:
        """The lane from `since`: the value in force then (at `since`), and
        every change after."""
        points = self._lanes.get(lane)
        if not points:
            return []
        out: list[tuple[float, str | None]] = []
        before: tuple[float, str | None] | None = None
        for at, value in points:
            if at <= since:
                before = (since, value)
                continue
            out.append((at, value))
        return ([before] if before else []) + out

    def lanes(self) -> list[str]:
        return list(self._lanes)

    def forget(self, prefix: str) -> None:
        for lane in [lane for lane in self._lanes if lane.startswith(prefix)]:
            del self._lanes[lane]

    def _prune(self, points: deque[tuple[float, str | None]], now: float) -> None:
        # Keep one point from before the window: it is the value at its start.
        cutoff = now - self._keep
        while len(points) > 1 and points[1][0] <= cutoff:
            points.popleft()
