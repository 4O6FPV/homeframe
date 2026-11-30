"""Sleep sounds: rain, a fan, the sea, played on a bedside screen through the night.

The server keeps what each screen is playing — which sound, how loud, until when —
and the screen carries it out: the tablet app plays it natively (a page reload must
not cut the rain off at 2 a.m.), told through its agent config (`sleep_sound`, at
once by an `agent_config` push) and every heartbeat reply after.

It stops on its own at its timer's end, and before an alarm on the same screen: it
fades out over the minutes before the ring, so the alarm is not heard over the rain
and nobody wakes to the rain cutting out. Owned by the alarm service (service.py),
which ticks it and keeps it in the same record.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeframe.alarms.model import AlarmError
from homeframe.core.logging import get_logger

log = get_logger(__name__)

MINUTE_MS = 60_000
#: Ahead of an alarm on the same screen: a two-minute fade, silent 15 s before the ring.
BEFORE_ALARM_MS = 2 * MINUTE_MS
QUIET_BEFORE_MS = 15_000
#: How long a stop takes to fade on the tablet, by default.
FADE_SECONDS = 8
MAX_MINUTES = 12 * 60


class SleepSounds:
    def __init__(
        self,
        now_ms: Callable[[], int],
        sound_exists: Callable[[str], bool],
        upcoming: Callable[[], list[dict[str, Any]]],
        changed: Callable[[str], None],
        saved: dict[str, Any] | None = None,
        speaker_for: Callable[[str], str | None] | None = None,
    ) -> None:
        self._now = now_ms
        self._exists = sound_exists
        self._upcoming = upcoming
        self._changed = changed
        self._speaker_for = speaker_for or (lambda _panel: None)
        self._playing: dict[str, dict[str, Any]] = {
            str(k): dict(v) for k, v in (saved or {}).items() if isinstance(v, dict)
        }

    def record(self) -> dict[str, Any]:
        return {k: dict(v) for k, v in self._playing.items()}

    def play(
        self, panel_id: str, sound: str, *, volume: int = 40, minutes: int | None = None
    ) -> dict:
        if not self._exists(sound):
            raise AlarmError(f"No such sound: {sound}")
        if not 1 <= int(volume) <= 100:
            raise AlarmError("volume is 1 to 100")
        if minutes is not None and not 1 <= int(minutes) <= MAX_MINUTES:
            raise AlarmError(f"minutes is 1 to {MAX_MINUTES}, or none for all night")
        now = self._now()
        self._playing[panel_id] = {
            "sound": sound,
            "volume": int(volume),
            "since": now,
            "until": now + int(minutes) * MINUTE_MS if minutes else None,
        }
        log.info("sleep_sound_started", panel=panel_id, sound=sound, minutes=minutes)
        self._changed(panel_id)
        return self.block(panel_id)

    def set_volume(self, panel_id: str, volume: int) -> dict:
        """Louder or quieter, keeping the sound and its timer."""
        playing = self._playing.get(panel_id)
        if playing is None:
            raise AlarmError("Nothing is playing there")
        if not 1 <= int(volume) <= 100:
            raise AlarmError("volume is 1 to 100")
        playing["volume"] = int(volume)
        self._changed(panel_id)
        return self.block(panel_id)

    def stop(self, panel_id: str, *, why: str = "stopped") -> dict:
        if self._playing.pop(panel_id, None) is not None:
            log.info("sleep_sound_stopped", panel=panel_id, why=why)
            self._changed(panel_id)
        return self.block(panel_id)

    def block(self, panel_id: str) -> dict[str, Any]:
        """`sleep_sound` in the tablet's config: what to play, or `playing: false`.

        `until` is when it is silent; the tablet fades it over the `fade_seconds`
        before that. Ahead of an alarm on this screen the fade is long and ends a
        little before the ring.
        """
        playing = self._playing.get(panel_id)
        if playing is None:
            return {"playing": False, "fade_seconds": FADE_SECONDS}
        until, fade = playing.get("until"), FADE_SECONDS
        alarm_at = self._next_alarm(panel_id, self._now())
        if alarm_at is not None and (until is None or alarm_at - QUIET_BEFORE_MS < until):
            until, fade = alarm_at - QUIET_BEFORE_MS, BEFORE_ALARM_MS // 1000
        out = {
            "playing": True,
            "sound": playing["sound"],
            "url": f"/api/alarms/sounds/{playing['sound']}/file",
            "volume": playing["volume"],
            "until": until,
            "fade_seconds": fade,
        }
        speaker = self._speaker_for(panel_id)
        if speaker:
            out["speaker"] = speaker
        return out

    def device_block(self, panel_id: str) -> dict[str, Any]:
        """The block the screen's own app plays from: nothing when a speaker
        plays it instead."""
        block = self.block(panel_id)
        if block.get("speaker"):
            return {"playing": False, "fade_seconds": FADE_SECONDS, "speaker": block["speaker"]}
        return block

    def _next_alarm(self, panel_id: str, now: int) -> int | None:
        times = [
            int(u["at"])
            for u in self._upcoming()
            if panel_id in (u.get("panels") or []) and int(u["at"]) > now
        ]
        return min(times) if times else None

    def tick(self) -> None:
        """Stop what has run out: its timer, or the fade before an alarm is over."""
        now = self._now()
        for panel_id in list(self._playing):
            until = self.block(panel_id).get("until")
            if until is not None and now >= until:
                self.stop(panel_id, why="time")
