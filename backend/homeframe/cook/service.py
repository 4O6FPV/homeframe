"""Cook mode: the steps you have done, per recipe, and the timers a recipe starts.

Both live here rather than on the screen that started them, because a kitchen
has more than one screen and a person moves between them: a step ticked on the
wall is ticked on the tablet propped by the stove, and a pasta timer started on
a phone is counting down on the wall when the phone goes back in a pocket. A
panel reload, or walking away for an hour, loses nothing.

- **Progress** is a set of done step numbers per recipe slug, and when it was
  last touched. Progress untouched for the house's "start fresh after" hours
  (the meal settings' `cook_stale_hours`, 12 by default) reads as none, so the
  next time somebody cooks the same dinner it opens at step 1 without anybody
  having to remember to press Start over.
- **Timers** run on the server's clock. Each knows its recipe and step, several
  run at once, and pause, resume and cancel are the server's to decide so every
  screen shows one answer. A running timer is held as the moment it ends, not a
  number counting down, so a restart in the middle loses no time; one that ran
  out while the server was off goes off as soon as it is back.

When a timer runs out it becomes a house alert (alerts/house.py `raise_alert`):
the same attention card, TV chip and Dismiss every other alert has, rather
than a second way of shouting. Dismissing that alert anywhere takes the
finished timer off every screen. A house that wants it spoken can name a
script for the `cook_timer_done` hook (ha/hooks.py); empty, nothing is called.

Every screen is pushed the whole state (a `cook` directive) on every change.
It is a handful of timers and a few recipes' step numbers: small enough that
sending all of it is simpler, and harder to get wrong, than sending diffs.

Everything runs on the event loop (the API routes are async, the tick is a
task), so there is no lock: nothing here is touched from two threads.
"""

from __future__ import annotations

import asyncio
import re
import secrets
import time
from collections.abc import Callable
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.storage.json_store import JsonCollection, RecordNotFound, StorageError

log = get_logger(__name__)

COLLECTION = "cook"
RECORD_ID = "cook"
SCHEMA_VERSION = 1

#: The default for the meal settings' "start fresh after" (mealie/config.py).
DEFAULT_STALE_HOURS = 12
#: More than this at once is a stuck button, not a kitchen.
MAX_TIMERS = 12
#: The longest timer: a day. "Overnight" is not a timer (pages/cook-time.js).
MAX_SECONDS = 24 * 3600
#: A finished timer nobody dismissed goes on its own after this.
DONE_KEEP_SECONDS = 2 * 3600
#: How often running timers are checked. A second late is not late in a kitchen.
TICK_SECONDS = 1.0
#: Steps beyond this are not a recipe.
MAX_STEPS = 200

SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,159}$")

#: The house alert a finished timer raises: `cook-timer-<id>`.
ALERT_PREFIX = "cook-timer-"
HOOK = "cook_timer_done"


