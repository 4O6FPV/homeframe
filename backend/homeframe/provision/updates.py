"""Raspberry Pi screens: what they run and how they update from the admin
(ADMIN-UX-PLAN §16.3).

One record per Pi screen in its own collection (`screen_software`), written from
the agent's report and from the admin's "Update" buttons:

- what the Pi is (model, memory, OS release, 32 or 64 bit) and the plain
  sentence the support table says about it;
- the agent version it runs, and the one the server ships;
- an update's state: `queued` (waits for the first screen of a staged
  "Update all screens"), `updating` (told, not yet back), `done`, `failed`
  (the Pi kept its version: the new one did not start);
- how many OS packages are waiting, and when they are installed.

The Pi does the work (agent/systemd/hadash-helper, as root: a signed bundle,
A/B with a health check and rollback); the server only says which version it
wants and a request id, on the authenticated report reply.
"""

from __future__ import annotations

import re
import threading
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from pydantic import BaseModel, Field

from homeframe.core.logging import get_logger
from homeframe.provision.hardware import is_pc, no_graphics_driver, short_model, tier_for
from homeframe.system import household_report

log = get_logger(__name__)

COLLECTION = "screen_software"
OS_POLICY_COLLECTION = "screen_os_policy"
OS_POLICY_ID = "house"
#: The admin's "Allow test builds", one record: until when (ISO, UTC).
#: Whether adopted screens announce the server on their own networks.
RELAY_COLLECTION = "screen_discovery"
RELAY_ID = "house"
TEST_BUILDS_COLLECTION = "screen_test_builds"
TEST_BUILDS_ID = "house"
#: How long "Allow test builds" stays on once switched on.
TEST_BUILDS_FOR_S = 3600
#: An update that has not come back in this long is reported as failed: the Pi
#: rolls itself back after 3 minutes, so 15 covers a slow download and a reboot.
UPDATE_TIMEOUT_S = 15 * 60

#: Raspberry Pi OS releases, oldest first. Bookworm is the oldest supported.
_RELEASES = ("buster", "bullseye", "bookworm", "trixie")
_OLDEST = "bookworm"


class Hardware(BaseModel):
    """What the agent says it runs on (all optional: an older agent says nothing)."""

    model: str | None = Field(default=None, max_length=96)
    memory_mb: int | None = Field(default=None, ge=0, le=1_048_576)
    os_codename: str | None = Field(default=None, max_length=32)
    os_name: str | None = Field(default=None, max_length=96)
    arch: str | None = Field(default=None, max_length=32)
    # A mini PC's tier comes from these (provision/hardware.py).
    cpu: str | None = Field(default=None, max_length=96)
    gpu: str | None = Field(default=None, max_length=64)
    # The top tier's measured facts (agent gpuaccel.py, 0.7.4): logical
    # processors, and what the kiosk's browser says it accelerates
    # (chrome://gpu's feature status; the codecs its hardware decoder offers).
    cpu_cores: int | None = Field(default=None, ge=1, le=4096)
    gpu_compositing: str | None = Field(default=None, max_length=48)
    video_decode: str | None = Field(default=None, max_length=48)
    video_decode_profiles: list[Annotated[str, Field(max_length=16)]] | None = Field(
        default=None, max_length=8
    )


class UpdateResult(BaseModel):
    """The Pi's own account of its last update (written by hadash-helper)."""

    request: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    version: str | None = Field(default=None, max_length=32)
    ok: bool
    kept: str | None = Field(default=None, max_length=32)
    reason: str | None = Field(default=None, max_length=200)
    at: str | None = Field(default=None, max_length=40)


