"""Watch-on-TV orchestration — the #111 follow-on.

On a tablet you press "Watch on TV" and the *television* comes on, switches to
Plex, and plays the title. Nothing plays on the tablet. The chain lives here,
server-side, as an honest state machine:

    check → (power → app → wait) → play

- **check**: if the target's Plex media_player is already reachable, the power
  and app steps are skipped entirely — the TV is on and Plex is up.
- **power**: HOUSE RULE (hard): TV power ALWAYS goes through the Harmony
  activity (`remote.turn_on` with an `activity`), never `media_player.turn_on`
  on a TV — the physical remote must stay in sync with the room. This module
  structurally cannot break the rule: the only services it knows are
  `remote.turn_on` and `media_player.play_media`.
- **app**: the Android TV's ADB remote entity launches Plex by package name
  (`remote.turn_on` with `{"activity": "com.plexapp.android"}`) — the office
  TV precedent, because a TV that is off hides its source list.
- **wait**: HA's Plex client entity reads `unavailable` until the app is
  foregrounded on the device, so we poll the state store (bounded: every ~2s
  up to `wait_seconds`) for it to appear. The state store only carries
  entities somebody is interested in, so interest is acquired for the chain
  and released after — no permanent subscription, no panel involvement.
- **play**: `media_player.play_media` with HA's Plex title-search payload.

Every step is reported back as `{step, ok, detail}` so the widget can say
*where* it failed: "TV woke but Plex never appeared" is actionable, "error"
is not.

Idempotent: an in-flight guard per target refuses a second press while a
chain runs. This is not politeness — a repeated Harmony activity press can
toggle the activity OFF, so double-firing the power step could turn the TV
back off under the first chain.

Content types (verified against the HA Plex integration docs, 2026-07): the
integration's title search takes lowercase `movie` for films and lowercase
`episode` for television. For v1, a movie plays directly by title/year; a
show is sent as `episode` with only `show_name`, which resolves the show and
lets Plex build its play queue (in practice: the show's on-deck/next-up
episode, else the first). Season/episode picking is deliberately out of
scope for a wall tablet's one button.

The targets themselves are admin-authored config in the JSON store, beside
the Overseerr connection — no secrets live here, so there is no secret-store
half.
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, replace
from typing import Any, Protocol

from homeframe.core.logging import get_logger
from homeframe.ha.service import ServiceCaller, ServiceCallError
from homeframe.ha.states import StateStore
from homeframe.storage.json_store import JsonCollection, RecordNotFound

log = get_logger(__name__)

WATCH_TARGETS_RECORD_ID = "watch_targets"
WATCH_TARGETS_SCHEMA_VERSION = 1

DEFAULT_WAIT_SECONDS = 25
# Plex's own names for a new server's libraries, when a room names none and Plex
# cannot be asked which it has.
FALLBACK_MOVIES = "Movies"
FALLBACK_SHOWS = "TV Shows"

# The HOUSE RULE, as structure: these are the only services this module can
# name. There is no code path to `media_player.turn_on`.
_POWER_SERVICE = ("remote", "turn_on")
_PLAY_SERVICE = ("media_player", "play_media")

# HA Plex integration content types for title search (docs-verified, both
# lowercase). "tv" maps to "episode" — see the module docstring.
PLEX_CONTENT_TYPES = {"movie": "movie", "tv": "episode"}

# What the Plex client entity reads while the app is not reachable. `None`
# covers "HA has never seen this entity at all".
_NOT_THERE = {None, "unavailable", "unknown"}


class WatchConfigError(ValueError):
    """A watch target that must not be stored (wrong domain, duplicate name)."""


class WatchInProgress(Exception):
    """A chain is already running for this target; refuse, don't double-fire."""

    def __init__(self, name: str) -> None:
        super().__init__(f"Already starting something on {name}")
        self.name = name


