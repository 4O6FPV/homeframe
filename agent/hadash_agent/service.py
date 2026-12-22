"""The agent — FR-P-1..6, talking to the Homeframe server rather than to a broker.

Two halves, and keeping them separate is the point:

- **Deciding** what the screen should be doing. Local, from the cached policy,
  every tick. Works with the server unreachable, which is why a bedroom panel
  still goes dark at 22:00 through a server reboot.
- **Being told** what to do. From the server over a WebSocket, so Home
  Assistant flipping `switch.bedroom_screen` reaches the backlight immediately
  rather than at the next poll.

A directive wins until the next thing that would change the answer — otherwise
turning the screen on from HA at 2am would be undone a second later by the
night window, and the switch would look broken.
"""

from __future__ import annotations

import os
import shutil
import socket
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from hadash_agent import __version__, screen_cycle, vitals
from hadash_agent import backlight as backlight_module
from hadash_agent.adopt import hardware
from hadash_agent.av import AUDIO_RUNTIME, AvManager, pulse_env, repair_microphone
from hadash_agent.backlight import BacklightController, discover
from hadash_agent.camera import CameraHold, CameraUse, HouseCamera
from hadash_agent.compositor import Fallback
from hadash_agent.config import DEFAULT_CACHE_DIR, AgentConfig, writable_cache_dir
from hadash_agent.ddc import DdcMonitor
from hadash_agent.discovery import (
    UNREACHABLE_BEFORE_DISCOVERY,
    clear_adopted,
    discover_server,
    load_adopted,
    save_adopted,
)
from hadash_agent.display import Rotation
from hadash_agent.flags import apply_flags, ensure_line
from hadash_agent.gpuaccel import Accel
from hadash_agent.housezone import ZONE_EXPRESSION, HouseZone, page_on_zone
from hadash_agent.keys import KeyInjector
from hadash_agent.kiosk import KioskController, ensure_kiosk_home
from hadash_agent.logging import get_logger, set_level
from hadash_agent.looking import LookingWatch
from hadash_agent.offline import OfflinePage
from hadash_agent.onscreen import BACKLIGHT_UNKNOWN, Watch
from hadash_agent.policy import AWAKE, ScreenPolicy, load_cached, save_cached
from hadash_agent.relay import LOST_AFTER as RELAY_LOST_AFTER
from hadash_agent.relay import Relay
from hadash_agent.restarts import RestartLedger
from hadash_agent.safemode import RecoveryLedger, with_safe_flags
from hadash_agent.server import ServerClient
from hadash_agent.software import Software
from hadash_agent.soundshare import ScreenSound, lan_address
from hadash_agent.support import Support
from hadash_agent.touch import (
    TouchWatcher,
    device_name,
    find_touch_devices,
    list_touchscreens,
)
from hadash_agent.touchguard import TouchGuard
from hadash_agent.touchhealth import TouchHealth
from hadash_agent.voice import VoiceService, install_result, request_sound

log = get_logger(__name__)


def sd_notify(state: str) -> None:
    """Best-effort datagram to systemd's notify socket (Type=notify).

    Pure python on purpose — the unit's watchdog must not hinge on an extra
    dependency reaching every Pi. The kitchen agent sat wedged-but-running
    for three days while systemd showed `active (running)`: Restart= only
    covers a process that exits, and this is the half that covers one that
    does not. No NOTIFY_SOCKET — running by hand, or under Type=simple — is
    a silent no-op.
    """
    addr = os.environ.get("NOTIFY_SOCKET")
    if not addr:
        return
    target = "\0" + addr[1:] if addr.startswith("@") else addr
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.connect(target)
            sock.sendall(state.encode())
    except OSError:
        # The watchdog exists to catch a wedged agent; a failed notify must
        # not become one.
        pass


def _shown_matches(target: str, shown: str) -> bool:
    """Mirror of the server's ScreenScheduler.shown_matches mapping.

    `awake` and `dim` leave the page on the dashboard — which the runtime
    calls `off` or `awake` depending on where the answer comes from — and an
    `off` target means the black face. Every other target names its own face.
    Kept in lockstep with rules/screen.py; a drift here spends reloads on
    pages that are fine.
    """
    if target in ("awake", "dim"):
        return shown in ("off", "awake")
    if target == "off":
        return shown == "black"
    return shown == target


#: The resting faces the server can ask the page to wear — every ScreenMode
#: except `dim` and `off`, which move the backlight rather than the page
#: (backend/homeframe/models/panel.py, `ScreenMode`). Kept in lockstep by
#: test_the_agent_knows_every_mode_the_server_can_emit. A directive naming
#: one is accepted verbatim: the old agent knew only black and clock, mapped
#: the kitchen's ambient to black, and then read the scheduler's companion
#: screen_power as a person waking the panel — so it reported "on" and
#: restarted its idle clock while the wall rested.
#: The shortest gap between two attempts to send the browser home.
HOME_EVERY_SECONDS = 60.0

PAGE_MODES = frozenset({"ambient", "clock", "black", "night", "photos"})

#: How long after the touch watchers start before "no touch device is open"
#: may veto the local schedule. A healthy watcher marks itself connected on
#: the first event or tick from its device (touch.py yields TICK within 15 s
#: of silence); the agent's first tick runs before that, and a bedroom
#: refusing to sleep for a tick at every 04:30 reboot would light the room
#: nightly for nothing.
WAKE_GUARD_GRACE_SECONDS = 30.0


