"""Panel and room persistence, and device-token authentication — FR-SEC-2, FR-P-6.

Token verification is the interesting part. Panels present a token on every
runtime request, so the check runs constantly — and until it was a digest
compare it was an Argon2 verify per presented token per panel, on the event
loop, for anyone who could reach the port (see `auth/tokens.py`). Stored
hashes are now `sha256$<hex>`; the legacy `$argon2` records still verify and
rewrite themselves in the digest form on their next successful verify, so
the migration happens on each panel's next heartbeat rather than by
re-provisioning it. A small cache of *successful* verifications keyed by the
token's digest keeps a kiosk polling once a second from re-reading every
record, and revocation still takes effect promptly because the cache is
cleared whenever a token changes.

Writes are serialized. The record is read-modify-written from two threads —
admin PATCHes on the threadpool, heartbeats now on the threadpool too — and
without the lock the interleaving `A reads, B reads, B saves, A saves`
silently reverted an admin's screen-policy edit under the next heartbeat.
"""

from __future__ import annotations

import hmac
import threading
import time
from typing import Any

from homeframe.auth.passwords import verify_password
from homeframe.auth.tokens import hash_token, is_digest_hash
from homeframe.core.logging import get_logger
from homeframe.models.panel import (
    PANEL_COLLECTION,
    PANEL_SCHEMA_VERSION,
    ROOM_COLLECTION,
    AndroidHealth,
    IssuedToken,
    LastRestart,
    Panel,
    PanelHealth,
    Room,
    ScreenPolicy,
    issue_token,
    utcnow_iso,
)
from homeframe.storage.json_store import Edit, JsonStore, RecordNotFound, StorageError

log = get_logger(__name__)

#: A screen's Home Screen icon unpaired (panels/home_link.py).
NO_HOME_KEY: dict[str, Any] = {
    "home_key_hash": None, "home_key_created_at": None, "home_last_seen": None,
}

# How long a verified token stays cached. Short enough that a revocation takes
# effect quickly even if the explicit invalidation were somehow missed.
TOKEN_CACHE_TTL_SECONDS = 60.0


_DISPLAY_FIELDS = ("display_transform", "rotate_ok", "rotate_why_not", "touch_follows")


def _display_of(display: dict | None, before: PanelHealth) -> dict:
    """The report's display fields, or the last ones when it sent none."""
    if display is None:
        return {name: getattr(before, name, None) for name in _DISPLAY_FIELDS}
    return {name: display.get(name) for name in _DISPLAY_FIELDS}


_VITALS = ("wifi_rssi_dbm", "network", "temp_c", "uptime_s")


def _vitals_of(vitals: dict | None) -> dict:
    """The vitals a report carried, by `PanelHealth`'s names."""
    return {name: (vitals or {}).get(name) for name in _VITALS}


_TOUCH = (
    "touch_faults", "touch_device", "touch_downs_per_s",
    "touch_blocked", "touch_blocked_device", "touchscreens",
)


def _touch_of(touch: dict | None) -> dict:
    """The touchscreen's verdict a report carried, by `PanelHealth`'s names."""
    return {name: (touch or {}).get(name) for name in _TOUCH}


_SHOWN = ("screen_shown", "screen_why_not")


def _shown_of(shown: dict | None) -> dict:
    """Whether the kiosk can be seen, and why not, as a report said it."""
    return {name: (shown or {}).get(name) for name in _SHOWN}