@dataclass(frozen=True)
class WatchTarget:
    """One orchestrated room. All plain entity ids and names — no secrets."""

    name: str
    power_remote: str = ""     # Harmony hub remote entity
    power_activity: str = ""   # e.g. "Watch NVIDIA SHIELD"
    app_remote: str = ""       # ADB remote entity on the Android TV
    app_activity: str = ""     # android package, e.g. "com.plexapp.android"
    plex_entity: str = ""      # HA Plex client media_player on the device
    wait_seconds: int = DEFAULT_WAIT_SECONDS
    # Library names for HA's Plex title search, which requires one. Empty: read
    # from Plex when a title is played (its first movie and show library), since
    # not every house calls its sections "Movies" / "TV Shows" (`libraries_for`).
    movie_library: str = ""
    show_library: str = ""
    # A Homeframe TV (tv/): the chain plays through its own app (`play_plex`),
    # and no Home Assistant Plex entity is needed. Most TVs have none — HA
    # makes one only for a client it has seen playing from its own server.
    tv_id: str = ""
    # Made from the TV list rather than written by the admin (`with_tvs`).
    auto: bool = False

    def to_record(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "tv_id": self.tv_id,
            "power_remote": self.power_remote,
            "power_activity": self.power_activity,
            "app_remote": self.app_remote,
            "app_activity": self.app_activity,
            "plex_entity": self.plex_entity,
            "wait_seconds": self.wait_seconds,
            "movie_library": self.movie_library,
            "show_library": self.show_library,
        }

    # The full shape is public: entity ids and activity names are exactly what
    # panels already see everywhere else, and the widget needs the names.
    def to_public(self) -> dict[str, Any]:
        return {**self.to_record(), "auto": self.auto}


def _validated(raw: dict[str, Any]) -> WatchTarget:
    target = WatchTarget(
        name=str(raw.get("name") or "").strip(),
        power_remote=str(raw.get("power_remote") or "").strip(),
        power_activity=str(raw.get("power_activity") or "").strip(),
        app_remote=str(raw.get("app_remote") or "").strip(),
        app_activity=str(raw.get("app_activity") or "").strip(),
        plex_entity=str(raw.get("plex_entity") or "").strip(),
        wait_seconds=int(raw.get("wait_seconds") or DEFAULT_WAIT_SECONDS),
        movie_library=str(raw.get("movie_library") or "").strip(),
        show_library=str(raw.get("show_library") or "").strip(),
        tv_id=str(raw.get("tv_id") or "").strip(),
    )
    if not target.name:
        raise WatchConfigError("A watch target needs a name")
    # The rule again, enforced at authoring time: a media_player here would
    # mean powering the TV behind the Harmony's back.
    for field_name in ("power_remote", "app_remote"):
        value = getattr(target, field_name)
        if value and not value.startswith("remote."):
            raise WatchConfigError(
                f"{field_name} must be a remote.* entity, got {value!r}"
            )
    if bool(target.power_remote) != bool(target.power_activity):
        raise WatchConfigError("power_remote and power_activity go together")
    if target.tv_id:
        # Through the TV's own app: power is optional (a TV whose screen
        # follows its box over HDMI needs none), the rest is not used.
        if target.plex_entity and not target.plex_entity.startswith("media_player."):
            raise WatchConfigError(
                f"plex_entity must be a media_player.* entity, got {target.plex_entity!r}"
            )
    else:
        if not target.power_remote or not target.app_remote:
            raise WatchConfigError("power_remote and app_remote are required without a TV")
        if not target.plex_entity.startswith("media_player."):
            raise WatchConfigError(
                f"plex_entity must be a media_player.* entity, got {target.plex_entity!r}"
            )
        if not target.app_activity:
            raise WatchConfigError("power_activity and app_activity are required")
    if not 1 <= target.wait_seconds <= 120:
        raise WatchConfigError("wait_seconds must be between 1 and 120")
    return target