class ScreenAgent:
    def __init__(
        self,
        config: AgentConfig,
        *,
        server: ServerClient | None = None,
        backlight: BacklightController | None = None,
        kiosk: KioskController | None = None,
        keys: KeyInjector | None = None,
        rotation: Rotation | None = None,
        av: AvManager | None = None,
        voice: VoiceService | None = None,
        support: Support | None = None,
        touch_guard: TouchGuard | None = None,
        relay: Relay | None = None,
        zone: HouseZone | None = None,
        clock: Callable[[], datetime] = datetime.now,
        monotonic: Callable[[], float] = time.monotonic,
        notify: Callable[[str], None] | None = None,
    ) -> None:
        self.config = config
        self._clock = clock
        self._monotonic = monotonic
        self._notify = notify or sd_notify
        # Assert the cache rung before anything reads or writes it. The
        # kitchen's toml named a directory under another user's home, the
        # unit runs as `hadash` under ProtectSystem=strict, and every fetch
        # logged policy_cache_write_failed while the offline cache the whole
        # design rests on had never worked. systemd hands the unit its own
        # writable directory in $STATE_DIRECTORY (colon-separated if several;
        # ours has one), and that — or the default it names — is the
        # fallback. `config.policy_cache` derives from cache_dir, so both the
        # policy and the adopted-URL cache follow.
        state_dir = os.environ.get("STATE_DIRECTORY", "").split(":")[0]
        config.cache_dir = writable_cache_dir(
            config.cache_dir, Path(state_dir) if state_dir else DEFAULT_CACHE_DIR
        )
        self.software = Software(config.cache_dir)
        self._hardware = hardware()
        # What the kiosk's browser really accelerates (gpuaccel.py): the
        # server's top tier is decided from it, never from "is a PC".
        self._accel = Accel(port=config.cdp_port)
        # Where the toml points — the address of last resort — kept apart
        # from whatever discovery adopts later.
        self._home_url = config.server_url
        # How many times this agent has found the display powered down without
        # having asked for it, and put it back. Reported, because a panel that
        # silently self-heals every ten minutes is a panel with a fault nobody
        # will ever look at.
        self._recovered_displays = 0
        # Whether the display is observed off right now with every recovery
        # rung already proven dead against it. The desk backend logged forty
        # "display_recovered_by_agent" lines in 48 minutes while the panel's
        # own journal said dpms_all_candidates_failed on every rung — the
        # count moved on the attempt, not the outcome. The rule is the memory
        # rule: assert the rung, not the outcome. This latch is what keeps
        # the failure to one line per blackout instead of one per tick.
        self._display_stuck_off = False
        # The backlight wears the night's level (`dim` was applied and no day
        # level since): the next lit face that is not `dim` puts the day's
        # back, a resting face included (`_apply`).
        self._dimmed = False
        # The lit level this agent last wrote (`_day_brightness` at that
        # moment), None before any: how a dimmer window's edge is noticed
        # (`_follow_lit_level`).
        self._worn: int | None = None

        # A previous run's discovery outlives a restart: the cached URL is
        # runtime state beside the policy cache, not an edit to the root-owned
        # bootstrap config — which stays exactly as installed, as the address of
        # last resort. An injected client (tests) is taken as-is.
        self.server = server or ServerClient(
            config.server_url, config.device_token, verify_tls=config.verify_tls
        )
        # Repointed rather than constructed on the adopted address, so the
        # client's `home_url` stays the toml's: a 401 from the adopted host is
        # then recognizable as "not our server" instead of "token revoked".
        adopted = None if server else load_adopted(config.cache_dir)
        if adopted:
            self.server.repoint(adopted)
        # The admin's word on the backlight (backlight.py `MODES`), as last
        # served: read before the backlight is opened.
        self._backlight_mode = backlight_module.kept_mode(config.cache_dir)
        # An injected backlight (tests) is kept whatever the mode says.
        self._backlight_given = backlight is not None
        self.backlight = backlight or self._backlight(config, self._backlight_mode)
        # The on-disk end of the recovery ladder (safemode.py). Beside the
        # policy cache, so it survives the reboots it is counting.
        self.ledger = RecoveryLedger(config.cache_dir / "recovery.json")
        # The flags the server last served, kept raw so safe mode can be
        # added to (and later taken off) them.
        self._served_flags: list[str] | None = None
        # Every restart this screen makes on its own, as running totals
        # since install (restarts.py), beside the ledger for the same reason:
        # they have to outlive the reboots they count. The kiosk unit's own
        # restart count is asked of the kiosk controller, which knows the
        # unit (and that a `signal` topology has none).
        self.restarts = RestartLedger(
            config.cache_dir / "restarts.json",
            unit_restarts=self._kiosk_unit_restarts,
            unit_exit=self._kiosk_unit_exit,
        )
        # Present while this run is going; found at the next start in the
        # same boot, the run ended without a clean stop (restarts.py).
        self._run_marker = config.cache_dir / "agent-running"
        self.kiosk = kiosk or KioskController(
            cdp_port=config.cdp_port,
            service=config.kiosk_service,
            user_service=config.kiosk_user_service,
            restart_strategy=config.kiosk_restart,
            ledger=self.ledger,
            on_safe_mode=self._write_safe_flags,
            restarts=self.restarts,
        )
        # The wall's own page for when the server cannot be reached
        # (offline.py): put on disk now, so it is there for the browser
        # before the first server reply — and for the next boot.
        self.offline = OfflinePage(config.cache_dir)
        self._offline_ready = self.offline.install()
        if self._offline_ready and hasattr(self.kiosk, "local_page"):
            self.kiosk.local_page = self.offline.url
        # The panel's on-screen keyboard reaches embedded pages through here:
        # the browser is the only thing that can deliver a key across a frame
        # boundary, and DevTools is the only way to ask it to.
        self.keys = keys or KeyInjector(cdp_port=config.cdp_port)
        # Which way up the picture is (display.py): the admin's Rotation,
        # kept on the glass, in kanshi's config and in touch's calibration.
        self.rotation = rotation or Rotation(config.cache_dir, monotonic=monotonic)
        # Running, but can it be seen (onscreen.py, #189): a desktop that has
        # the display, seatd not running, a desktop set to start at boot.
        self.onscreen = Watch(monotonic=monotonic)
        # labwc killed by a signal at every start: the kiosk under cage
        # instead (compositor.py, #189). An update gets labwc another try.
        self.compositor = Fallback(config.cache_dir)
        self.compositor.expire()
        # Touch kept from the kiosk's window system by root's guard, before
        # the kiosk starts, and what this agent asks of it (touchguard.py).
        self.touch_guard = touch_guard or TouchGuard(config.cache_dir)
        self._touch_blocked = False
        # Set when the backlight comes back on: the picture's way up is read
        # back at once rather than at the next half-minute check.
        self._woke = False

        # Cached policy first, so a panel that boots while the server is down
        # still knows when night is.
        self.policy = load_cached(config.policy_cache) or ScreenPolicy()
        self._apply_ddc_power()
        self.panel_id: str | None = None
        # The board's path as the server last served it, kept by the offline
        # page's data: a screen that boots with the server down still knows
        # where home is, so the offline page can go back on its own.
        kept_path = self.offline.state.get("kioskPath")
        self.kiosk_path: str | None = (
            kept_path if isinstance(kept_path, str) and kept_path.startswith("/") else None
        )
        self._homed_at = float("-inf")
        self._synced_once = False
        self._flags_restart_pending = False
        # Announcing the server on this screen's network for it (relay.py):
        # only once the server has said the house wants it, and only while
        # the server answers this screen's token.
        self.relay = relay or Relay()
        self._relay_wanted = False
        # The house's time zone, as the server serves it (housezone.py).
        self.zone = zone or HouseZone(
            env_path=config.kiosk_env, restart=self._restart_for_flags,
            on_zone=self._page_on_zone,
        )
        # One browser restart covers everything one server reply changed
        # (`_restart_for_flags`): None outside a reply and until it is asked.
        self._reply_restart: bool | None = None
        self._in_reply = False

        self._last_activity = monotonic()
        self._applied: str | None = None
        # An explicit command — or a touch — outranks the schedule until the
        # person who caused it has plainly gone away. Without this, "turn the
        # screen on" at 2am is undone by the very next tick and the switch in
        # Home Assistant looks broken; and a tap on a bedroom panel at 23:00
        # wakes it for exactly one tick, which is worse.
        self._override: str | None = None
        self._override_day: str | None = None
        # The phase (day/night) the override arrived in; an `off` from HA
        # lasts until that flips, not until the idle window.
        self._override_night: bool | None = None
        # Decide-and-apply, _set_override and _apply share this: a directive
        # landing on the listener thread mid-tick used to interleave its own
        # hardware writes with the tick's, the last writer winning at random.
        # Re-entrant because _set_override applies through _apply.
        self._lock = threading.RLock()
        # The local wake guard: once the touch watchers are running (and past
        # the grace), a schedule that says "off" with no touch device open is
        # refused — the kitchen slept on a dead touchscreen and needed a
        # power cut. Latched so the refusal is one line per episode.
        self._watching = False
        self._watching_since = 0.0
        self._sleep_refused = False
        # The watchdog's last non-quiet outcome, so it is said on the change
        # rather than sixty times per deferred reboot.
        self._last_watchdog_outcome: str | None = None

        # Live tuning, seeded from the file and overwritten by whatever the
        # server serves. The file value is the offline fallback, same shape as
        # the cached screen policy.
        self.poll_seconds = config.poll_seconds
        self._log_level = config.log_level.upper()

        self._stop = threading.Event()
        # A screen change wakes the loop so the server (and HA's switch) hear
        # it now, not at the next poll_seconds report: HA's screen switch read
        # "on" for up to 30 s after the glass went dark.
        self._kick = threading.Event()
        self._last_reported_state: str | None = None
        self._threads: list[threading.Thread] = []
        # The screen's microphone, speaker and camera (av.py, #232): what is
        # there, which are used, and the admin's tests. Listing opens none of
        # them. `_av_wanted` is the server saying it has no list (it keeps
        # the list in memory, and a restarted server asks again).
        self.av = av or AvManager(
            config.cache_dir,
            post_result=getattr(self.server, "av_result", None),
            post_still=getattr(self.server, "av_still", None),
            on_change=self._kick.set,
            # The default microphone became a microphone array's voice
            # source: a running satellite starts again on it.
            on_microphone=lambda: self.voice.restart(),
            # A USB microphone that gives no data: root checks it against its
            # table of devices with a known fault (hadash-helper audio-quirks).
            repair=lambda: repair_microphone(self.software.run_dir),
            # The satellite's own playback level: the speaker test plays at it.
            voice_level=lambda: getattr(self.voice, "reply_level", lambda: None)(),
        )
        self._av_wanted = False
        # Who has the camera (camera.py `CameraUse`): one object for the
        # admin's test, the who's-looking watch and the house camera.
        self.camera_use = getattr(self.av, "camera_use", None) or CameraUse()
        # Who's looking from this screen's own camera (looking.py): off, and
        # the camera closed, until the server turns it on for this screen.
        self.looking = LookingWatch(
            camera=lambda: getattr(self.av, "picked_camera", lambda: None)(),
            post=getattr(self.server, "looking_still", None),
            camera_use=self.camera_use,
            on_change=self._kick.set,
        )
        # The house camera (camera.py): this screen's camera pushed to the
        # house's go2rtc, as its own unit. Off, and nothing started, until the
        # server says so. A changed setting the socket missed is read again
        # off the loop (`_config_wanted`), never inside a reply.
        self._config_wanted = False
        self.house_camera = HouseCamera(
            self.software.run_dir,
            use=self.camera_use,
            camera=lambda: getattr(self.av, "picked_camera", lambda: None)(),
            emit=getattr(self.kiosk, "evaluate", None),
            resync=self._want_config,
            on_change=self._kick.set,
        )
        # The camera test asks the stream to give the camera up for a still
        # (av.py `_still_past_stream`): the stream hears it at once, not at
        # the next tick.
        self.camera_use.listen(self.house_camera.ensure)
        # A call that shows this screen's camera (#242): the page has the
        # camera for as long as the server says, and the stream stands down.
        self.camera_hold = CameraHold(self.camera_use)
        # Whether the kiosk's own sound server is up (lib/sound.sh), as last seen.
        self._sound_server = False
        # This screen's sound in other rooms (soundshare.py): its own unit,
        # started only while the server says somebody asked for it.
        self.screen_sound = ScreenSound(
            self.software.run_dir,
            sound_server=lambda: self._sound_server,
            address=lambda: lan_address(self.config.server_url),
            resync=self._want_config,
            on_change=self._kick.set,
        )
        # The voice satellite (voice.py): its own unit, started only while
        # the admin has it on for this screen.
        self.voice = voice or VoiceService(
            config.cache_dir,
            self.software.run_dir,
            emit=getattr(self.kiosk, "evaluate", None),
            duck=self.av.duck,
            request_install=lambda: request_sound(self.software.run_dir, voice=True),
            install_result=install_result,
            on_change=self._kick.set,
            cancels_echo=lambda: self.av.cancels_echo(),
        )
        # Look inside this screen (support.py, #235): the admin's device
        # report, gathered off this loop, and remote access (SSH), which the
        # root helper turns on only for a grant the server signed.
        self.support = support or Support(
            self.software.run_dir,
            post_report=getattr(self.server, "device_report", None),
            on_change=self._kick.set,
            env=pulse_env,
        )
        self._watchers: list[TouchWatcher] = []
        self._touch_faults_said: list[str] = []
        self._touch_blocked_said: list[str] = []
        self._pending_touch = False

        # The server's applied screen target, from the report reply — held so
        # the paint probe's "what the page says it shows" has something to be
        # held against. Two consecutive misses earn one page reload per
        # divergence episode: the desk's night-face-at-noon needed exactly
        # this and nothing the panel had could do it.
        self._screen_target: str | None = None
        self._shown_misses = 0
        self._shown_reloaded = False

    @staticmethod
    def _backlight(
        config: AgentConfig, mode: str = backlight_module.AUTO
    ) -> BacklightController:
        """The display's backlight, as the admin's setting has it
        (backlight.py `MODES`).

        Left alone (not opened, nothing switches the screen off, which stays
        lit behind a black page) when the admin said so, or when a write to
        it once timed out (backlight.py `unanswered`) and the admin has not
        said "control it"; "control it" also clears that memory."""
        memory = config.cache_dir / backlight_module.UNANSWERED_FILE
        device = discover()
        if mode == backlight_module.CONTROL:
            backlight_module.forget_unanswered(memory)
        elif mode == backlight_module.LEAVE:
            log.warning(
                "backlight_left_alone",
                device=device.path.name if device is not None else None,
                why="setting",
                hint="this screen is set to leave its backlight alone (the screen's "
                "Device page in the admin): it is not dimmed or switched off.",
            )
            return BacklightController(None, leave_lit=True)
        elif device is not None and device.path.name in backlight_module.unanswered(memory):
            log.warning(
                "backlight_left_alone",
                device=device.path.name,
                why="unanswered",
                hint="a write to this display's backlight once timed out, and on such "
                "a display that can leave its touchscreen sending touches nobody made "
                "until the power is cut. It is not dimmed or switched off any more. "
                'To try it again, pick "Control it" for the backlight on the screen\'s '
                "Device page in the admin.",
            )
            return BacklightController(None, leave_lit=True)
        return BacklightController(
            device,
            dpms_command=config.dpms_command or None,
            memory=memory,
            # A monitor on HDMI or DisplayPort: its brightness over the cable
            # (ddc.py, #59). Looked for on a thread of its own; the start
            # does not wait for it.
            ddc=DdcMonitor(state_dir=config.cache_dir) if device is None else None,
        )

    def _apply_ddc_power(self) -> None:
        """The policy's "Monitor standby" (#246) reaches the backlight: a
        monitor's own power mode over its cable as well as the output's
        (ddc.py). Off unless the policy says exactly `true`."""
        setter = getattr(self.backlight, "set_ddc_power", None)
        if setter is not None:
            setter(self.policy.ddc_power is True)

    def _set_backlight_mode(self, mode: object) -> None:
        """The served setting (`screen.backlight`). A change is applied now,
        with no restart: the backlight is opened again as the new word has
        it, and the screen's state is applied to it at the next tick."""
        if mode not in backlight_module.MODES or mode == self._backlight_mode:
            return
        log.warning("backlight_mode", panel=self.panel_id, was=self._backlight_mode, to=mode)
        backlight_module.keep_mode(self.config.cache_dir, mode)
        with self._lock:
            self._backlight_mode = mode
            if self._backlight_given:
                return
            previous = self.backlight
            if mode == backlight_module.LEAVE:
                # Lit and full before it is let go of: a screen left alone
                # while it was off or dimmed would stay that way. Nothing is
                # written when it already reads so.
                previous.set_power(True)
                previous.set_brightness(100)
            self.backlight = self._backlight(self.config, mode)
            self._apply_ddc_power()
            previous.close()
            # Whatever the screen shows now is applied to the new one.
            self._applied = None
        self._kick.set()

    # --- server ------------------------------------------------------------

    def sync(self) -> bool:
        """Fetch config and cache the policy. False if the server is unreachable."""
        # With what this machine is, so the flags served are already the
        # ones for it and the first restart is the only one (#251).
        config = self.server.fetch_config(hardware=self._hardware_facts())
        if not config:
            return False
        self._apply_server_config(config)
        self._synced_once = True
        return True

    def _hardware_facts(self) -> dict:
        """What this machine is: one answer for the config request and the
        report, so both are served the same browser flags."""
        return {**self._hardware, **self._accel.fields()}

    def _page_on_zone(self, zone: str) -> bool | None:
        """Whether the page that is up keeps `zone`'s time (housezone.py)."""
        ask = getattr(self.kiosk, "ask_page", None)
        if not callable(ask):
            return None
        try:
            return page_on_zone(ask(ZONE_EXPRESSION), zone)
        except Exception as exc:  # noqa: BLE001 - "cannot tell" is an answer
            log.debug("page_zone_unknown", error=str(exc))
            return None

    def _apply_server_config(self, payload: dict) -> None:
        self._reply_restart, self._in_reply = None, True
        try:
            self._apply_reply(payload)
        finally:
            self._reply_restart, self._in_reply = None, False

    def _apply_reply(self, payload: dict) -> None:
        panel = payload.get("panel") or {}
        if panel.get("id"):
            self.panel_id = panel["id"]
        if payload.get("kiosk_path"):
            self.kiosk_path = payload["kiosk_path"]
        self._update_offline(payload)
        tuning = payload.get("tuning") or {}
        # poll_seconds and log_level are policy, not hardware, so the served
        # values win over /etc/hadash-agent.toml — the file is only the answer
        # for a panel that cannot reach its server (ENDPOINT-CONTRACT.md, #105).
        # Absent keys change nothing: heartbeat replies carry no tuning block,
        # and "not mentioned" must not mean "reset to the file".
        poll = tuning.get("poll_seconds")
        if isinstance(poll, (int, float)) and int(poll) >= 5 and int(poll) != self.poll_seconds:
            log.info("poll_updated", panel=self.panel_id, seconds=int(poll))
            self.poll_seconds = int(poll)
        level = tuning.get("log_level")
        if isinstance(level, str) and level and level.upper() != self._log_level:
            log.info("log_level_updated", panel=self.panel_id, to=level.upper())
            self._log_level = level.upper()
            set_level(level)
        # The recovery decision, served (#130). Absent means unchanged — the
        # heartbeat reply carries no kiosk block and must not reset anything.
        kiosk = payload.get("kiosk")
        if isinstance(kiosk, dict) and kiosk.get("service"):
            self.kiosk.apply_topology(
                service=str(kiosk["service"]),
                user_service=bool(kiosk.get("user_service", False)),
                restart=str(kiosk.get("restart", "unit")),
            )
        # The sound server's line, inside the reply (#248): a screen just
        # adopted wrote it a tick after this reply's flags and asked for a
        # restart of its own. Here one restart covers both (`_restart_for_flags`).
        # After the topology above (the restart has to know the kiosk's unit)
        # and before the flags, so the line is on disk before the browser is
        # stopped: the unit reads the file when it starts again.
        try:
            self._follow_sound_server()
        except Exception as exc:  # noqa: BLE001 - never lose a sync over it
            log.warning("sound_server_follow_failed", error=str(exc))
        served = tuning.get("browser_flags")
        if isinstance(served, list):
            self._served_flags = served
        if self.ledger.safe:
            # Safe mode's flags ride on top of whatever the server serves.
            served = with_safe_flags(served if isinstance(served, list) else self._served_flags)
        if served and self.config.kiosk_env:
            # The one place tier tuning reaches a running panel without SSH.
            # `apply_flags` is a no-op unless the flags line genuinely differs,
            # so a steady config cannot restart-loop the kiosk.
            outcome = apply_flags(
                served, env_path=self.config.kiosk_env, restart=self._restart_for_flags
            )
            if outcome not in ("unchanged", "nothing-served", "no-env-file"):
                log.warning("kiosk_flags", outcome=outcome, panel=self.panel_id)
        # The screen's Rotation (display.py). Absent: an older server, or a
        # reply that does not carry it — unchanged. null: not set, so what
        # the install (or a person) set stays.
        if "rotation" in payload:
            self.rotation.set(payload.get("rotation"))
        # The screen's sound and camera choices and its voice satellite
        # (av.py, voice.py). Absent: an older server, unchanged.
        self.av.apply_settings(payload.get("av"))
        self.voice.apply_settings(payload.get("voice"))
        self._av_wanted = bool(payload.get("av_wanted"))
        self.looking.apply_settings(payload.get("looking"))
        # The house camera (camera.py): its settings ride the config only (the
        # URL is a secret); a reply carries the house's presence and a mark
        # that says the settings changed.
        self.house_camera.set_zone(payload.get("timezone"))
        self.house_camera.apply_settings(payload.get("camera"))
        self.house_camera.heard_reply(payload)
        # This screen's sound in other rooms (soundshare.py): the same shape.
        self.screen_sound.apply_settings(payload.get("screen_sound"))
        self.screen_sound.heard_reply(payload)
        # The house's time zone (housezone.py). Absent or null: an older
        # server, or a house that never chose one; the screen keeps its own.
        if payload.get("timezone"):
            try:
                self.zone.apply(payload["timezone"])
            except Exception as exc:  # noqa: BLE001 - never lose a sync over it
                log.warning("house_zone_failed", error=str(exc))
        # Whether to announce the server on this network (relay.py). Absent
        # means unchanged, as for the blocks above.
        found = payload.get("discovery")
        if isinstance(found, dict) and isinstance(found.get("relay"), bool):
            self._relay_wanted = found["relay"]
        # The backlight setting (backlight.py `MODES`) rides the screen block
        # of the config and of every reply. Absent: an older server, unchanged.
        if isinstance(payload.get("screen"), dict):
            self._set_backlight_mode(payload["screen"].get("backlight"))
        policy = ScreenPolicy.from_dict(payload.get("screen"))
        if policy != self.policy:
            log.info("policy_updated", panel=self.panel_id, policy=policy.to_dict())
            was = self._day_brightness
            self.policy = policy
            save_cached(policy, self.config.policy_cache)
            self._apply_ddc_power()
            if self._day_brightness != was:
                self._wear_day_level()
        # The scheduler's applied target rides the report reply the same way
        # dashboard_id does. Absent means unchanged, per the house rule above.
        target = payload.get("screen_target")
        if isinstance(target, str) and target:
            self._screen_target = target
        self._check_glass()

    def _update_offline(self, payload: dict) -> None:
        """Keep the offline page's data current: where the board is, and
        the alarms it must ring if the server goes away (offline.py)."""
        alarms = payload.get("alarms")
        try:
            self.offline.update(
                server_url=self.config.server_url,
                kiosk_path=self.kiosk_path,
                token=self.config.device_token,
                panel_id=self.panel_id,
                alarms=alarms if isinstance(alarms, dict) else None,
            )
        except Exception as exc:  # noqa: BLE001 - never lose a sync over it
            log.warning("offline_data_failed", error=str(exc))

    def _kiosk_unit_restarts(self) -> int | None:
        ask = getattr(self.kiosk, "unit_restarts", None)
        return ask() if callable(ask) else None

    def _kiosk_unit_exit(self) -> str | None:
        ask = getattr(self.kiosk, "unit_exit", None)
        how = ask() if callable(ask) else None
        fallback = self.compositor.active()
        if how and fallback and how == f"killed by {fallback.get('signal')}":
            # Kept with the restart in the screen's Activity: why this Pi's
            # kiosk is under cage now.
            how += " under labwc, so it now runs under cage,"
        return how

    def _restart_fields(self) -> dict:
        """`restarts` and `last_restart` for the report (restarts.py)."""
        try:
            self.restarts.refresh()
            return self.restarts.report()
        except Exception as exc:  # noqa: BLE001 - never lose a report over it
            log.warning("restart_report_failed", error=str(exc))
            return {}

    def _check_glass(self) -> None:
        """Hold the runtime's shown face against the served target.

        The desk sat on its near-black night face from 07:00 to a hand power
        cut: the ambient transition was queued to a page that never applied
        it, and nothing on either end compared intent with glass. The agent
        owns CDP, so it is the one party that can both see the divergence and
        end it — a reload lands the page back on the server's target.
        """
        shown = self.kiosk.last_probe.get("screensaver")
        target = self._screen_target
        if not target or not isinstance(shown, str):
            # Unprobeable is not divergent: a missing verdict must not spend
            # the episode's one reload on a page that may be fine.
            self._shown_misses = 0
            return
        if _shown_matches(target, shown):
            self._shown_misses = 0
            self._shown_reloaded = False
            return
        self._shown_misses += 1
        if self._shown_misses >= 2 and not self._shown_reloaded:
            # Once per divergence episode, mirroring the server's own resend
            # rule — a page that genuinely cannot comply is not hammered.
            log.warning(
                "glass_diverged",
                panel=self.panel_id,
                target=target,
                shown=shown,
                reloaded=self.kiosk.reload(),
            )
            self._shown_reloaded = True

    def _write_safe_flags(self) -> None:
        """Entering safe mode: conservative flags into the env file, no restart
        of our own — the reboot the watchdog is about to request applies them."""
        if not self.config.kiosk_env:
            return
        apply_flags(
            with_safe_flags(self._served_flags),
            env_path=self.config.kiosk_env,
            restart=lambda: True,
        )

    def leave_safe_mode(self) -> None:
        """An admin cleared safe mode: back to the served flags, applied by the
        kiosk's normal restart path."""
        self.ledger.leave()
        if self.config.kiosk_env and self._served_flags:
            apply_flags(
                self._served_flags, env_path=self.config.kiosk_env, restart=self.kiosk.restart
            )

    def report(self) -> None:
        touched, self._pending_touch = self._pending_touch, False
        self._last_reported_state = self._reported_state()
        reply = self.server.report(
            screen_state=self._last_reported_state,
            brightness=self.backlight.brightness_percent,
            mechanism=getattr(
                self.backlight, "reported_mechanism", self.backlight.mechanism.value
            ),
            # Whether this screen's monitor takes its brightness over the
            # cable (ddc.py `STATUSES`); None for a display with a backlight
            # of its own, one that is left alone, and while still looking.
            ddc=getattr(self.backlight, "ddc_status", None),
            # Each monitor that answers (0.7.27): which one, its status and
            # its power over the cable. None with none.
            ddc_monitors=getattr(self.backlight, "ddc_monitors", None),
            agent_version=__version__,
            touched=touched,
            display_recoveries=self._recovered_displays,
            # Whether a tap can still wake this panel.
            #
            # The kitchen touchscreen disconnected and did not come back, so the
            # panel slept on schedule with nothing left that could wake it —
            # tapping the glass produced no evdev event and no browser event
            # either. It had to be unplugged. A panel that can put itself into a
            # state only a power cut recovers from is worse than a panel that
            # never sleeps, so the server needs to know.
            touch_ok=self.touch_ok,
            # Whether software can actually power this display up and down.
            # The bedroom proved every rung dead (no X, cage without
            # wlr-output-power-management, vcgencmd unregistered on KMS, no
            # CEC listener) while the agent kept "sleeping" the panel — black
            # pixels over a lit backlight. The server deserves the truth.
            power_ok=self.backlight.power_ok,
            # A write to this display's backlight timed out, now or before
            # this start, so it is left alone (backlight.py `unanswered`,
            # #189): the admin says so, and that the power wants cutting once.
            # Not said of a backlight the admin chose to leave alone.
            backlight_unanswered=(
                self.backlight.unanswered and self._backlight_mode != backlight_module.LEAVE
            ),
            # The setting this agent works from (backlight.py `MODES`): the
            # admin says when its change has arrived.
            backlight_mode=self._backlight_mode,
            # Whether the browser is answering on the DevTools port at all.
            #
            # Every CDP-backed feature — navigate, reload, and the on-screen
            # keyboard reaching a field inside an embedded page — fails one
            # call at a time when this is false, each looking like its own
            # small bug. The bedroom panel ran for its whole life with a kiosk
            # launcher that had no `--remote-debugging-port`: nothing was
            # broken, nothing was logged above debug, and none of those
            # features had ever worked.
            cdp_ok=self.kiosk.is_alive(),
            # The glass check — the subject every field above misses. The desk
            # sat on the near-black night face all day while power_ok, cdp_ok
            # and screen_state were all honestly green: none of them measures
            # the page. page_painting is the kiosk probe's verdict on whether
            # the page's main thread is demonstrably advancing frames (None
            # means it could not be probed, never "broken"), and
            # screensaver_shown is the resting face the runtime itself says it
            # is showing, for the server to hold against the target it
            # believes it applied.
            page_painting=self.kiosk.last_probe.get("painting"),
            screensaver_shown=self.kiosk.last_probe.get("screensaver"),
            # The rest sentinel: with a resting face up, is the board under
            # it still animating? The probe counts what runs outside the
            # saver; the server warns once per episode when it is not zero.
            animating_at_rest=self._animating_at_rest(),
            safe_mode=self.ledger.safe,
            compositor_fallback=self.compositor.active() is not None,
            # A full card fails one write at a time (the kiosk's profile, the
            # journal, this agent's state) with nothing saying why; the server
            # says "disk full" for it (resilience drill 2026-11-30).
            disk_free_mb=disk_free_mb(),
            # Wi-Fi signal, temperature and uptime for the admin's Device
            # health page (#123): a few small kernel files, read each report.
            **self._vitals(),
            # Every restart this screen made on its own, as running totals
            # since install, and the last one with its reason (restarts.py):
            # the server warns when a total grows, so a wall that keeps
            # healing itself is seen before the day it does not.
            **self._restart_fields(),
            hardware=self._hardware_facts(),
            # Which way up the picture is, and whether it can be turned and
            # touch with it (display.py), for the admin's Rotation row.
            **self._display_fields(),
            # The browser is up, and something says it cannot be on the glass
            # (onscreen.py): the reason, in the `rotate_ok` / `rotate_why_not`
            # shape. Nothing is said while the browser is not answering.
            **self._screen_fields(),
            # Whether the touchscreen is telling the truth (touchhealth.py,
            # #222): touches nobody made, or positions off the screen.
            **self._touch_fields(),
            **self._touch_guard_fields(),
            **self._touchscreens_fields(),
            **self.software.report_fields(),
            # Its microphone, speaker and camera, and its voice satellite:
            # said when they change, not on every report (av.py, voice.py).
            **(av_fields := self._av_fields()),
            # Remote access (SSH): off, installing, on until when, or failed.
            **self._support_fields(),
        )
        if reply is None and av_fields:
            # The report that carried them was lost: they go again.
            self.av.not_heard()
            self.voice.not_heard()
            self.looking.not_heard()
            self.house_camera.not_heard()
            self.screen_sound.not_heard()
        if reply:
            self._apply_server_config(reply)
            self._software_after(reply)
            # The reply's browser_connected is deliberately not evidence any
            # more. It means "a websocket from this panel is attached", and
            # the socket outlives the page: a frozen renderer's network
            # process answers the transport's pings for days (the bedroom EGL
            # freeze; the desk black at noon with every signal green).
            # Page-aliveness now comes from the kiosk's own paint probe in
            # check(), which asks the page itself.
        elif touched:
            # The server never heard it — `ServerClient.report` returns None
            # on any failure. Clearing the flag before the call was a one-way
            # door: the touch was gone, the server's idle clock never learned
            # the panel was in use, and the panel was slept mid-use on
            # schedule. Restored, the throttle in `run` re-reports on the
            # very next tick rather than waiting out the poll interval.
            self._pending_touch = True
        self._check_revoked()

    def _vitals(self) -> dict:
        try:
            return vitals.report()
        except Exception as exc:  # noqa: BLE001 - never lose a report over it
            log.warning("vitals_report_failed", error=str(exc))
            return {}

    def _screen_fields(self) -> dict:
        try:
            if not self.kiosk.is_alive():
                # No browser to vouch for. Said only when the reason is
                # known: the kiosk keeps dying as it starts (#189), with how.
                loop = getattr(self.kiosk, "crash_loop", None)
                crashing = loop() if callable(loop) else None
                self.compositor.consider(crashing)
                if crashing:
                    return {"screen_shown": False, "screen_why_not": crashing[:64]}
                return {}
            self.compositor.note_working(backlight_module.wayland_compositor())
            reason = self.onscreen.check()
            if (
                reason is None
                and self.backlight.is_on
                and getattr(self.backlight, "state_unknown", False)
            ):
                # Meant to be lit, and the last write to the backlight
                # failed: sysfs reads "on" either way (#189), so the screen
                # is not vouched for until a write goes through.
                reason = BACKLIGHT_UNKNOWN
            return {"screen_shown": reason is None, "screen_why_not": reason}
        except Exception as exc:  # noqa: BLE001 - never lose a report over it
            log.warning("screen_report_failed", error=str(exc))
            return {}

    def _touch_fields(self) -> dict:
        """`touch_faults` and what goes with it, from the watchers that are on
        a real touchscreen right now. Nothing is said when there is none (no
        touchscreen, or one this user cannot read): not measured, not "fine"."""
        try:
            judged = [
                watcher.observer
                for watcher in self._watchers
                if watcher.connected and isinstance(watcher.observer, TouchHealth)
            ]
            if not judged:
                return {}
            faults = sorted({fault for health in judged for fault in health.faults})
            fields: dict = {"touch_faults": faults}
            bad = next((health for health in judged if health.faults), None)
            if bad is not None:
                name = device_name(bad.path) if bad.path else None
                if name:
                    fields["touch_device"] = name[:80]
                if bad.downs_per_second is not None:
                    fields["touch_downs_per_s"] = bad.downs_per_second
            if faults != self._touch_faults_said:
                self._touch_faults_said = faults
                log.warning("touch_faults", panel=self.panel_id, faults=faults, **{
                    key: value for key, value in fields.items() if key != "touch_faults"
                })
            return fields
        except Exception as exc:  # noqa: BLE001 - never lose a report over it
            log.warning("touch_report_failed", error=str(exc))
            return {}

    def _touchscreens_fields(self) -> dict:
        """`touchscreens`: each touchscreen the kernel lists, how it is
        connected, whether this agent listens to it, and whether the kiosk's
        guard keeps it away (the admin's Device page, #233). Empty is "none
        found"; absent is "could not look"."""
        try:
            watched = {
                node for watcher in self._watchers
                if watcher.connected and (node := watcher.node)
            }
            state = self.touch_guard.read() or {}
            why = {}
            for device in state.get("blocked") or []:
                if isinstance(device, dict) and isinstance(device.get("name"), str) \
                        and device.get("why") in ("stream", "off_screen", "crash_loop", "asked"):
                    why[device["name"]] = device["why"]
            return {"touchscreens": list_touchscreens(watched, why)}
        except Exception as exc:  # noqa: BLE001 - never lose a report over it
            log.warning("touchscreens_report_failed", error=str(exc))
            return {}

    def _touch_guard_fields(self) -> dict:
        """`touch_blocked` and its device: touch kept from the kiosk's window
        system before it started (touchguard.py, #189). Also where the agent
        does its half: "Ignore touch" left for the guard, and the browser
        restarted when the guard has to look again."""
        try:
            guard = self.touch_guard
            ignore = bool(self.policy.ignore_touch)
            guard.ask(ignore)
            state = guard.read()
            fields = guard.report_fields(state)
            blocked = fields.get("touch_blocked") or []
            if blocked != self._touch_blocked_said:
                self._touch_blocked_said = blocked
                if blocked:
                    log.warning(
                        "touch_blocked", panel=self.panel_id, why=blocked,
                        device=fields.get("touch_blocked_device"),
                        hint="kept from the kiosk's window system at its last start "
                        "(hadash-helper kiosk-guard): the screen is a display, a mouse "
                        "and a keyboard still work",
                    )
            self._touch_blocked = bool(blocked)
            restart = getattr(self.kiosk, "restart_browser_only", None)
            if not callable(restart):
                return fields
            if guard.wants_restart(ignore, state):
                log.warning("touch_guard_restart", panel=self.panel_id, why="ignore_touch", on=ignore)
                restart()
            elif guard.give_back_due(state, self._touch_quiet_seconds()) and guard.request_recheck():
                log.warning("touch_guard_restart", panel=self.panel_id, why="quiet",
                            hint="no touch fault for ten minutes: the kiosk starts again "
                            "and its guard listens to the touchscreen once more")
                restart()
            return fields
        except Exception as exc:  # noqa: BLE001 - never lose a report over it
            log.warning("touch_guard_report_failed", error=str(exc))
            return {}

    def _touch_quiet_seconds(self) -> float | None:
        """The shortest time any watched touchscreen has gone without a
        fault; None when none is being watched (nothing to vouch with)."""
        judged = [
            watcher.observer
            for watcher in self._watchers
            if watcher.connected and isinstance(watcher.observer, TouchHealth)
        ]
        if not judged or any(health.faults for health in judged):
            return None
        return min(health.quiet_seconds for health in judged)

    def _want_config(self) -> None:
        self._config_wanted = True
        self._kick.set()

    def _av_fields(self) -> dict:
        try:
            wanted, self._av_wanted = self._av_wanted, False
            return {**self.av.report_fields(wanted), **self.voice.report_fields(),
                    **self.looking.report_fields(), **self.house_camera.report_fields(),
                    **self.screen_sound.report_fields()}
        except Exception as exc:  # noqa: BLE001 - never lose a report over it
            log.warning("av_report_failed", error=str(exc))
            return {}

    def _support_fields(self) -> dict:
        try:
            return self.support.report_fields()
        except Exception as exc:  # noqa: BLE001 - never lose a report over it
            log.warning("support_report_failed", error=str(exc))
            return {}

    def _display_fields(self) -> dict:
        try:
            return self.rotation.report()
        except Exception as exc:  # noqa: BLE001 - never lose a report over it
            log.warning("display_report_failed", error=str(exc))
            return {}

    #: Refusals in a row before a pair-mode screen gives up its pairing: a
    #: server restoring a backup or restarting refuses for a moment, a revoked
    #: key for good. Five reports is a minute or two.
    REVOKED_AFTER = 5

    def _check_revoked(self) -> None:
        """A screen adopted by a code whose key the admin revoked (or deleted)
        drops its pairing and restarts, so it shows a code to be adopted
        again rather than knocking on the server forever."""
        refused = getattr(self.server, "rejected_streak", 0)
        if not self.config.pairing or refused < self.REVOKED_AFTER:
            return
        from hadash_agent.adopt import clear_paired

        if clear_paired(self.config.cache_dir):
            log.warning("pairing_revoked", panel=self.panel_id,
                        hint="the admin no longer knows this screen; showing a code again")
            self.stop()
    def _software_after(self, reply: dict) -> None:
        """Updates and the beacons the root helpers wait on (software.py)."""
        try:
            self.software.apply(reply, running=__version__, server=self.server.base_url)
            self.software.beacons(
                running=__version__,
                healthy=self.kiosk.is_alive() and self.kiosk.last_probe.get("painting") is not False,
                resting=self._last_reported_state in ("screensaver", "off"),
                idle_s=self._monotonic() - self._last_activity,
                restart_ok=bool(reply.get("restart_ok")),
            )
        except Exception:
            log.exception("software_beacons_failed")

    def _reported_state(self) -> str:
        """What the panel is doing, in the three states HA can act on.

        "screensaver" is distinct from "on": the backlight is lit but the
        dashboard is not showing, and an automation that treats those the same
        will wake a panel that was never asleep. The glass is the subject:
        once the probe has read the runtime's own data-saver attribute that
        answer wins over the agent's bookkeeping, which lags a face the page
        applied on its own (or failed to). Without a probe the applied target
        stands in — every page mode, not the two the old agent knew, or HA's
        screensaver switch reads OFF through the whole of an ambient rest.
        """
        if not self.backlight.is_on:
            return "off"
        shown = self.kiosk.last_probe.get("screensaver")
        if isinstance(shown, str):
            return "screensaver" if shown in PAGE_MODES else "on"
        return "screensaver" if self._applied in PAGE_MODES else "on"

    def _animating_at_rest(self) -> bool | None:
        """With a resting face up, whether the board beneath it still animates.

        None without a resting face or without a count — absent evidence is
        never a verdict, the same contract as page_painting.
        """
        probe = self.kiosk.last_probe
        shown = probe.get("screensaver")
        count = probe.get("animating")
        if not isinstance(shown, str) or shown not in PAGE_MODES:
            return None
        if not isinstance(count, (int, float)):
            return None
        return count > 0

    # --- directives --------------------------------------------------------

    def on_directive(self, directive: dict) -> None:
        kind = directive.get("type")
        if kind == "screen_power":
            if not directive.get("on"):
                self._set_override("off")
            elif self._applied in PAGE_MODES:
                # The scheduler's companion to every page face (rules/screen.py
                # sends screen_power on beside each screensaver directive, in
                # either order): the backlight must be lit for the face to
                # show, and that is all it means. Reading it as a person
                # waking the panel put the kitchen on AWAKE with a fresh idle
                # clock — reporting "on" while the wall rested — every rest.
                with self._lock:
                    if not self.backlight.is_on:
                        self.backlight.set_power(True)
            else:
                # A bare screen-on with nothing on the page — HA's switch at
                # 02:00, a presence wake — is a person-style override that
                # must survive the night schedule.
                self._set_override(AWAKE)
        elif kind == "screensaver":
            if directive.get("state") == "off":
                self._set_override(AWAKE)
            else:
                mode = directive.get("mode")
                self._set_override(mode if mode in PAGE_MODES else "black")
        elif kind == "brightness":
            percent = int(directive.get("percent", 100))
            # A level that follows the room comes with `ramp_ms`: walked to,
            # not jumped to (backlight.py `set_brightness`).
            try:
                ramp_ms = max(0, int(directive.get("ramp_ms") or 0))
            except (TypeError, ValueError):
                ramp_ms = 0
            if ramp_ms:
                self.backlight.set_brightness(percent, ramp_ms=ramp_ms)
            else:
                self.backlight.set_brightness(percent)
        elif kind == "navigate":
            url = self._absolute(directive.get("url", ""))
            # Logged with the outcome: the second kitchen dashboard was born
            # from a navigate nothing recorded, and a directive that steers the
            # glass should never be invisible in the journal. Token stripped,
            # same as kiosk_sent_home.
            ok = self.kiosk.navigate(url)
            log.info("directive_navigate", url=url.split("?")[0], ok=ok)
        elif kind == "reload":
            ok = self.kiosk.reload()
            log.info("directive_reload", ok=ok)
        elif kind == "restart_browser":
            # The admin's Restart on Device health (#123): the kiosk browser
            # stopped and started again, as the watchdog does for a hung one.
            ok = self.kiosk.restart()
            log.warning("directive_restart_browser", ok=ok)
        elif kind == "screenshot":
            # The admin asked to see the glass. Off the directive thread's
            # critical path is not needed: one capture is ~100 ms on a Pi 5.
            image = self.kiosk.screenshot()
            ok = bool(image) and self.server.upload_screenshot(image)
            log.info("directive_screenshot", ok=ok, size=len(image or b""))
        elif kind == "remote_tap":
            # The admin's finger, in CSS pixels of the page.
            try:
                x, y = float(directive.get("x")), float(directive.get("y"))
            except (TypeError, ValueError):
                log.warning("remote_tap_rejected", directive=str(directive)[:120])
            else:
                log.info("directive_remote_tap", x=round(x), y=round(y), ok=self.kiosk.tap(x, y))
        elif kind == "rotation":
            # The admin changed which way up the picture is: now, not at the
            # next report.
            log.info("directive_rotation", transform=directive.get("transform"),
                     outcome=self.rotation.set(directive.get("transform")))
        elif kind == "av_test":
            # The admin's microphone, speaker or camera test (av.py): on its
            # own thread, answered to the server when it is done.
            self.av.test(directive)
        elif kind == "av":
            # A changed choice of microphone, speaker or volume: now.
            self.av.apply_settings(directive.get("settings"))
        elif kind == "voice":
            self.voice.apply_settings(directive.get("settings"))
        elif kind == "voice_handback":
            # Realtime voice could not take this wake word (#241): Home
            # Assistant's pipeline does.
            self.voice.hand_back()
        elif kind == "voice_turn":
            # The page heard someone talk over Home Assistant's answer (#241).
            if directive.get("action") == "barge_in":
                self.voice.barge_in()
        elif kind == "looking":
            # Who's looking switched to or from this screen's camera: now.
            self.looking.apply_settings(directive.get("settings"))
        elif kind == "agent_config":
            # A setting that rides the config only changed (the house camera):
            # the config is read again on the loop.
            self._want_config()
        elif kind == "camera_presence":
            # Whether the house is empty, for a house camera in "only when
            # nobody is home" (camera.py).
            self.house_camera.presence(directive.get("house_empty"))
        elif kind == "camera_hold":
            # A call on this screen shows its camera: the page's browser has
            # the camera for that long, and the house camera gives it up.
            self.camera_hold.hold(directive.get("owner"), directive.get("seconds"))
        elif kind == "sound_setup":
            # The admin's "Set up sound on this screen": root installs the
            # sound server (hadash-helper `sound`), then the list is read again.
            asked = request_sound(self.software.run_dir, voice=False)
            log.info("directive_sound_setup", asked=asked)
            # How it goes rides the report (root's sound-result.json); a
            # screen with no helper to ask says that instead of nothing.
            said = getattr(self.av, "setup_asked", None)
            if said is not None:
                said(asked)
        elif kind == "device_report":
            # The admin's "Device report" (support.py): on its own thread,
            # posted to the server when it is done.
            self.support.report(directive)
        elif kind == "support_ssh":
            # Remote access on or off: passed to root, which checks the
            # server's signature itself (hadash-helper `ssh`).
            self.support.ssh(directive)
        elif kind == "leave_safe_mode":
            # An admin says the fault is fixed: back to the served flags.
            self.leave_safe_mode()
        elif kind == "screen_cycle":
            # The admin's "Restart screen": a hung monitor's power, cycled.
            # The port is the panel's admin setting; the agent's own config
            # ([screen] usb_port) is the fallback for an older server.
            port = directive.get("port") or self.config.screen_usb_port
            screen_cycle.request_cycle(str(port))
        elif kind == "kiosk_type":
            # FR-P-1: a keystroke from the panel's own on-screen keyboard,
            # bound for a text field the page cannot reach itself.
            self.keys.send(text=directive.get("text"), key=directive.get("key"))
        else:
            log.debug("unhandled_directive", type=kind)

    def _absolute(self, url: str) -> str:
        if url.startswith(("http://", "https://")):
            return url
        return f"{self.config.server_url}{url}" if url.startswith("/") else url

    def _set_override(self, target: str) -> None:
        with self._lock:
            now = self._clock()
            self._override = target
            # Scoped to the current day so an override cannot silently outlive
            # the night it was meant for — "on" at 2am should not keep the
            # bedroom lit tomorrow night too.
            self._override_day = now.strftime("%Y-%m-%d")
            # And to the phase it arrived in: an `off` from HA holds until the
            # day/night boundary, never the idle window (_override_expired).
            self._override_night = self.policy.is_night(now.time())
            # Reset for every override, server-originated ones included: HA's
            # screen-on at 02:00 relies on it, or the next tick sees idle past
            # the night timeout and takes the screen straight back.
            self._last_activity = self._monotonic()
            self._apply(target)
        self._kick.set()

    @property
    def touch_ok(self) -> bool:
        """Is at least one touch device actually open?

        False also covers "we found none to watch at boot", which is the same
        condition arrived at from the other direction.
        """
        return any(watcher.connected for watcher in self._watchers)

    # --- touch -------------------------------------------------------------

    def on_touch(self) -> None:
        """FR-P-2: wake locally first, tell the server after."""
        if self.policy.ignore_touch or self._touch_blocked:
            # This screen takes no touch (#222), or its touch is kept from
            # the kiosk (#189): a panel that sends touches nobody made must
            # not keep itself awake with them either.
            return
        self._pending_touch = True
        # Local before network: the <500ms budget is measured to the backlight,
        # and a server that is down must not sit in front of it.
        #
        # An override rather than a bare wake, because at 23:00 the schedule
        # says "off" and would win back on the next tick — a panel that lights
        # up for one second when you touch it is not a panel that woke.
        self._set_override(AWAKE)

    def _clear_override(self) -> None:
        self._override = None
        self._override_day = None
        self._override_night = None

    def start_touch_watchers(self) -> int:
        """Watch whatever can report a touch, and keep looking if it moves.

        Two lessons from the kitchen panel, both learned the same night:

        - The scan happened once, at startup. A USB touchscreen that enumerates
          late — a hub settling after boot is entirely normal — meant the agent
          picked the *fallback* set and watched an HDMI jack and a power button
          for the rest of its life. So each watcher can ask again when its
          device goes.
        - Only a device that advertises touch counts toward "a tap can wake
          this panel". The fallback set is right for *trying* to wake a panel
          and wrong for *promising* that one can be woken, and it was that
          promise which let the panel sleep with nothing to wake it.

        And a third from the desk panel: neither helps while the fallback
        device is quietly healthy. Its touchscreen's USB controller reset, the
        watcher fell back to the HDMI-CEC node, and when the touchscreen came
        back three minutes later nothing re-subscribed — a blocking read on a
        silent device never fails, so "ask again when its device goes" never
        triggered and the panel idled mid-use with no touch to reset the
        clock. Unpinned watchers therefore also look for capability devices on
        a timer, without waiting for an error that is never coming.
        """
        configured = list(self.config.touch_devices or [])
        paths = configured or find_touch_devices()

        def rescan() -> list[str]:
            return configured or find_touch_devices()

        real = set(find_touch_devices(allow_fallback=False))

        for path in paths:
            watcher = TouchWatcher(
                path,
                self.on_touch,
                rescan=rescan,
                # Strict on purpose, where `rescan` above is permissive: this
                # one runs on a timer against a device that may be perfectly
                # healthy, and the only move worth making without an error in
                # hand is fallback-to-touchscreen. A pinned path gets no timer
                # at all — somebody chose it, and second-guessing a by-id
                # symlink once a minute would fight the operator.
                rescan_capability=None
                if configured
                else (lambda: find_touch_devices(allow_fallback=False)),
                # A configured path is taken on trust: somebody pinned it on
                # purpose, and we have no better information than they did.
                is_touchscreen_path=(lambda _p: True)
                if configured
                else (lambda candidate: str(candidate) in real or str(candidate) in set(
                    find_touch_devices(allow_fallback=False)
                )),
                observer=TouchHealth(),
            )
            thread = threading.Thread(target=watcher.run, name=f"touch:{path}", daemon=True)
            self._watchers.append(watcher)
            self._threads.append(thread)
            thread.start()
        # From here the wake guard may speak, once the grace has passed.
        self._watching = True
        self._watching_since = self._monotonic()
        log.info(
            "touch_watchers_started",
            count=len(paths),
            can_wake=bool(configured or real),
        )
        return len(paths)

    # --- the decision ------------------------------------------------------

    def desired_state(self) -> str:
        now = self._clock()
        idle = self._monotonic() - self._last_activity
        scheduled = self.policy.desired_state(now=now, idle_seconds=idle)

        if self._override is not None and self._override_expired(now, idle):
            self._clear_override()
        if self._override is not None:
            target = self._override
        elif self._follows_server():
            # One scheduler, the server's (rules/screen.py). The local
            # schedule used to run beside it every tick and the two disagreed
            # at every edge — night start, idle timeout, presence — each
            # undoing the other's last write (healer review, 2026-10-27).
            target = self._screen_target
        else:
            target = scheduled
        return self._wake_guarded(target)

    def _follows_server(self) -> bool:
        """The server's target is ours while the server is answering.

        Offline — no target yet, or the last request failed — the cached
        policy decides, which is what the local schedule exists for.
        """
        return bool(self._screen_target) and self.server.unreachable_streak == 0

    def _wake_guarded(self, target: str) -> str:
        """Refuse to sleep a panel nothing can wake.

        The local half of the server's wake-health guard (rules/screen.py
        keeps a panel whose agent reports touch_ok=False awake): offline, the
        cached schedule used to sleep the kitchen on a dead touchscreen, and
        a panel that can only be recovered by a power cut is worse than one
        that never sleeps. Only "off" is refused — a page face stays wakeable
        by the server — and only once the watchers have had their grace to
        open a device. One line per episode; a device opening ends it.
        """
        if self.touch_ok or not self.policy.touch_wakes:
            # A display-only screen (a Frame) is never woken by a tap.
            self._sleep_refused = False
            return target
        if target != "off" or not self._watching:
            return target
        if self._monotonic() - self._watching_since < WAKE_GUARD_GRACE_SECONDS:
            return target
        if not self._sleep_refused:
            self._sleep_refused = True
            log.warning(
                "local_sleep_refused_unwakeable",
                panel=self.panel_id,
                target=target,
                hint="no touch device is open; a panel slept now could only "
                "be woken by a power cut — staying awake",
            )
        return AWAKE

    def _override_expired(self, now: datetime, idle: float) -> bool:
        """An override lasts until the person who caused it has gone.

        Two ways to decide that, and both are needed:

        - **Idle.** Whoever tapped the panel, or flipped the switch in Home
          Assistant, has stopped interacting. This is the normal exit: tap the
          bedroom panel at 23:00, read it, walk away, and it returns to the
          night schedule on its own — after the timeout that *applies at the
          time*, which at night is the short one. Reading `idle_seconds`
          directly here was how a tap at 23:29 kept the bedroom lit for the
          next fifteen minutes: the schedule had already worked out that a
          minute was enough, and the override was still counting in daylight.
        - **The day rolled over.** A belt-and-braces bound for a panel with no
          idle window configured, so "on" at 2am cannot silently keep the
          bedroom lit tomorrow night too.
        """
        if self._override_day != now.strftime("%Y-%m-%d"):
            return True
        if self._override == "off":
            # An HA screen-off holds until a person (on_touch replaces it with
            # AWAKE) or the day/night boundary — mirroring rules/screen.py,
            # which keeps a forced off until the phase flips. Expiring it on
            # idle undid every daytime "screen off" from HA after idle_seconds:
            # the schedule came back with its idle face, lit.
            return self.policy.is_night(now.time()) != self._override_night
        timeout = self.policy.idle_timeout(now)
        return timeout > 0 and idle >= timeout

    def _follow_sound_server(self) -> None:
        """The kiosk's sound server came up (at boot, or root just set sound
        up: hadash-helper `sound`): the device list is read again, and the
        browser is pointed at it, restarting when the screen next rests."""
        up = (AUDIO_RUNTIME / "pulse" / "native").exists()
        if up == self._sound_server:
            return
        self._sound_server = up
        if not up:
            return
        self.av.refresh()
        if self.config.kiosk_env:
            outcome = ensure_line(
                self.config.kiosk_env, "PULSE_SERVER", f"unix:{AUDIO_RUNTIME}/pulse/native"
            )
            if outcome == "written":
                self._restart_for_flags()

    def _restart_for_flags(self) -> bool:
        """The kiosk restart new browser flags need, at a moment nobody sees it.

        Flags now arrive on every report reply, not only at the agent's start,
        so a change on the server reaches a running panel within a minute. A
        restart there is a reboot on this fleet: done at once it would black
        out a wall somebody is using. At the agent's first sync (the panel has
        just booted) it happens straight away; otherwise it waits for the
        screen to rest — a screensaver face or the backlight off — and `tick`
        does it then. The env file is already written, so a reboot in between
        applies it anyway."""
        if self._reply_restart is not None:
            # New flags and a new time zone line in one reply (a screen just
            # adopted gets both): one restart. The browser comes back seconds
            # after it is stopped and reads the file then, so it has what
            # this reply wrote after asking as well. A second request spent
            # the young screen's one quick restart on the first and then
            # asked for a reboot (#231).
            return self._reply_restart
        restart = getattr(self.kiosk, "restart_for_flags", self.kiosk.restart)
        if not self._synced_once or self._resting():
            done = restart()
        else:
            if not self._flags_restart_pending:
                log.info("kiosk_flags_restart_deferred", panel=self.panel_id,
                         hint="restarts when the screen next rests")
            self._flags_restart_pending = True
            done = True
        if self._in_reply:
            self._reply_restart = done
        return done

    def _resting(self) -> bool:
        return self._applied in PAGE_MODES or not self.backlight.is_on

    def tick(self) -> None:
        # Before anything else, and unconditionally. X can re-arm its own
        # blanking at any time — a restarted session, a desktop screensaver
        # somebody enabled — and when it does there is no state change for the
        # agent to react to. The kitchen panel went black twice on exactly
        # that: the agent believed the screen was on, so it never transitioned,
        # so the assertion that runs on a transition never ran.
        self.backlight.disown_x_blanking()

        # A microphone or camera plugged in or pulled, and the voice
        # satellite held to its settings: two small reads when nothing changed.
        try:
            self._follow_sound_server()
            self.av.poll()
            self.voice.ensure()
        except Exception as exc:  # noqa: BLE001 - never lose a tick over it
            log.warning("av_tick_failed", error=str(exc))
        # The house camera held to its settings and the house's presence (two
        # small reads when nothing changed), and a config asked for again.
        try:
            if self._config_wanted:
                self._config_wanted = False
                self.sync()
            self.camera_hold.expire()
            self.house_camera.ensure()
            self.screen_sound.ensure()
        except Exception as exc:  # noqa: BLE001 - never lose a tick over it
            log.warning("house_camera_tick_failed", error=str(exc))
        # Remote access went on, off or past its deadline: said at once.
        self.support.poll()

        # New browser flags written while the wall was in use (`_restart_for_flags`).
        if self._flags_restart_pending and self._resting():
            self._flags_restart_pending = False
            log.warning("kiosk_flags_restart", panel=self.panel_id, reason="screen resting")
            getattr(self.kiosk, "restart_for_flags", self.kiosk.restart)()

        # Decide and apply under the lock: a directive landing on the
        # listener thread between the two interleaved its own _apply with
        # this one's hardware writes. Nothing slow is held — the observed_off
        # block, kiosk.check (captures wait up to 12 s) and discovery all
        # run outside it.
        with self._lock:
            target = self.desired_state()
            self._apply(target)
        self._follow_lit_level()

        # Which way up the picture is: read back every half minute, and at
        # once after a wake — a monitor that powered its input down can come
        # back as a new output, unturned.
        woke, self._woke = self._woke, False
        try:
            self.rotation.check(force=woke)
        except Exception as exc:  # noqa: BLE001 - the schedule must outlive it
            log.warning("display_check_failed", error=str(exc))

        # Then check what the display is *actually* doing, rather than what we
        # believe we told it. Three incidents on the kitchen panel all had the
        # same shape: the agent's bookkeeping said "on", the kernel said "Off",
        # and nothing in the agent could see the difference — so nothing acted
        # on it and the room was left with a dark panel that a tap could not
        # recover. Asserting harder was never going to close that; observing
        # is what closes it.
        if target != "off" and self.backlight.observed_off():
            if not self._display_stuck_off:
                log.warning(
                    "display_off_without_us",
                    panel=self.panel_id,
                    target=target,
                    hint="X or the driver powered the output down behind the agent",
                )
            # `set_power(True)` re-asserts X's blanking settings on the way up
            # and drives whatever mechanism this panel has. Called directly
            # rather than through `_apply`, which would see no change of target
            # and do nothing — the exact reason this went unnoticed. Attempted
            # on every tick even while stuck: a rung can start working when
            # the session is replaced, and the throttle is on the claim, not
            # the attempt.
            driven = self.backlight.set_power(True)
            if driven and not self.backlight.observed_off():
                # A recovery is only a recovery when the kernel's DRM state
                # agrees the output came back. Counting the attempt let the
                # desk panel report forty self-heals in 48 minutes while every
                # rung was dead under cage/KMS and the display never moved.
                self._recovered_displays += 1
                if self._display_stuck_off:
                    log.info("display_recovered", panel=self.panel_id)
                self._display_stuck_off = False
            elif not self._display_stuck_off:
                self._display_stuck_off = True
                log.warning(
                    "display_recovery_failed",
                    panel=self.panel_id,
                    mechanism=self.backlight.mechanism.value,
                    hint="no rung changed the kernel's DRM state; the display "
                    "is down and software cannot bring it back",
                )
        else:
            # Off because we asked, or verifiably on again: either way the
            # next unasked-for blackout is a new event and deserves its own
            # line.
            self._display_stuck_off = False

        # A browser that is up but *nowhere* — about:blank, an error page — is
        # brought onto the panel's own page, and *before* the watchdog judges
        # it. The installer boots to about:blank on purpose (the boot URL is the
        # server's to decide). This ran only once the watchdog had called the
        # page alive, and a blank page never paints, so it never was: a booted
        # desk sat blank while the watchdog restarted and then rebooted it,
        # every ten minutes, round the same loop (2026-11-02). A page sent home
        # gets the hang allowance afresh to load in.
        # Anywhere on the server is left alone — reassignments and reactive
        # switches move the page within `server_url`, and correcting those would
        # be fighting the house.
        # At most once a minute: a page still loading must not be replaced by
        # another one every tick.
        # With the server unreachable, "home" is Chromium's error page; the
        # offline page (offline.py) stands in until the server answers.
        homed = "not-yet"
        if time.monotonic() - self._homed_at >= HOME_EVERY_SECONDS:
            homed = ensure_kiosk_home(
                self.kiosk,
                server_url=self.config.server_url,
                kiosk_path=self.kiosk_path,
                token=self.config.device_token,
                offline_url=self.offline.url if self._offline_ready else None,
                server_down=self.server.unreachable_streak > 0,
            )
        if homed in ("sent-home", "sent-offline"):
            self._homed_at = time.monotonic()
            self.kiosk.give_page_time()
        if homed in ("sent-home", "sent-offline", "navigate-failed"):
            log.warning("kiosk_homed", outcome=homed, panel=self.panel_id)

        # The glass rung runs only while the agent itself means the screen
        # to be lit — its own bookkeeping, not the server's target, because
        # the two can diverge and the agent's hand is the one on the switch.
        outcome = self.kiosk.check(intent_on=self.backlight.is_on)
        if outcome not in ("alive", "waiting") and outcome != self._last_watchdog_outcome:
            # On the change, not per tick: a reboot deferred inside the
            # uptime floor is the same fact for sixty ticks.
            log.warning("kiosk_watchdog", outcome=outcome)
        self._last_watchdog_outcome = outcome


        # A server that has genuinely moved shows up here as a failure streak.
        # Discovery is deliberately conservative — it re-checks the current URL
        # first and returns None if it answers — so this cannot move a panel
        # off a healthy server no matter what mDNS announces. The kiosk is not
        # touched: once `server_url` moves, the browser is "nowhere" by the
        # homing check above, and the next tick brings it to the new address.
        if self.server.rejected_by_adopted:
            self._revert_adoption()
        elif self.server.unreachable_streak >= UNREACHABLE_BEFORE_DISCOVERY:
            self._try_discovery()
        self._keep_relay()

    def _keep_relay(self) -> None:
        """Announce the server here for screens that cannot hear it, while
        this one can vouch for where it is: the house wants it, the server
        has answered this screen's token since the agent started, and it is
        still answering. Lost or revoked, the announcement goes."""
        on = (
            self._relay_wanted
            and self._synced_once
            and not self._stop.is_set()
            and self.server.unreachable_streak < RELAY_LOST_AFTER
            and getattr(self.server, "rejected_streak", 0) == 0
            and not self.server.rejected_by_adopted
        )
        try:
            self.relay.want(self.server.base_url if on else None)
        except Exception as exc:  # noqa: BLE001 - a courtesy must not cost a tick
            log.warning("relay_tick_failed", error=str(exc))

    def _try_discovery(self) -> None:
        """Adopt a proven candidate — and only once it has authenticated us.

        Proving the shared secret says the host is *a* Homeframe server of this
        install; a successful, token-authenticated `sync()` says it is *this
        panel's*. The cache and `config.server_url` move only after the
        second, so the homing tick above never hands the browser its token
        URL for a host that has not accepted that token.
        """
        found = discover_server(
            current_url=self.server.base_url, secret=self.config.discovery_secret
        )
        if not found:
            return
        previous = self.server.base_url
        self.server.repoint(found)
        if not self.sync():
            self.server.repoint(previous)
            # A 401 from the candidate set the flag; it must not revert us
            # from an address we never adopted.
            self.server.rejected_by_adopted = False
            log.warning(
                "server_candidate_not_adopted",
                url=found,
                hint="proved the discovery secret but did not accept this "
                "panel's token",
            )
            return
        save_adopted(self.config.cache_dir, found)
        self.config.server_url = found
        log.warning("server_adopted", url=found, was=previous, panel=self.panel_id)

    def _revert_adoption(self) -> None:
        """An adopted host that rejects our token is not our server: go home."""
        rejected = self.server.base_url
        self.server.rejected_by_adopted = False
        self.server.repoint(self._home_url)
        self.config.server_url = self._home_url
        clear_adopted(self.config.cache_dir)
        log.warning(
            "server_adoption_reverted",
            was=rejected,
            url=self._home_url,
            panel=self.panel_id,
        )

    @property
    def _day_brightness(self) -> int:
        """What a lit screen wears outside `dim`: the policy's day level
        (#217; it was always 100), or its dimmer window's while that is open
        (a Frame's "Dimmer from/until"). From the policy itself, saved copy
        included, never read back from the backlight: read while dimmed, the
        night's level would be remembered as the day's."""
        return self.policy.lit_level(self._clock().time())

    def _follow_lit_level(self) -> None:
        """Every tick: the dimmer window opened or closed since the level
        was last written, so a lit screen gets the level for the hour now.
        The same for a day level that changed while the screen was dark or in
        its night. A screen with neither never differs here, and nothing is
        written: a level somebody set by hand stands."""
        if self._worn is None:
            # Nothing written yet (a start straight into a resting face):
            # only a screen that has a window is given its level unasked.
            if not (self.policy.dimmer_start and self.policy.dimmer_end):
                return
        elif self._worn == self._day_brightness:
            return
        self._wear_day_level()

    def _wear_day_level(self) -> None:
        """The day level changed in the policy: a screen wearing the old one
        gets the new one now, not at its next wake.

        Only a screen that is lit, outside its night and not dimmed. And not
        one whose level follows an entity: the server sends that level, and
        the day level is only what it wakes to before the next one arrives.
        """
        with self._lock:
            if self._applied is None or self._applied in ("off", "dim") or self._dimmed:
                return
            if self._screen_target == "dim" or self.policy.brightness_follows:
                return
            if not self.backlight.is_on or self.policy.is_night(self._clock().time()):
                return
            self._worn = self._day_brightness
            self.backlight.set_brightness(self._worn)
        log.info("day_brightness", panel=self.panel_id, percent=self._worn)

    def _apply(self, target: str) -> None:
        with self._lock:
            if target == self._applied:
                return
            if target != "off" and self._applied == "off":
                self._woke = True
            self._applied = target
            if target == AWAKE:
                self.backlight.set_power(True)
                self._worn = self._day_brightness
                self.backlight.set_brightness(self._worn)
                self._dimmed = False
            elif target == "off":
                self.backlight.set_power(False)
            elif target == "dim":
                # The dashboard stays exactly where it was; only the backlight
                # moves. That is the whole point — at 3am you want to see
                # whether the garage is open and press one thing, without the
                # panel lighting the room to tell you.
                self.backlight.set_power(True)
                self.backlight.set_brightness(self.policy.night_brightness)
                self._dimmed = True
            else:
                # Every PAGE_MODES target is a page state — the screen stays
                # lit and the runtime draws the face. Cutting the backlight
                # here would make the clock mode meaningless.
                self.backlight.set_power(True)
                if self._dimmed:
                    # Morning on a screen nobody touched: the night's `dim`
                    # ends in the resting face, not in AWAKE. With the server
                    # answering, its power-on directive at that edge put the
                    # day level back; from the saved policy alone (#217)
                    # nothing did, and the face sat at the night's few per
                    # cent until somebody tapped it.
                    self._worn = self._day_brightness
                    self.backlight.set_brightness(self._worn)
                    self._dimmed = False
            log.info("screen_target", target=target, panel=self.panel_id)

    # --- run ---------------------------------------------------------------

    def run(self) -> None:
        # Type=notify: READY immediately, before the first sync. sync() blocks
        # on an unreachable server for its full timeout, and a watchdog that
        # starts counting before the agent has said hello would kill a
        # healthy-but-offline agent at boot — precisely the panel that most
        # needs its cached policy to keep running.
        self._notify("READY=1")
        # A start in the same boot as a run that never stopped cleanly is a
        # restart of this agent (a crash, or systemd's watchdog), counted.
        self.restarts.agent_started(self._run_marker)
        self._run()
        # Only a run that returned is a clean stop: one that raised leaves
        # the marker, and systemd's restart of it is counted.
        RestartLedger.agent_stopped(self._run_marker)

    def _run(self) -> None:
        if not self.sync():
            log.warning(
                "starting_without_server",
                hint="using the cached policy; screen control will resume when "
                "the server is reachable",
            )
        self.start_touch_watchers()

        listener = threading.Thread(
            target=self.server.listen,
            args=(self.on_directive,),
            kwargs={"stop": self._stop},
            name="directives",
            daemon=True,
        )
        listener.start()
        self._threads.append(listener)

        last_report = 0.0
        while not self._stop.is_set():
            try:
                self.tick()
                # The tick keeps the idle timer honest every pass; the report
                # goes at poll_seconds. They used to be the same call every
                # pass, which meant poll_seconds above the 10s tick cap did
                # nothing — the file said 30, the wire carried 10. Now the
                # served value is the actual cadence. A touch still reaches
                # the server within one tick, because the throttle resets when
                # there is something to say.
                # Capped at 60s regardless of what was served: the report is
                # the server's only heartbeat from this panel, and its
                # staleness alarm counts in minutes — a served 600 would make
                # every healthy panel read as gone.
                if (
                    self._pending_touch
                    or self._reported_state() != self._last_reported_state
                    or self._monotonic() - last_report
                    >= min(max(5, self.poll_seconds), 60)
                ):
                    self.report()
                    last_report = self._monotonic()
            except Exception as exc:  # noqa: BLE001
                # The loop is the only thing keeping the schedule and the
                # watchdog alive; one bad pass must not end it.
                log.error("tick_failed", error=str(exc))
            # The pet, after the pass — never before it. A pass that wedges
            # (a subprocess stuck in D-state against a dead DRM ioctl, a
            # report parked in a half-open socket) stops the petting and
            # systemd's WatchdogSec kills and restarts the agent. A pass that
            # merely *failed* still completed — an offline panel must not be
            # watchdog-looped for having no server to talk to.
            self._notify("WATCHDOG=1")
            # A short wait so the idle timer has usable resolution, rather than
            # only re-evaluating once per report.
            # In slices, so a stop set directly (not through stop()) is still
            # seen within half a second, and a kick ends the wait at once.
            deadline = self._monotonic() + min(max(5, self.poll_seconds), 10)
            while not self._stop.is_set() and self._monotonic() < deadline:
                if self._kick.wait(0.5):
                    break
            self._kick.clear()

    def stop(self) -> None:
        self._stop.set()
        self._kick.set()
        self.relay.stop()
        for watcher in self._watchers:
            watcher.stop()
        self.voice.stop()
        self.looking.stop()
        self.camera_hold.release()
        self.house_camera.stop()
        self.screen_sound.stop()


def disk_free_mb(path: str = "/") -> float | None:
    """Free space on the root filesystem in MB; None when it cannot be read."""
    try:
        return round(shutil.disk_usage(path).free / (1024 * 1024), 1)
    except OSError:
        return None