class OsPolicy(BaseModel):
    """OS updates for every Pi: on a schedule, restarting only when safe."""

    enabled: bool = False
    at: str = Field(default="03:30", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


class RelayPolicy(BaseModel):
    """Adopted Pi and mini PC screens announce this server on their own
    network (agent relay.py), so a new screen on a network the server's own
    announcement does not reach still finds it. On unless the admin turned
    it off: an announcement is only where to ask, never trust (the setup key
    decides, panels/setupkey.py)."""

    enabled: bool = True


def tier_of(model: str | None) -> str | None:
    """A Raspberry Pi's tier from its model alone (older callers)."""
    return tier_for(model)


def hardware_tier(hardware: Hardware | dict | None) -> str | None:
    """The tier for what an agent said it runs on: a Pi by model, a PC by GPU."""
    if hardware is None:
        return None
    if isinstance(hardware, dict):
        try:
            hardware = Hardware.model_validate(
                {k: v for k, v in hardware.items() if k in Hardware.model_fields}
            )
        except ValueError:
            return None
    return tier_for(
        hardware.model,
        arch=hardware.arch,
        gpu=hardware.gpu,
        cpu=hardware.cpu,
        memory_mb=hardware.memory_mb,
        cpu_cores=hardware.cpu_cores,
        gpu_compositing=hardware.gpu_compositing,
        video_decode=hardware.video_decode,
        video_decode_profiles=hardware.video_decode_profiles,
    )


def support(hardware: Hardware) -> dict[str, Any]:
    """The support table's plain answer for this screen, never a failure.

    `supported` is False only for what will not work (32-bit, an old release);
    the light tier is supported and says what it gives up.
    """
    model = short_model(hardware.model)
    tier = hardware_tier(hardware)
    arch = (hardware.arch or "").lower()
    pc = is_pc(arch)
    if arch and arch not in ("aarch64", "arm64", "x86_64", "amd64"):
        if arch in ("i386", "i486", "i586", "i686", "x86"):
            sentence = "32-bit PCs are not supported. Use the Homeframe image or 64-bit Debian."
        else:
            sentence = (
                "32-bit Raspberry Pi OS is not supported. "
                "Flash the card again with the 64-bit image."
            )
        return {"tier": tier, "supported": False, "sentence": sentence}
    codename = (hardware.os_codename or "").lower()
    if codename in _RELEASES and _RELEASES.index(codename) < _RELEASES.index(_OLDEST):
        if pc:
            sentence = (
                f"Debian {codename.title()} is too old. Use the Homeframe image or Debian 13."
            )
        else:
            sentence = (
                f"Raspberry Pi OS {codename.title()} is too old. "
                "Flash the card again with the current release."
            )
        return {"tier": tier, "supported": False, "sentence": sentence}
    name = model or ("This mini PC" if pc else "This Pi")
    if no_graphics_driver(arch, hardware.gpu):
        sentence = (
            f"{name}: its graphics driver is not running, so it works in the light tier. "
            "Install the graphics firmware (the Homeframe image has it) and restart."
        )
    elif tier == "low":
        sentence = f"{name}: works in the light tier (no live camera video, simpler motion)."
    elif tier == "standard":
        sentence = f"{name}: works in the standard tier (everything, with lighter effects)."
    elif tier == "high":
        sentence = f"{name}: works in the full tier (everything, with every effect)."
    elif tier == "max":
        sentence = (
            f"{name}: works in the top tier (everything, and it can play video "
            "on its own screen)."
        )
    elif pc:
        sentence = f"{name}: a PC Homeframe does not know yet. It runs in the standard tier."
    else:
        sentence = "Not a Raspberry Pi Homeframe knows. It runs in the standard tier."
    return {"tier": tier, "supported": True, "sentence": sentence}


def _now() -> datetime:
    return datetime.now(UTC)


def _version_key(version: str | None) -> tuple[int, ...]:
    return tuple(int(p) for p in re.findall(r"\d+", version or ""))


REINSTALL = "Reinstall from the admin to turn on updates."
ROLLED_BACK = "the new version did not start"
QUEUE_STOPPED = "Not updated: the first screen kept its version, so the rest waited."


class ScreenSoftware:
    """The collection's reads and writes, and the staging rule.

    An update is one request with its own id. The Pi's helper writes the id
    into its result, so a result is matched to the request that asked for it:
    an old attempt's result, still on the Pi, never settles a retry. A screen
    is `done` only when the Pi says it kept the new version (its helper saw the
    new agent healthy, after which it cannot roll back), or, with no word from
    the helper, when it is still on the new version after UPDATE_TIMEOUT_S,
    well past the helper's 3-minute rollback window.

    "Update all screens" is a batch: one leader now, the rest `queued` under
    the batch id. Only the leader's own transition out of `updating` moves its
    batch on, so another screen's heartbeat (or the leader's next one) never
    does. A leader that never reports again is noticed by `sweep()`, which the
    admin's reads run too. One lock serializes it all: heartbeats and the
    admin's buttons arrive on different threads.
    """

    def __init__(self, store: Any, *, now=_now, on_settled=None) -> None:
        self._col = store.collection(COLLECTION, revisions=False)
        #: Told of each update that ends (`done` or `failed`), for Activity.
        self._on_settled = on_settled
        self._policy = store.collection(OS_POLICY_COLLECTION, revisions=False)
        self._test_builds = store.collection(TEST_BUILDS_COLLECTION, revisions=False)
        self._relay = store.collection(RELAY_COLLECTION, revisions=False)
        self._now = now
        self._lock = threading.RLock()

    # --- records ---------------------------------------------------------------

    def get(self, panel_id: str) -> dict[str, Any]:
        try:
            return self._col.get(panel_id)
        except Exception:  # noqa: BLE001 - no record yet: nothing known
            return {"id": panel_id}

    def _put(self, panel_id: str, record: dict[str, Any]) -> dict[str, Any]:
        return self._col.put(panel_id, record)

    def all(self) -> dict[str, dict[str, Any]]:
        return {r["id"]: r for r in self._col.list_all()}

    def forget(self, panel_id: str) -> None:
        try:
            self._col.delete(panel_id)
        except Exception:  # noqa: BLE001 - nothing to forget
            return

    # --- the OS policy -----------------------------------------------------------

    def os_policy(self) -> OsPolicy:
        try:
            return OsPolicy.model_validate(
                {k: v for k, v in self._policy.get(OS_POLICY_ID).items() if k in ("enabled", "at")}
            )
        except Exception:  # noqa: BLE001 - never set: off
            return OsPolicy()

    def os_policy_chosen(self) -> bool:
        """Whether the admin ever set the schedule (screens from an image
        update by default until then)."""
        try:
            return bool(self._policy.get(OS_POLICY_ID))
        except Exception:  # noqa: BLE001 - never set
            return False

    def set_os_policy(self, policy: OsPolicy) -> OsPolicy:
        self._policy.put(OS_POLICY_ID, policy.model_dump())
        return policy

    # --- announcing the server for it ------------------------------------------------

    def relay_policy(self) -> RelayPolicy:
        try:
            return RelayPolicy(enabled=bool(self._relay.get(RELAY_ID)["enabled"]))
        except Exception:  # noqa: BLE001 - never set: the default
            return RelayPolicy()

    def set_relay_policy(self, policy: RelayPolicy) -> RelayPolicy:
        self._relay.put(RELAY_ID, policy.model_dump())
        return policy

    # --- test builds ---------------------------------------------------------------

    def test_builds_until(self) -> datetime | None:
        """Until when the admin may send test builds (and screens may fetch
        them), or None: off, or switched on more than an hour ago."""
        try:
            until = datetime.fromisoformat(self._test_builds.get(TEST_BUILDS_ID)["until"])
        except Exception:  # noqa: BLE001 - never set, or unreadable: off
            return None
        return until if until > self._now() else None

    def set_test_builds(self, enabled: bool) -> datetime | None:
        until = self._now() + timedelta(seconds=TEST_BUILDS_FOR_S) if enabled else None
        self._test_builds.put(
            TEST_BUILDS_ID, {"until": until.isoformat(timespec="seconds") if until else None}
        )
        return until

    # --- what a report says ---------------------------------------------------------

    def heard(
        self,
        panel_id: str,
        *,
        version: str | None,
        hardware: Hardware | None = None,
        os_updates: int | None = None,
        result: UpdateResult | None = None,
        ota: bool | None = None,
    ) -> dict[str, Any]:
        """Fold one agent report in, and settle this screen's update if the
        report says how it went."""
        with self._lock:
            record = self.get(panel_id)
            record["version"] = version
            record["seen_at"] = self._now().isoformat(timespec="seconds")
            record["ota"] = ota is True
            if hardware is not None:
                record["hardware"] = hardware.model_dump()
            if os_updates is not None:
                record["os_updates"] = max(0, int(os_updates))
            self._settle(record, result)
            return record

    def _settle(self, record: dict[str, Any], result: UpdateResult | None) -> None:
        """`updating` → `done` or `failed`, saved; the batch moves on only here."""
        if record.get("state") != "updating" or not record.get("wanted"):
            self._put(record["id"], record)
            return
        version, wanted = record.get("version"), record["wanted"]
        mine = result is not None and result.request == record.get("request")
        # Kept the version it was asked for, or a newer one if the server's
        # moved on before the Pi fetched it; never the one it already ran.
        if (
            mine
            and result is not None
            and result.ok
            and version == result.version
            and _version_key(result.version) >= _version_key(wanted)
        ):
            record.update(state="done", message=None)
            log.info("screen_update_done", panel=record["id"], version=version)
        elif mine and result is not None and not result.ok:
            reason = (result.reason or ROLLED_BACK).rstrip(".")
            record.update(state="failed", message=f"Kept {result.kept or version}: {reason}.")
            log.warning("screen_update_failed", panel=record["id"], kept=result.kept)
        elif self._overdue(record):
            if version == wanted:
                record.update(state="done", message=None)
            else:
                record.update(
                    state="failed",
                    message=f"Kept {version or 'its version'}: it did not come back "
                    "on the new one.",
                )
        self._put(record["id"], record)
        if record["state"] in ("done", "failed"):
            self._settled(record)
        if record["state"] in ("done", "failed") and record.get("batch"):
            self._advance(record)

    def _settled(self, record: dict[str, Any]) -> None:
        if self._on_settled is None:
            return
        try:
            self._on_settled(record)
        except Exception:  # noqa: BLE001 — Activity must never stop an update settling
            log.warning("screen_update_settled_hook_failed", panel=record.get("id"))

    def _overdue(self, record: dict[str, Any]) -> bool:
        started = record.get("started_at")
        if not started:
            return False
        try:
            age = (self._now() - datetime.fromisoformat(started)).total_seconds()
        except ValueError:
            return True
        return age > UPDATE_TIMEOUT_S

    def sweep(self) -> None:
        """Settle updates whose screen went quiet: a leader that never reports
        again must not hold its batch for ever."""
        with self._lock:
            for record in self.all().values():
                if record.get("state") == "updating" and self._overdue(record):
                    self._settle(record, None)

    # --- asking for updates -------------------------------------------------------------

    def request(
        self,
        panel_id: str,
        version: str,
        *,
        state: str = "updating",
        batch: str | None = None,
        channel: str = "stable",
    ) -> dict[str, Any]:
        with self._lock:
            record = self.get(panel_id)
            record.update(
                wanted=version,
                # "test": the admin's "Send a test build"; the Pi fetches it
                # from /agent/test/ (agent/systemd/hadash-helper).
                channel=channel,
                state=state,
                message=None,
                request=uuid.uuid4().hex if state == "updating" else None,
                batch=batch,
                started_at=self._now().isoformat(timespec="seconds")
                if state == "updating"
                else None,
            )
            return self._put(panel_id, record)

    def request_if_idle(
        self, panel_id: str, version: str, *, channel: str
    ) -> dict[str, Any] | None:
        """`request`, unless the screen is updating or queued already: the
        check and the request under one lock, so two clicks make one."""
        with self._lock:
            if self.get(panel_id).get("state") in ("updating", "queued"):
                return None
            return self.request(panel_id, version, channel=channel)

    def request_all(self, panel_ids: list[str], version: str) -> list[str]:
        """Staged: the first out-of-date screen now, the rest once it has kept
        the new version. Returns the ids asked, the first first."""
        with self._lock:
            self.sweep()
            records = {pid: self.get(pid) for pid in panel_ids}
            stale = [
                pid
                for pid, record in records.items()
                if record.get("ota") is True
                and _version_key(record.get("version")) != _version_key(version)
                and record.get("state") not in ("updating", "queued")
            ]
            batch = uuid.uuid4().hex
            for index, pid in enumerate(stale):
                state = "updating" if index == 0 else "queued"
                self.request(pid, version, state=state, batch=batch)
            return stale

    def _advance(self, leader: dict[str, Any]) -> None:
        queued = [
            r
            for r in self.all().values()
            if r.get("state") == "queued" and r.get("batch") == leader.get("batch")
        ]
        for record in queued:
            if leader["state"] == "done":
                self.request(record["id"], record["wanted"])
            else:
                record.update(state=None, wanted=None, batch=None, message=QUEUE_STOPPED)
                self._put(record["id"], record)

    def wanted(self, panel_id: str) -> dict[str, str] | None:
        """The update this Pi should make now, if any: version and request id."""
        record = self.get(panel_id)
        if record.get("state") == "updating" and record.get("wanted") and record.get("request"):
            wanted = {"version": record["wanted"], "request": record["request"]}
            if record.get("channel") == "test":
                wanted["channel"] = "test"
            return wanted
        return None


_made = threading.Lock()


def _to_activity(ctx: Any):
    """How an update ended, in the admin's Activity (api/activity.py)."""

    def record(screen: dict[str, Any]) -> None:
        done = screen.get("state") == "done"
        if screen.get("id"):
            # The household report's count of updates that worked (opt-in).
            household_report.update_result("panel", screen["id"], ok=done)
        what = "screens.test_build" if screen.get("channel") == "test" else "screens.update"
        ctx.audit.record(
            actor="",
            action=f"{what}_done" if done else f"{what}_failed",
            target=screen.get("id"),
            detail={"version": screen.get("version"), "message": screen.get("message")},
            outcome="ok",
        )

    return record


def software_of(ctx: Any) -> ScreenSoftware:
    """One per app (its lock serializes the state machine; one server process)."""
    with _made:
        found = getattr(ctx, "_screen_software", None)
        if found is None:
            found = ScreenSoftware(ctx.store, on_settled=_to_activity(ctx))
            ctx._screen_software = found  # noqa: SLF001
        return found