class CookError(ValueError):
    """A request that cannot be done: `status` for the API."""

    def __init__(self, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.status = status


def valid_slug(slug: str) -> str:
    if not isinstance(slug, str) or not SLUG_RE.match(slug):
        raise CookError("Not a recipe")
    return slug


def timer_remaining(timer: dict[str, Any], now: float) -> int:
    """Whole seconds left: counted from the end while running, held while paused."""
    if timer.get("state") == "running":
        return max(0, int(round(float(timer.get("ends_at") or now) - now)))
    if timer.get("state") == "paused":
        return max(0, int(round(float(timer.get("remaining") or 0))))
    return 0


def is_stale(touched: float | None, now: float, stale_hours: float) -> bool:
    return touched is None or now - float(touched) > stale_hours * 3600


def done_message(timer: dict[str, Any]) -> str:
    """One sentence a speaker can say as it is: "The 30 min timer for Chili, step 3, is done"."""
    label = str(timer.get("label") or "").strip()
    what = f"The {label} timer" if label else "The timer"
    recipe = str(timer.get("recipe") or "").strip()
    # A timer with no recipe (the screens' Timers) has no step worth saying.
    step = int(timer.get("step", -1)) if recipe else -1
    where = ", ".join(p for p in (
        f"for {recipe}" if recipe else "", f"step {step + 1}" if step >= 0 else "",
    ) if p)
    return f"{what} {where}, is done" if where else f"{what} is done"


class CookService:
    def __init__(
        self,
        ctx,
        collection: JsonCollection | None = None,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._ctx = ctx
        self._col = collection if collection is not None else ctx.store.collection(
            COLLECTION, current_version=SCHEMA_VERSION
        )
        self._clock = clock
        self._task: asyncio.Task | None = None
        self._hooks: set[asyncio.Task] = set()
        # Finished timers whose alert this process raised. One that is done but
        # not in here (the server restarted) is raised again, so a timer that
        # ran out during a restart is not silently swallowed; one that is in
        # here and whose alert is gone was dismissed on some screen.
        self._raised: set[str] = set()
        record = self._read()
        self._progress: dict[str, dict[str, Any]] = dict(record.get("progress") or {})
        self._timers: list[dict[str, Any]] = [
            t for t in (record.get("timers") or []) if isinstance(t, dict) and t.get("id")
        ]

    # --- storage -----------------------------------------------------------

    def _read(self) -> dict[str, Any]:
        try:
            return self._col.get(RECORD_ID)
        except RecordNotFound:
            return {}
        except StorageError as exc:
            # Damaged: cook from step 1 rather than lose the recipe page.
            log.error("cook_record_unreadable", error=str(exc))
            return {}

    def _save(self) -> None:
        self._col.put(RECORD_ID, {
            "progress": self._progress,
            "timers": self._timers,
            "schema_version": SCHEMA_VERSION,
        })

    def stale_hours(self) -> float:
        config = getattr(self._ctx, "mealie_config", None)
        try:
            hours = float((config.meal_settings() if config else {}).get("cook_stale_hours")
                          or DEFAULT_STALE_HOURS)
        except (TypeError, ValueError):
            hours = DEFAULT_STALE_HOURS
        return hours if hours > 0 else DEFAULT_STALE_HOURS

    # --- what the screens see ------------------------------------------------

    def _prune(self, now: float) -> bool:
        """Forget stale progress and paused timers nobody came back to."""
        hours = self.stale_hours()
        stale = [slug for slug, p in self._progress.items()
                 if is_stale(p.get("touched"), now, hours)]
        for slug in stale:
            del self._progress[slug]
        before = len(self._timers)
        self._timers = [
            t for t in self._timers
            if not (t.get("state") == "paused" and is_stale(t.get("touched"), now, hours))
        ]
        return bool(stale) or len(self._timers) != before

    def state(self) -> dict[str, Any]:
        now = self._clock()
        if self._prune(now):
            self._save()
        return {
            "progress": {
                slug: {"done": sorted(p.get("done") or []), "touched": p.get("touched")}
                for slug, p in self._progress.items()
            },
            "timers": [self._wire(t, now) for t in self._timers],
            "now": now,
            "stale_hours": self.stale_hours(),
        }

    @staticmethod
    def _wire(timer: dict[str, Any], now: float) -> dict[str, Any]:
        keep = ("id", "slug", "recipe", "step", "key", "label", "seconds", "state",
                "ends_at", "ended_at")
        return {**{k: timer.get(k) for k in keep}, "remaining": timer_remaining(timer, now)}

    def _changed(self) -> dict[str, Any]:
        self._save()
        body = self.state()
        directives = getattr(self._ctx, "directives", None)
        if directives is not None:
            directives.send_all({"type": "cook", **body})
        return body

    # --- progress ------------------------------------------------------------

    def set_step(self, slug: str, step: int, done: bool) -> dict[str, Any]:
        valid_slug(slug)
        if not 0 <= step < MAX_STEPS:
            raise CookError("No such step")
        now = self._clock()
        self._prune(now)
        entry = self._progress.setdefault(slug, {"done": [], "touched": now})
        steps = set(entry.get("done") or [])
        if done:
            steps.add(step)
        else:
            steps.discard(step)
        entry["done"] = sorted(steps)
        entry["touched"] = now
        return self._changed()

    def reset(self, slug: str) -> dict[str, Any]:
        """Start over: step 1, on every screen."""
        valid_slug(slug)
        self._progress.pop(slug, None)
        return self._changed()

    # --- timers --------------------------------------------------------------

    def _timer(self, timer_id: str) -> dict[str, Any]:
        for timer in self._timers:
            if timer["id"] == timer_id:
                return timer
        raise CookError("No such timer", status=404)

    def start(
        self, *, slug: str, recipe: str, step: int, key: str, label: str, seconds: int
    ) -> dict[str, Any]:
        valid_slug(slug)
        if not 1 <= seconds <= MAX_SECONDS:
            raise CookError("A timer is a second to a day")
        if not 0 <= step < MAX_STEPS:
            raise CookError("No such step")
        live = [t for t in self._timers if t.get("state") != "done"]
        if len(live) >= MAX_TIMERS:
            raise CookError(f"{MAX_TIMERS} timers are already running", status=409)
        now = self._clock()
        timer = {
            "id": secrets.token_hex(4),
            "slug": slug,
            "recipe": recipe.strip()[:120],
            "step": step,
            "key": key.strip()[:32],
            "label": label.strip()[:80],
            "seconds": int(seconds),
            "state": "running",
            "ends_at": now + seconds,
            "remaining": None,
            "ended_at": None,
            "touched": now,
        }
        self._timers.append(timer)
        log.info("cook_timer_started", id=timer["id"], slug=slug, step=step, seconds=seconds)
        return self._changed()

    def pause(self, timer_id: str) -> dict[str, Any]:
        timer = self._timer(timer_id)
        if timer["state"] == "running":
            now = self._clock()
            timer.update(state="paused", remaining=max(0.0, timer["ends_at"] - now),
                         ends_at=None, touched=now)
        return self._changed()

    def resume(self, timer_id: str) -> dict[str, Any]:
        timer = self._timer(timer_id)
        if timer["state"] == "paused":
            now = self._clock()
            timer.update(state="running", ends_at=now + float(timer.get("remaining") or 0),
                         remaining=None, touched=now)
        return self._changed()

    async def cancel(self, timer_id: str, *, caller: str = "cook") -> dict[str, Any]:
        """Stop a timer — or, once it has gone off, dismiss it, everywhere."""
        timer = self._timer(timer_id)
        self._timers.remove(timer)
        self._raised.discard(timer_id)
        log.info("cook_timer_cancelled", id=timer_id, state=timer["state"])
        house = getattr(self._ctx, "house", None)
        if timer["state"] == "done" and house is not None:
            await house.dismiss(ALERT_PREFIX + timer_id, caller=caller)
        return self._changed()

    # --- the clock -----------------------------------------------------------

    def tick(self) -> bool:
        """Set off what has run out; forget what was dismissed. Whether anything moved."""
        now = self._clock()
        house = getattr(self._ctx, "house", None)
        changed = False
        for timer in list(self._timers):
            if timer["state"] == "running" and timer["ends_at"] <= now:
                timer.update(state="done", ended_at=timer["ends_at"], ends_at=None, touched=now)
                log.info("cook_timer_done", id=timer["id"], slug=timer["slug"])
                self._call_hook(timer)
                changed = True
            if timer["state"] != "done":
                continue
            key = ALERT_PREFIX + timer["id"]
            if now - float(timer.get("ended_at") or now) > DONE_KEEP_SECONDS:
                self._timers.remove(timer)
                self._raised.discard(timer["id"])
                changed = True
            elif timer["id"] not in self._raised:
                self._raised.add(timer["id"])
                if house is not None:
                    recipe = timer.get("recipe") or ""
                    label = timer.get("label") or "Timer"
                    house.raise_alert(
                        key=key,
                        # A timer with no recipe (the screens' Timers) says only itself.
                        title=(
                            f"{recipe}: step {timer['step'] + 1} timer done"
                            if recipe
                            else f"{label} timer done"
                        ),
                        message=f"{label} is up",
                        kind="timer",
                        severity="warn",
                        seconds=DONE_KEEP_SECONDS,
                    )
            elif house is not None and key not in house.alerts:
                # Dismissed on some screen: off every cook view too.
                self._timers.remove(timer)
                self._raised.discard(timer["id"])
                changed = True
        if changed:
            self._changed()
        return changed

    def _call_hook(self, timer: dict[str, Any]) -> None:
        hooks = getattr(self._ctx, "ha_hooks", None)
        services = getattr(self._ctx, "services", None)
        script = hooks.script(HOOK) if hooks is not None else ""
        if not script or services is None:
            return
        data = {
            "recipe": timer.get("recipe") or "",
            # 0 for a timer with no recipe (the screens' Timers): no step to say.
            "step": int(timer.get("step", 0)) + 1 if timer.get("recipe") else 0,
            "label": timer.get("label") or "",
            "timer_id": timer["id"],
            "message": done_message(timer),
        }

        async def call() -> None:
            try:
                result = await services.call(
                    "script", script.removeprefix("script."), service_data=data, caller="cook",
                )
                if not result.ok:
                    log.warning("cook_timer_hook_failed", error=result.error)
            except Exception:  # noqa: BLE001 - the screens have it either way
                log.exception("cook_timer_hook_failed")

        try:
            task = asyncio.get_running_loop().create_task(call())
        except RuntimeError:
            return  # no loop (a synchronous test): nothing could be called anyway
        self._hooks.add(task)
        task.add_done_callback(self._hooks.discard)

    async def start_ticking(self) -> None:
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._run())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _run(self) -> None:
        while True:
            try:
                self.tick()
            except Exception:  # noqa: BLE001 - a tick must not die
                log.exception("cook_tick_failed")
            await asyncio.sleep(TICK_SECONDS)


def cook_of(ctx) -> CookService:
    """The one service per context, made on first use (as chores/service.py)."""
    service = getattr(ctx, "_cook", None)
    if service is None:
        service = CookService(ctx)
        ctx._cook = service  # noqa: SLF001
    return service