class PanelStore:
    def __init__(self, store: JsonStore) -> None:
        self._panels = store.collection(
            PANEL_COLLECTION, current_version=PANEL_SCHEMA_VERSION
        )
        self._rooms = store.collection(ROOM_COLLECTION, current_version=PANEL_SCHEMA_VERSION)
        # digest(token) → (panel_id, verified_at)
        self._token_cache: dict[str, tuple[str, float]] = {}
        # Re-entrant, because `authenticate` upgrades a legacy hash through
        # `update` while it may already hold the lock from a caller.
        self._lock = threading.RLock()

    # --- panels ------------------------------------------------------------

    def list(self) -> list[Panel]:
        panels = []
        for record in self._panels.list_all():
            try:
                panels.append(Panel.model_validate(record))
            except Exception as exc:  # noqa: BLE001 - one bad record must not blank the fleet
                # The scheduler's tick, the liveness scan and the admin list
                # all walk this; a record hand-edited into a shape the model
                # refuses (a malformed wake entity, say) must cost that one
                # panel, not every other panel's schedule with it.
                log.error("panel_record_invalid", panel_id=record.get("id"), error=str(exc))
        return panels

    def get(self, panel_id: str) -> Panel | None:
        try:
            return Panel.model_validate(self._panels.get(panel_id))
        except (RecordNotFound, StorageError):
            return None

    def save(self, panel: Panel, *, edit: Edit | None = None) -> Panel:
        with self._lock:
            record = self._panels.put(panel.id, panel.to_record(), edit=edit)
        return panel.model_copy(update={"revision": record["revision"]})

    def update(
        self, panel_id: str, patch: dict[str, Any], *, edit: Edit | None = None
    ) -> Panel:
        """Apply a partial change to the stored record, atomically.

        Read, merge and write under the lock, so a heartbeat landing between
        an admin's read and write cannot revert the edit — or the edit
        revert the heartbeat. Re-validated rather than `model_copy`'d, so
        the returned record carries a real `ScreenPolicy`, not the dict the
        patch arrived as. Raises `RecordNotFound` for an unknown panel.
        """
        with self._lock:
            panel = self.get(panel_id)
            if panel is None:
                raise RecordNotFound(f"Panel {panel_id!r} not found")
            updated = Panel.model_validate({**panel.to_record(), **patch})
            return self.save(updated, edit=edit)

    def create(
        self,
        panel_id: str,
        name: str,
        *,
        room_id: str | None = None,
        dashboard_id: str | None = None,
        performance_tier: str = "auto",
        screen: ScreenPolicy | None = None,
        kind: str = "agent",
        fully_host: str | None = None,
        kiosk_app: str | None = None,
        kiosk_ref: str | None = None,
    ) -> tuple[Panel, str]:
        """Create a panel and issue its first token.

        Returns the plaintext token alongside the panel — the only moment it
        exists outside the operator's hands (FR-SEC-2).
        """
        if self._panels.exists(panel_id):
            raise ValueError(f"Panel {panel_id!r} already exists")

        issued = issue_token()
        panel = Panel(
            id=panel_id,
            name=name,
            room_id=room_id,
            dashboard_id=dashboard_id,
            performance_tier=performance_tier or "auto",
            kind=kind,
            fully_host=fully_host,
            kiosk_app=kiosk_app,
            kiosk_ref=kiosk_ref,
            token_hash=issued.hash,
            token_created_at=utcnow_iso(),
            screen=screen or ScreenPolicy(),
        )
        self.save(panel)
        log.info("panel_created", panel_id=panel_id)
        return panel, issued.token

    def rotate_token(
        self, panel_id: str, issued: IssuedToken | None = None
    ) -> tuple[Panel, str]:
        """Issue a new token, invalidating the old one immediately (FR-SEC-2
        "tokens are per-panel and revocable").

        `issued` is a token minted beforehand by a caller that must hand it to
        the device *before* the server switches to it (panels/android.py: a
        provision that fails leaves both ends on the old token, not the
        server alone on a new one).
        """
        with self._lock:
            panel = self.get(panel_id)
            if panel is None:
                raise RecordNotFound(f"Panel {panel_id!r} not found")

            issued = issued or issue_token()
            # The Home Screen icon's key goes with the screen's (panels/home_link.py).
            updated = panel.model_copy(
                update={"token_hash": issued.hash, "token_created_at": utcnow_iso(), **NO_HOME_KEY}
            )
            self.save(updated)
            self._invalidate_cache(panel_id)
        log.info("panel_token_rotated", panel_id=panel_id)
        return updated, issued.token

    def revoke_token(self, panel_id: str) -> Panel:
        with self._lock:
            panel = self.get(panel_id)
            if panel is None:
                raise RecordNotFound(f"Panel {panel_id!r} not found")
            updated = panel.model_copy(
                update={"token_hash": None, "token_created_at": None, **NO_HOME_KEY}
            )
            self.save(updated)
            self._invalidate_cache(panel_id)
        log.info("panel_token_revoked", panel_id=panel_id)
        return updated

    def issue_home_key(
        self, panel_id: str, *, count: int, token_hash: str, key_hash: str
    ) -> Panel | None:
        """Spend the Home Screen pass numbered `count` for the screen whose key
        hashes to `token_hash`, and keep the icon's new key (its digest): None
        when that pass is not the screen's current one any more (spent, or the
        screen's key changed), so of two openings at once only one wins."""
        with self._lock:
            panel = self.get(panel_id)
            if panel is None or panel.home_pass_n != count or panel.token_hash != token_hash:
                return None
            now = utcnow_iso()
            return self.update(panel_id, {
                "home_pass_n": count + 1,
                "home_key_hash": key_hash,
                "home_key_created_at": now,
                "home_last_seen": now,
            })

    def forget_home_key(self, panel_id: str) -> Panel:
        """The icon's key ends, and so does any pass not spent yet."""
        with self._lock:
            panel = self.get(panel_id)
            if panel is None:
                raise RecordNotFound(f"Panel {panel_id!r} not found")
            return self.update(
                panel_id, {"home_pass_n": panel.home_pass_n + 1, **NO_HOME_KEY}
            )

    def delete(self, panel_id: str) -> None:
        with self._lock:
            try:
                self._panels.delete(panel_id)
            except RecordNotFound:
                pass
            self._invalidate_cache(panel_id)

    def assign_dashboard(self, panel_id: str, dashboard_id: str | None) -> Panel:
        """FR-P-6: reassign a panel's dashboard without touching the Pi."""
        with self._lock:
            panel = self.get(panel_id)
            if panel is None:
                raise RecordNotFound(f"Panel {panel_id!r} not found")
            updated = panel.model_copy(update={"dashboard_id": dashboard_id})
            self.save(updated)
        log.info("panel_reassigned", panel_id=panel_id, dashboard_id=dashboard_id)
        return updated

    def record_heartbeat(
        self,
        panel_id: str,
        *,
        source: str = "agent",
        memory_mb: float | None = None,
        fps: float | None = None,
        screen_state: str | None = None,
        agent_version: str | None = None,
        cdp_ok: bool | None = None,
        power_ok: bool | None = None,
        backlight_unanswered: bool | None = None,
        backlight_mode: str | None = None,
        ddc: str | None = None,
        ddc_monitors: list[dict] | None = None,
        page_painting: bool | None = None,
        screensaver_shown: str | None = None,
        display_recoveries: int | None = None,
        restarts: dict[str, int] | None = None,
        last_restart: LastRestart | None = None,
        restarts_asked: dict[str, int] | None = None,
        last_restart_asked: bool | None = None,
        asked_judged: bool = False,
        safe_mode: bool | None = None,
        compositor_fallback: bool | None = None,
        disk_free_mb: float | None = None,
        vitals: dict | None = None,
        touch: dict | None = None,
        shown: dict | None = None,
        backlight: str | None = None,
        display: dict | None = None,
        browser_ua: str | None = None,
        browser_clock_skew_s: int | None = None,
        android: AndroidHealth | None = None,
        arch: str | None = None,
    ) -> Panel | None:
        """Note that a panel reported in — under the subject that reported.

        `source` names who is speaking, because the two callers are different
        machines making different claims. "agent" is the panel's keeper — the
        Pi agent's report, or the Fully bridge's poll standing in for a
        tablet's — and is the only evidence `is_online` reads. "browser" is
        the page saying hello, which proves a browser somewhere holds the
        panel's token and nothing more: the bedroom Pi sat off the network for
        five days while a browser's heartbeats kept the merged `last_seen`
        minutes-old and the admin pill green.
        """
        with self._lock:
            panel = self.get(panel_id)
            if panel is None:
                return None
            update: dict = {"screen_state": screen_state or panel.screen_state}
            if source == "browser":
                # Only the browser's own timestamp. The health record is the
                # agent's testimony about the machine, and rebuilding it here —
                # carrying `cdp_ok`/`power_ok` forward under a fresh `reported_at`
                # — is how week-old flags got presented as freshly reported.
                update["browser_last_seen"] = utcnow_iso()
                if browser_ua:
                    update["browser_ua"] = browser_ua[:300]
                if browser_clock_skew_s is not None:
                    update["browser_clock_skew_s"] = browser_clock_skew_s
            else:
                update["last_seen"] = utcnow_iso()
                update["agent_last_seen"] = utcnow_iso()
                if arch:
                    # Kept when a report leaves it out: what the machine is
                    # does not change between two reports.
                    update["arch"] = arch[:32]
                update["health"] = PanelHealth(
                    memory_mb=memory_mb,
                    fps=fps,
                    reported_at=utcnow_iso(),
                    # Carried forward when a report omits them, so one older
                    # agent build — or one report that raced a restart — does
                    # not blank a value the admin is reading.
                    agent_version=agent_version or panel.health.agent_version,
                    cdp_ok=panel.health.cdp_ok if cdp_ok is None else cdp_ok,
                    power_ok=panel.health.power_ok if power_ok is None else power_ok,
                    # This report's word (#189), never carried forward: the
                    # agent says it every time, and an older one never does.
                    backlight_unanswered=backlight_unanswered,
                    backlight_mode=backlight_mode,
                    ddc=ddc,
                    ddc_monitors=ddc_monitors,
                    # Not carried forward: `None` here means the probe could
                    # not run this tick, and a stale "painting" from before a
                    # freeze is exactly the lie this field exists to end.
                    page_painting=page_painting,
                    screensaver_shown=screensaver_shown,
                    # A running total, carried forward like `cdp_ok`: it is
                    # what the next report is compared against.
                    display_recoveries=(
                        panel.health.display_recoveries
                        if display_recoveries is None
                        else display_recoveries
                    ),
                    # Running totals and the last restart (#134), carried
                    # forward the same way: an older agent, or a report that
                    # omits them, must not reset what the next is held to.
                    restarts=panel.health.restarts if restarts is None else restarts,
                    last_restart=(
                        panel.health.last_restart if last_restart is None else last_restart
                    ),
                    # The server's own tally of the asked-for ones (#213):
                    # this report's judgment when there is one, else as kept.
                    restarts_asked=(
                        restarts_asked if asked_judged else panel.health.restarts_asked
                    ),
                    last_restart_asked=(
                        panel.health.last_restart_asked
                        if last_restart_asked is None
                        else last_restart_asked
                    ),
                    # Carried forward: an older agent that does not know the
                    # field must not clear a safe mode the newer one set.
                    safe_mode=panel.health.safe_mode if safe_mode is None else safe_mode,
                    compositor_fallback=(
                        panel.health.compositor_fallback
                        if compositor_fallback is None
                        else compositor_fallback
                    ),
                    # Carried forward like safe_mode: an older agent says nothing.
                    disk_free_mb=(
                        panel.health.disk_free_mb if disk_free_mb is None else disk_free_mb
                    ),
                    # Carried forward: the mechanism is found once at the
                    # agent's start and does not change between reports.
                    backlight=(backlight or panel.health.backlight or None),
                    # The device's vitals (#123): this report's readings only,
                    # never carried forward, so a silent sensor reads as
                    # "not said" rather than as the last value it gave.
                    **_vitals_of(vitals),
                    # The touchscreen's verdict (#222), the same way: `None`
                    # is "not measured now", never the last thing it said.
                    **_touch_of(touch),
                    # Whether the kiosk can be seen (#217), the same way.
                    **_shown_of(shown),
                    # Which way up (agent display.py): carried forward as a
                    # whole when a report says nothing of it (an older agent).
                    **_display_of(display, panel.health),
                )
                if android is not None:
                    # The tablet app's rungs, stamped with this report. Only
                    # when the app sent them: a Pi agent's report must not
                    # blank a tablet record, and a tablet's must not linger
                    # as fresh once it stops saying. The charge limit is the
                    # server's finding over ADB, not the app's, and carried.
                    update["android"] = android.model_copy(
                        update={"reported_at": utcnow_iso(), **_charge_limit_of(panel.android)}
                    )
            updated = panel.model_copy(update=update)
            # Deliberately not logged: a heartbeat every 30s per panel would
            # drown the log in noise that carries no information when
            # everything is fine.
            return self.save(updated)

    def record_personal_checkin(self, panel_id: str, *, form: str | None = None) -> Panel:
        """Someone's own app checked in while closed (`/api/agent/personal`).

        Its own stamp, under the lock like a heartbeat. `form` is what the app
        says it runs on ("phone" or "tablet"), kept when it says one. Raises
        `RecordNotFound` for an unknown panel.
        """
        with self._lock:
            panel = self.get(panel_id)
            if panel is None:
                raise RecordNotFound(f"Panel {panel_id!r} not found")
            update: dict[str, Any] = {"personal_last_seen": utcnow_iso()}
            if form in ("phone", "tablet"):
                update["form"] = form
            return self.save(panel.model_copy(update=update))

    def record_charge_limit(
        self, panel_id: str, *, state: str, manufacturer: str | None
    ) -> Panel:
        """What the server found of the tablet's own charge limit over ADB
        (panels/charge_limit.py), merged into the tablet's record under the
        lock so a report landing meanwhile keeps its rungs and this its
        finding. A tablet that has not reported yet gets a record of its own,
        as provisioning gives it. Raises `RecordNotFound` for an unknown panel.
        """
        with self._lock:
            panel = self.get(panel_id)
            if panel is None:
                raise RecordNotFound(f"Panel {panel_id!r} not found")
            android = panel.android or AndroidHealth()
            updated = panel.model_copy(update={"android": android.model_copy(update={
                "charge_limit": state,
                "manufacturer": manufacturer,
                "charge_limit_checked_at": utcnow_iso(),
            })})
            return self.save(updated)

    def record_adb(self, panel_id: str, *, reachable: bool) -> Panel:
        """Whether the server reached the tablet over ADB (panels/android.py),
        merged under the lock like the charge limit's finding. Raises
        `RecordNotFound` for an unknown panel."""
        with self._lock:
            panel = self.get(panel_id)
            if panel is None:
                raise RecordNotFound(f"Panel {panel_id!r} not found")
            android = panel.android or AndroidHealth()
            updated = panel.model_copy(update={"android": android.model_copy(update={
                "adb_reachable": reachable,
                "adb_checked_at": utcnow_iso(),
            })})
            return self.save(updated)

    # --- token authentication (FR-SEC-2) ----------------------------------

    def authenticate(self, token: str, *, allow_legacy: bool = True) -> Panel | None:
        """Resolve a device token to its panel, or None.

        Constant work regardless of outcome where it matters: an unknown token
        is checked against every panel with a token set — no early return —
        so timing does not reveal which panel ids exist.

        `allow_legacy=False` is the cheap pass: digest records only, no KDF.
        The caller runs it first for every presented token and enters the
        Argon2 pass only when some panel is still on a legacy hash, and then
        under a per-client limiter. A legacy match rewrites the record in
        the digest form, so each panel pays the KDF exactly once more.
        """
        if not token or len(token) > 512:
            return None

        presented = hash_token(token)
        cached = self._token_cache.get(presented)
        if cached is not None:
            panel_id, verified_at = cached
            if time.monotonic() - verified_at < TOKEN_CACHE_TTL_SECONDS:
                panel = self.get(panel_id)
                # Re-read rather than trusting the cache blindly: a revocation
                # between cache writes must take effect.
                if panel is not None and panel.token_hash is not None:
                    return panel
            self._token_cache.pop(presented, None)

        matched: Panel | None = None
        for panel in self.list():
            if panel.token_hash is None:
                continue
            if is_digest_hash(panel.token_hash):
                if hmac.compare_digest(presented, panel.token_hash) and matched is None:
                    matched = panel
                continue
            if not allow_legacy:
                continue
            if verify_password(panel.token_hash, token) and matched is None:
                matched = self._upgrade_hash(panel, presented)

        if matched is not None:
            self._token_cache[presented] = (matched.id, time.monotonic())
        return matched

    def _upgrade_hash(self, panel: Panel, digest: str) -> Panel:
        """Rewrite a legacy Argon2 record in the digest form, once verified."""
        try:
            upgraded = self.update(panel.id, {"token_hash": digest})
        except RecordNotFound:
            # Deleted under us; the verify still stood for this request.
            return panel
        log.info("panel_token_hash_upgraded", panel_id=panel.id)
        return upgraded

    def legacy_token_panels(self) -> list[str]:
        """Panels still holding an Argon2 token hash — the ones a junk token
        can still buy KDF work against, until they next check in."""
        return sorted(
            panel.id
            for panel in self.list()
            if panel.token_hash is not None and not is_digest_hash(panel.token_hash)
        )

    def has_legacy_tokens(self) -> bool:
        return bool(self.legacy_token_panels())

    def _invalidate_cache(self, panel_id: str) -> None:
        for digest, (cached_id, _) in list(self._token_cache.items()):
            if cached_id == panel_id:
                del self._token_cache[digest]

    # --- rooms -------------------------------------------------------------

    def list_rooms(self) -> list[Room]:
        rooms = []
        for record in self._rooms.list_all():
            try:
                rooms.append(Room.model_validate(record))
            except Exception as exc:  # noqa: BLE001 - same rule as `list`
                log.error("panel_record_invalid", room_id=record.get("id"), error=str(exc))
        return rooms

    def get_room(self, room_id: str) -> Room | None:
        try:
            return Room.model_validate(self._rooms.get(room_id))
        except (RecordNotFound, StorageError):
            return None

    def save_room(self, room: Room, *, edit: Edit | None = None) -> Room:
        record = self._rooms.put(room.id, room.to_record(), edit=edit)
        return room.model_copy(update={"revision": record["revision"]})

    def delete_room(self, room_id: str) -> None:
        try:
            self._rooms.delete(room_id)
        except RecordNotFound:
            pass

    def panels_in_room(self, room_id: str) -> list[Panel]:
        """Backs `scope: occupied-room` rule resolution (FR-R-3)."""
        return [panel for panel in self.list() if panel.room_id == room_id]


def _charge_limit_of(android: AndroidHealth | None) -> dict[str, Any]:
    """The server's own findings in a tablet record, for a report to carry."""
    if android is None:
        return {}
    return {
        "charge_limit": android.charge_limit,
        "manufacturer": android.manufacturer,
        "charge_limit_checked_at": android.charge_limit_checked_at,
        "adb_reachable": android.adb_reachable,
        "adb_checked_at": android.adb_checked_at,
    }