class WatchTargetStore:
    """The `watch_targets` config block, beside the Overseerr connection.

    Seeded empty on purpose: targets are authored in the admin against the
    real house (entity ids, activity names), never guessed by code.
    """

    def __init__(self, collection: JsonCollection) -> None:
        self._col = collection

    def list(self) -> list[WatchTarget]:
        try:
            record = self._col.get(WATCH_TARGETS_RECORD_ID)
        except RecordNotFound:
            return []
        targets = []
        for raw in record.get("targets") or []:
            try:
                targets.append(_validated(raw))
            except (WatchConfigError, TypeError):
                # A record hand-edited into invalidity loses that entry, not
                # the endpoint.
                log.warning("watch_target_record_invalid", raw_name=raw.get("name"))
        return targets

    def get(self, name: str) -> WatchTarget | None:
        for target in self.list():
            if target.name == name:
                return target
        return None

    def save(self, raw_targets: list[dict[str, Any]]) -> list[WatchTarget]:
        targets = [_validated(raw) for raw in raw_targets]
        names = [t.name for t in targets]
        if len(set(names)) != len(names):
            raise WatchConfigError("Watch target names must be unique")
        self._col.put(
            WATCH_TARGETS_RECORD_ID,
            {
                "id": WATCH_TARGETS_RECORD_ID,
                "targets": [t.to_record() for t in targets],
                "schema_version": WATCH_TARGETS_SCHEMA_VERSION,
            },
        )
        return targets


class TvLink(Protocol):
    """The Homeframe TVs, as the chain needs them (tv/watch_link.py)."""

    def known(self) -> list[dict[str, Any]]: ...  # [{id, name, room}] that ever connected
    def online(self, tv_id: str) -> bool: ...
    async def wake(self, tv_id: str) -> str | None: ...  # None, or what went wrong
    async def play(self, tv_id: str, data: dict[str, Any]) -> bool: ...
    # Optional: "playing", "not_playing", or None when the TV can't be asked.
    async def playback(self, tv_id: str) -> str | None: ...


#: How long a TV has to start playing after play_plex before the chain says not.
PLAY_CONFIRM_SECONDS = 20.0


class PlexFinder(Protocol):
    """The Plex server (seasons/plex.py PlexLibrary)."""

    async def machine_id(self) -> str: ...
    async def find_playable(
        self, media_type: str, title: str, year: int | None = None
    ) -> dict[str, Any] | None: ...


def _key(text: str) -> str:
    return " ".join(str(text or "").replace("_", " ").casefold().split())


def with_tvs(stored: list[WatchTarget], tvs: list[dict[str, Any]]) -> list[WatchTarget]:
    """The rooms a title can be watched in: the admin's targets, then every
    Homeframe TV that has none, named by the TV.

    An admin target named like a TV ("Living Room") learns that TV, so it can
    play through the TV's own app; the admin's power and Plex entity stay as
    they were for when the app is not there.
    """
    out: list[WatchTarget] = []
    claimed: set[str] = set()
    by_name = {}
    for tv in tvs:
        for word in (tv.get("name"), tv.get("room"), tv.get("id")):
            if word:
                by_name.setdefault(_key(word), tv)
    for target in stored:
        tv = None
        if target.tv_id:
            tv = next((t for t in tvs if t.get("id") == target.tv_id), None)
        else:
            tv = by_name.get(_key(target.name))
            if tv is not None:
                target = replace(target, tv_id=str(tv["id"]))
        if tv is not None:
            claimed.add(str(tv["id"]))
        out.append(target)
    names = {_key(t.name) for t in out}
    for tv in tvs:
        tv_id = str(tv.get("id") or "")
        name = str(tv.get("name") or tv_id).strip()
        if not tv_id or tv_id in claimed or _key(name) in names:
            continue
        out.append(WatchTarget(name=name, tv_id=tv_id, auto=True))
        names.add(_key(name))
    return out


def room_first(
    targets: list[WatchTarget], tvs: list[dict[str, Any]], room: str | None
) -> list[WatchTarget]:
    """This screen's own room first: "Watch on Bedroom" leads on the bedroom's panel."""
    if not room:
        return targets
    here = _key(room)
    rooms = {str(tv.get("id")): _key(tv.get("room") or "") for tv in tvs}

    def mine(target: WatchTarget) -> bool:
        return rooms.get(target.tv_id) == here or _key(target.name) == here

    return sorted(targets, key=lambda target: not mine(target))


@dataclass(frozen=True)
class WatchStep:
    step: str
    ok: bool
    detail: str

    def to_public(self) -> dict[str, Any]:
        return {"step": self.step, "ok": self.ok, "detail": self.detail}


class WatchOrchestrator:
    """Runs the check → power → app → wait → play chain for one target."""

    def __init__(
        self,
        states: StateStore,
        services: ServiceCaller,
        *,
        tvs: TvLink | None = None,
        plex: PlexFinder | None = None,
    ) -> None:
        self._states = states
        self._services = services
        self._tvs = tvs
        self._plex = plex
        # In-flight guard, per target name. A set rather than a lock because
        # the answer to a second press is "refuse", not "queue": queued, the
        # second chain's Harmony press could toggle the activity OFF.
        self._inflight: set[str] = set()
        # Live per-target progress, so the widget can render the chain as it
        # runs instead of a spinner (§02: "each step reports honestly"). The
        # steps list here is the SAME list `_run` appends to — every appended
        # step is visible to a concurrent `progress()` poll immediately. The
        # record outlives the chain (overwritten by the next run) so a final
        # poll racing the POST response still sees the finished ladder.
        self._progress: dict[str, dict[str, Any]] = {}

    async def watch(
        self,
        target: WatchTarget,
        *,
        media_type: str,
        title: str,
        year: int | None,
        caller: str,
    ) -> tuple[bool, list[WatchStep]]:
        if target.name in self._inflight:
            raise WatchInProgress(target.name)
        self._inflight.add(target.name)
        steps: list[WatchStep] = []
        self._progress[target.name] = {"running": True, "ok": None, "steps": steps}
        try:
            run = self._run_tv if self._through_tv(target) else self._run
            ok, steps = await run(
                target, steps,
                media_type=media_type, title=title, year=year, caller=caller,
            )
            self._progress[target.name].update({"ok": ok})
            return ok, steps
        finally:
            self._progress[target.name]["running"] = False
            self._inflight.discard(target.name)

    def tv_list(self) -> list[dict[str, Any]]:
        """The Homeframe TVs the chain can play through; none without the TV side."""
        if self._tvs is None:
            return []
        try:
            return list(self._tvs.known())
        except Exception:  # noqa: BLE001 - no TV list is no auto targets, not an error
            log.exception("watch_tv_list_failed")
            return []

    def _through_tv(self, target: WatchTarget) -> bool:
        """The TV's own app when the target has one: always without a Plex entity,
        and in preference to it while the app is connected."""
        if not target.tv_id or self._tvs is None:
            return False
        return not target.plex_entity or self._tvs.online(target.tv_id)

    async def _run_tv(
        self,
        target: WatchTarget,
        steps: list[WatchStep],
        *,
        media_type: str,
        title: str,
        year: int | None,
        caller: str,
    ) -> tuple[bool, list[WatchStep]]:
        """check → find → (power) → wake → wait → play, through the TV's app.

        The title is found before anything is switched on: a title the library
        does not have should not light a dark room to say so.
        """
        assert self._tvs is not None
        tvs = self._tvs
        connected = tvs.online(target.tv_id)
        steps.append(WatchStep(
            "check", True,
            f"{target.name}'s TV app is connected" if connected
            else f"{target.name}'s TV app is not connected yet — waking it",
        ))

        if self._plex is None:
            steps.append(WatchStep("find", False, "Plex is not set up on this server"))
            return False, steps
        try:
            item = await self._plex.find_playable(media_type, title, year)
            machine = await self._plex.machine_id() if item else ""
        except Exception as exc:  # noqa: BLE001 - PlexError and transport alike are a result
            steps.append(WatchStep("find", False, str(exc) or "Plex did not answer"))
            return False, steps
        if not item:
            steps.append(WatchStep("find", False, f"“{title}” isn't in the Plex library"))
            return False, steps
        found = item.get("title") or title
        steps.append(WatchStep(
            "find", True,
            f"Found “{title}”"
            + (f" — next up: “{found}”" if media_type == "tv" and found != title else ""),
        ))

        if target.power_remote and not await self._fire(
            steps, "power",
            *_POWER_SERVICE,
            entity_id=target.power_remote,
            data={"activity": target.power_activity},
            detail=f"Harmony activity “{target.power_activity}”",
            caller=caller,
        ):
            return False, steps

        problem = await tvs.wake(target.tv_id)
        # A box that would not wake over ADB may still be awake, or come up on
        # its own with the power above: said, and the chain goes on.
        steps.append(WatchStep("wake", problem is None, problem or "Woke the TV"))

        if not tvs.online(target.tv_id):
            interval = min(2.0, max(0.05, target.wait_seconds / 10))
            deadline = time.monotonic() + target.wait_seconds
            started = time.monotonic()
            while not tvs.online(target.tv_id):
                if time.monotonic() >= deadline:
                    steps.append(WatchStep(
                        "wait", False,
                        f"The TV app never connected (after {target.wait_seconds}s)",
                    ))
                    return False, steps
                await asyncio.sleep(interval)
            steps.append(WatchStep(
                "wait", True, f"The TV app connected after {time.monotonic() - started:.0f}s",
            ))

        sent = await tvs.play(target.tv_id, {
            "rating_key": str(item["rating_key"]),
            "machine_id": machine,
            "title": str(found),
        })
        if not sent:
            steps.append(WatchStep("play", False, "The TV did not take it"))
            return False, steps
        steps.append(WatchStep("play", True, f"Asked {target.name} to play “{found}”"))
        return await self._confirm_playing(tvs, target, steps)

    async def _confirm_playing(
        self, tvs: Any, target: WatchTarget, steps: list[WatchStep]
    ) -> tuple[bool, list[WatchStep]]:
        """Plex playing, as the TV itself says. "Asked … to play" alone read as
        success while Plex sat on its "Who's watching?" PIN screen (the bedroom,
        2026-11-03). A TV that can't be asked keeps the old, unconfirmed answer."""
        ask = getattr(tvs, "playback", None)
        if ask is None:
            return True, steps
        deadline = time.monotonic() + PLAY_CONFIRM_SECONDS
        state = None
        while True:
            state = await ask(target.tv_id)
            if state in ("playing", None) or time.monotonic() >= deadline:
                break
            await asyncio.sleep(2.0)
        if state == "playing":
            steps.append(WatchStep("started", True, f"Playing on {target.name}"))
            return True, steps
        if state is None:
            return True, steps
        steps.append(WatchStep(
            "started", False,
            f"Plex on {target.name} didn't start: it may be asking who's watching, "
            "or for a PIN, on the TV",
        ))
        return False, steps

    def progress(self, name: str) -> dict[str, Any] | None:
        """The chain's live (or last) state for one target, public-shaped.

        `None` means this process has never run a chain for that name — the
        endpoint turns that into an empty idle answer rather than a 404,
        because "nothing has happened yet" is a normal state, not an error.
        """
        record = self._progress.get(name)
        if record is None:
            return None
        return {
            "running": record["running"],
            "ok": record["ok"],
            "steps": [step.to_public() for step in record["steps"]],
        }

    async def _run(
        self,
        target: WatchTarget,
        steps: list[WatchStep],
        *,
        media_type: str,
        title: str,
        year: int | None,
        caller: str,
    ) -> tuple[bool, list[WatchStep]]:
        # Interest in the Plex entity for the duration of the chain only. The
        # state store is scoped to what panels display (FR-HA-6), and no panel
        # needs this entity — so the chain borrows a subscription and gives it
        # back, whether it succeeds or fails.
        await self._states.acquire([target.plex_entity])
        try:
            plex_state = self._plex_state(target)
            already_there = plex_state not in _NOT_THERE

            steps.append(
                WatchStep(
                    "check",
                    True,
                    f"Plex on {target.name} is {plex_state or 'unavailable'}"
                    + (" — skipping power and app" if already_there else ""),
                )
            )

            if not already_there:
                if not await self._fire(
                    steps, "power",
                    *_POWER_SERVICE,
                    entity_id=target.power_remote,
                    data={"activity": target.power_activity},
                    detail=f"Harmony activity “{target.power_activity}”",
                    caller=caller,
                ):
                    return False, steps

                if not await self._fire(
                    steps, "app",
                    *_POWER_SERVICE,  # remote.turn_on again — the ADB deep-link
                    entity_id=target.app_remote,
                    data={"activity": target.app_activity},
                    detail=f"Launched {target.app_activity}",
                    caller=caller,
                ):
                    return False, steps

                if not await self._wait_for_plex(steps, target):
                    return False, steps

            if not await self._fire(
                steps, "play",
                *_PLAY_SERVICE,
                entity_id=target.plex_entity,
                data=self._play_payload(
                    await self.libraries_for(target), media_type, title, year),
                detail=f"Asked Plex to play “{title}”",
                caller=caller,
            ):
                return False, steps

            return True, steps
        finally:
            await self._states.release([target.plex_entity])

    # --- steps --------------------------------------------------------------

    def _plex_state(self, target: WatchTarget) -> str | None:
        state = self._states.get(target.plex_entity)
        return state.get("state") if state else None

    async def _fire(
        self,
        steps: list[WatchStep],
        step: str,
        domain: str,
        service: str,
        *,
        entity_id: str,
        data: dict[str, Any],
        detail: str,
        caller: str,
    ) -> bool:
        try:
            result = await self._services.call(
                domain,
                service,
                service_data=data,
                target={"entity_id": entity_id},
                caller=caller,
            )
        except ServiceCallError as exc:
            steps.append(WatchStep(step, False, exc.message))
            return False
        if not result.ok:
            steps.append(WatchStep(step, False, result.error or "Home Assistant refused"))
            return False
        steps.append(WatchStep(step, True, detail))
        return True

    async def _wait_for_plex(self, steps: list[WatchStep], target: WatchTarget) -> bool:
        """Poll the state store until the Plex client leaves `unavailable`.

        Bounded on both axes: every ~2s (faster for short waits, so tests and
        impatient configs stay honest) up to `wait_seconds` total.
        """
        interval = min(2.0, max(0.05, target.wait_seconds / 10))
        deadline = time.monotonic() + target.wait_seconds
        started = time.monotonic()
        while True:
            plex_state = self._plex_state(target)
            if plex_state not in _NOT_THERE:
                elapsed = time.monotonic() - started
                steps.append(
                    WatchStep(
                        "wait", True,
                        f"Plex appeared ({plex_state}) after {elapsed:.0f}s",
                    )
                )
                return True
            if time.monotonic() >= deadline:
                steps.append(
                    WatchStep(
                        "wait", False,
                        "TV woke but Plex never appeared "
                        f"(still unavailable after {target.wait_seconds}s)",
                    )
                )
                return False
            await asyncio.sleep(interval)

    async def libraries_for(self, target: WatchTarget) -> WatchTarget:
        """`target` with both library names: its own, else Plex's first movie and show
        library, else Plex's usual "Movies" and "TV Shows"."""
        if target.movie_library and target.show_library:
            return target
        found: dict[str, str] = {}
        if self._plex is not None:
            try:
                found = await self._plex.library_titles()
            except Exception as exc:  # noqa: BLE001 - the usual names still often work
                log.info("watch_plex_libraries_unread", error=str(exc))
        return replace(
            target,
            movie_library=target.movie_library or found.get("movie") or FALLBACK_MOVIES,
            show_library=target.show_library or found.get("show") or FALLBACK_SHOWS,
        )

    def _play_payload(
        self, target: WatchTarget, media_type: str, title: str, year: int | None
    ) -> dict[str, Any]:
        content_type = PLEX_CONTENT_TYPES[media_type]
        if media_type == "movie":
            content: dict[str, Any] = {
                "library_name": target.movie_library,
                "title": title,
            }
            if year:
                content["year"] = year
        else:
            # A show, not a specific episode: HA resolves the show and Plex
            # builds the play queue (next-up in practice). Year is omitted —
            # the episode search does not take one.
            content = {"library_name": target.show_library, "show_name": title}
        return {
            "media_content_type": content_type,
            "media_content_id": json.dumps(content),
        }
