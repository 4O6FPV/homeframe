"""Kiosk browser control and watchdog — FR-P-4, FR-P-5.

"Kiosk watchdog MUST auto-recover a crashed/hung browser or dead WS. Kill
Chromium / sever WS; it relaunches/reconnects automatically."

Two separate failure modes, and conflating them is why watchdogs get a bad name:

- **Crashed** — the process is gone. systemd's `Restart=always` already handles
  this, and the agent must not fight it by also restarting the unit.
- **Hung** — the process is alive and systemd is satisfied, but the page is
  frozen, the WebSocket is dead, or Chromium is showing its sad-tab. Nothing
  below the agent can see this, which is the whole reason this module exists.

Liveness is probed over Chromium's DevTools endpoint, and *staleness* is what
triggers a restart: the panel itself reports a heartbeat, so a page that has
stopped reporting is hung even when the process looks healthy.
"""

from __future__ import annotations

import json
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

from hadash_agent.logging import get_logger
from hadash_agent.restarts import RestartLedger, unit_last_exit, unit_nrestarts
from hadash_agent.safemode import RecoveryLedger

log = get_logger(__name__)


#: Evaluated inside the page over DevTools. Reads the runtime's own
#: declaration of which resting face is up — screensaver.js writes the mode
#: to its mount's data-saver attribute, and no attribute means the dashboard
#: itself is showing — and counts the animations still running *outside* the
#: saver: the sentinel for the rest gate. A board animating under an opaque
#: resting face is the kitchen's 60 fps swapchain churn, and nothing else on
#: the wall can see it. The evaluate answering well-formed is the whole
#: verdict on the main thread: a frozen renderer cannot run even this. It
#: installs nothing — the previous version's requestAnimationFrame counter
#: kept the page's main thread waking at 60 Hz forever, for a number nothing
#: read any more (the delta was retired as a verdict the day it rebooted the
#: kitchen from a healthy black face).
_PROBE_EXPRESSION = (
    "(() => {"
    " const saver = document.querySelector('[data-saver]');"
    " let animating = null;"
    " try {"
    "   animating = document.getAnimations().filter(a =>"
    "     a.playState === 'running'"
    "     && !a.effect?.target?.closest?.('.hd-screensaver')"
    "   ).length;"
    " } catch (e) { animating = null; }"
    " return JSON.stringify({"
    "   ok: true,"
    "   screensaver: saver ? (saver.dataset.saver || null) : null,"
    "   animating"
    " });"
    "})()"
)


class KioskController:
    def __init__(
        self,
        *,
        cdp_port: int = 9222,
        service: str = "kiosk.service",
        user_service: bool = True,
        restart_strategy: str = "unit",
        runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
        opener: Callable[[str, float], bytes] | None = None,
        clock: Callable[[], float] = time.monotonic,
        evaluator: Callable[[str, str], str | None] | None = None,
        capturer: Callable[[str], bool] | None = None,
        navigator: Callable[[str, str], str | None] | None = None,
        uptime: Callable[[], float] | None = None,
        ledger: RecoveryLedger | None = None,
        on_safe_mode: Callable[[], None] | None = None,
        restarts: RestartLedger | None = None,
    ) -> None:
        self._port = cdp_port
        # The running restart totals (restarts.py): the watchdog's browser
        # restarts and reboots go in, with why, so the admin sees a screen
        # that keeps healing itself instead of one that merely looks fine.
        self._restarts = restarts
        # Why the watchdog is recovering right now, for that count's reason.
        self._recover_reason = ""
        #: The one local page the agent may show (offline.py), set by the
        #: service once the page is on disk. `navigate` refuses every
        #: non-http URL; this exact file is the only exception, and only
        #: through `show_local`.
        self.local_page: str | None = None
        # The on-disk count of watchdog reboots (safemode.py), and what to do
        # on entering safe mode (write the conservative flags before the
        # reboot that applies them). Both optional: a dev checkout has none.
        self._ledger = ledger
        # crash_loop(): the unit's restart count at the last look, and
        # whether the loop has been said in the log.
        self._loop_seen: int | None = None
        self._loop_logged = False
        self._on_safe_mode = on_safe_mode
        # Set while the watchdog itself is recovering, so only *its* reboots
        # are counted — a served flag change also ends in a reboot here.
        self._recovering = False
        self._service = service
        self._restart_strategy = restart_strategy
        # Their kiosk runs as a --user unit under the desktop session, which is
        # where a browser belongs: it needs the session's display and dbus. A
        # system unit restarting it would have no session to restart it into.
        self._user_service = user_service
        self._runner = runner
        self._opener = opener or _default_opener
        self._clock = clock
        self._last_alive = clock()
        self._uptime = uptime or _system_uptime
        self._evaluator = evaluator
        self._evaluator_resolved = evaluator is not None
        self._capturer = capturer
        # How a page is sent to a URL where it stands (`_cdp_navigate`): None
        # when it went, else why not. Resolved on first use, as the evaluator.
        self._navigator = navigator
        self._navigator_resolved = navigator is not None
        # A reboot request the uptime floor held back: its reason, whether
        # the watchdog (as against a flag change or a reload) asked for it,
        # and whether the deferral has been said in the log this episode.
        # Re-touched once when the floor passes; a watchdog's own request is
        # dropped instead if the page proves alive first.
        self._deferred: str | None = None
        self._flags_signals = 0
        self._deferred_by_watchdog = False
        self._deferral_logged = False
        #: What the last recovery request came to — "reboot-deferred" while
        #: one is held behind the floor, "reboot-requested" once touched.
        self.last_outcome: str | None = None
        # Recovery attempts since the page last proved itself alive. The
        # ladder reads it: past ESCALATE_AFTER, restarting the kiosk again is
        # known not to be the answer.
        self._failed_recoveries = 0
        #: The latest probe verdict, for the report. `available` False means
        #: the probe could not run (no page, no debugger URL, no
        #: websocket-client) — which must never be read as "not painting".
        self.last_probe: dict = {
            "available": False, "painting": None, "screensaver": None,
        }
        # The presentation rung's bookkeeping: ticks since the last capture
        # probe, and consecutive captures that never returned. Split from the
        # paint probe because they answer different questions — evaluate says
        # the *renderer* lives, a returned capture says the *glass* does.
        self._present_tick = 0
        self._present_misses = 0

    def apply_topology(
        self, *, service: str, user_service: bool, restart: str
    ) -> None:
        """Adopt the served recovery decision (#130), live.

        The server learned this panel's topology at install time; a change
        lands on the next config sync rather than the next reinstall. The
        file's values remain the offline fallback — this only ever runs on a
        reply that actually carried a kiosk block.
        """
        changed = (
            service != self._service
            or user_service != self._user_service
            or restart != self._restart_strategy
        )
        if not changed:
            return
        log.info(
            "kiosk_topology_updated",
            service=service,
            user_service=user_service,
            strategy=restart,
        )
        self._service = service
        self._user_service = user_service
        self._restart_strategy = restart

    def unit_restarts(self) -> int | None:
        """How many times systemd restarted the kiosk unit on its own this
        boot (restarts.py): a Chromium that crashed and was put back by
        `Restart=always`, which nothing else counts. None for the `signal`
        topology, which has no unit."""
        if self._restart_strategy == "signal":
            return None
        return unit_nrestarts(
            self._service, user_service=self._user_service, runner=self._runner
        )

    def unit_exit(self) -> str | None:
        """How the kiosk unit's main program (the compositor) last ended, when
        not cleanly: "killed by SIGSEGV" (restarts.unit_last_exit)."""
        if self._restart_strategy == "signal":
            return None
        return unit_last_exit(
            self._service, user_service=self._user_service, runner=self._runner
        )

    #: Restarts by systemd in this boot from which a kiosk that is still
    #: being restarted, and ends badly each time, is called a crash loop.
    CRASH_LOOP_RESTARTS = 3

    def crash_loop(self) -> str | None:
        """`kiosk-crashing:<how>` while the kiosk keeps dying and being
        started again, else None. Asked only while the browser is not
        answering.

        #189: labwc was killed by SIGSEGV within a second of every start, 39
        times in two minutes. Nothing the agent watched said so: there was no
        browser to probe, the watchdog leaves a missing browser to systemd,
        and the admin read "the screen isn't showing its board". Two looks
        are needed: the count has to have grown since the last one, so a
        kiosk that crashed three times this morning and runs now is not one.
        """
        restarts = self.unit_restarts()
        seen, self._loop_seen = self._loop_seen, restarts
        if restarts is None or seen is None:
            return None
        if restarts < self.CRASH_LOOP_RESTARTS or restarts <= seen:
            return None
        how = self.unit_exit()
        if not how:
            return None
        if not self._loop_logged:
            self._loop_logged = True
            log.error(
                "kiosk_crash_loop",
                service=self._service,
                restarts=restarts,
                how=how,
                hint="the kiosk's compositor dies as it starts and systemd keeps "
                "starting it: nothing is drawn, and the screen shows the text "
                "console. `sudo hadash-doctor` has the kiosk's last lines.",
            )
        return "kiosk-crashing:" + how.removeprefix("killed by ").replace(
            "exited with status ", "exit-"
        )

    # --- DevTools ---------------------------------------------------------

    def _targets(self, timeout: float = 2.0) -> list[dict] | None:
        try:
            body = self._opener(f"http://127.0.0.1:{self._port}/json/list", timeout)
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            log.debug("cdp_unreachable", error=str(exc))
            return None
        try:
            parsed = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return None
        return parsed if isinstance(parsed, list) else None

    def is_alive(self) -> bool:
        """Whether Chromium is answering at all.

        Deliberately does NOT refresh the staleness clock. `/json/list` is
        answered by the browser process, which outlives a frozen page by days
        — the bedroom's EGL freeze and the desk's black-at-noon both kept CDP
        answering the whole time. Only paint evidence (`probe_page`) or the
        panel's own report (`note_alive`) counts as the page being alive.
        """
        return bool(self._targets())

    def probe_page(self) -> dict:
        """Ask the page itself whether it is alive, and what it is showing.

        The evidence power_ok and cdp_ok cannot carry: a rAF counter delta
        proves the main thread is scheduling frames, and the runtime's own
        data-saver attribute says which resting face is up. Painting evidence
        refreshes the watchdog's staleness clock; a page that answers nothing
        while DevTools stays healthy is exactly the hang this exists to catch.
        """
        probe = self._probe_page()
        self.last_probe = probe
        if probe["painting"]:
            self._last_alive = self._clock()
        return probe

    def _probe_page(self) -> dict:
        unavailable = {"available": False, "painting": None, "screensaver": None}
        page = next(
            (t for t in (self._targets() or []) if t.get("type") == "page"), None
        )
        ws_url = (page or {}).get("webSocketDebuggerUrl")
        if not isinstance(ws_url, str) or not ws_url:
            return unavailable
        evaluate = self._resolve_evaluator()
        if evaluate is None:
            return unavailable
        raw = evaluate(ws_url, _PROBE_EXPRESSION)
        value = None
        if isinstance(raw, str):
            try:
                value = json.loads(raw)
            except json.JSONDecodeError:
                value = None
        if not isinstance(value, dict) or value.get("ok") is not True:
            # DevTools answered /json/list but the page could not run a
            # one-line evaluate: the frozen-renderer signature, not a probe
            # outage — report it as such. The bedroom's EGL freeze is exactly
            # this shape: /json/list answers for days while any evaluate hangs.
            return {"available": True, "painting": False, "screensaver": None}
        # The evaluate ran and answered well-formed: the main thread is alive
        # — Runtime.evaluate executes on it, and a wedged renderer hangs it
        # (that is the timeout branch above). That, and only that, is the
        # verdict: a static resting face (black, a settled ambient) produces
        # no frames on purpose, and judging by a frame delta rebooted the
        # kitchen from a healthy black face twice the first day it was live.
        saver = value.get("screensaver")
        animating = value.get("animating")
        return {
            "available": True,
            "painting": True,
            # No data-saver attribute means the dashboard itself is showing,
            # which the runtime's vocabulary calls awake.
            "screensaver": saver if isinstance(saver, str) else "awake",
            # Animations running outside the saver; None when the page could
            # not count them. The report turns it into animating_at_rest.
            "animating": (
                int(animating) if isinstance(animating, (int, float)) else None
            ),
        }

    def ask_page(self, expression: str) -> Any | None:
        """What the page that is up answers to `expression`, which must
        return a JSON string; None when no page answered one. For a question
        about the page itself (housezone.py: which time zone its clock is
        on), never for the watchdog: it changes no evidence of aliveness."""
        ws_url = self._page_socket()
        evaluate = self._resolve_evaluator()
        if ws_url is None or evaluate is None:
            return None
        raw = evaluate(ws_url, expression)
        if not isinstance(raw, str):
            return None
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return None

    def _resolve_evaluator(self) -> Callable[[str, str], str | None] | None:
        if not self._evaluator_resolved:
            self._evaluator_resolved = True
            try:
                import websocket  # type: ignore[import-untyped]  # noqa: F401
            except ImportError:
                # Same optional dependency as the directive socket: without it
                # the probe cannot run, and "cannot probe" must degrade to the
                # old CDP-answers behavior, never to restart-looping blind.
                self._evaluator = None
            else:
                port = self._port
                self._evaluator = lambda ws_url, expression: _cdp_evaluate(
                    ws_url, expression, origin=f"http://127.0.0.1:{port}"
                )
        return self._evaluator

    def current_url(self) -> str | None:
        targets = self._targets() or []
        for target in targets:
            if target.get("type") == "page" and isinstance(target.get("url"), str):
                return target["url"]
        return None

    def committed_url(self) -> str | None:
        """The document the page actually shows (`location.href`), which is not
        always the target's URL: DevTools lists a navigation that is still
        pending, and the desk came up from a reboot listed at /panel for good
        while its document stayed about:blank (resilience drill 2026-11-30).
        None when the page cannot be asked."""
        ws_url = self._page_socket()
        if ws_url is None:
            return None
        evaluate = self._resolve_evaluator()
        if evaluate is None:
            return None
        value = evaluate(ws_url, "location.href")
        return value if isinstance(value, str) and value else None

    def navigate(self, url: str) -> bool:
        """Point the kiosk at a new URL ('navigate/reload').

        Within one server the page that is up is sent there where it stands
        (`_open`): the board to another board, a reload, the code page to
        the board, the next pairing code. Chromium then keeps the old page
        on the glass until the new one has drawn, where a new tab can be a
        blank page for as long as the server takes to answer (#217).

        From anywhere else (a file: the Starting page, the offline page; the
        agent's own setup page; another server) it is a new tab, as it
        always was. Chromium holds the old picture only within one origin:
        sent in place from a file, a board that waits on its style sheet
        was white until the sheet came, where the new tab was not (measured
        in the Pi lab, tools/pilab/nav-check.sh).

        The new tab is also what is left when the page cannot be sent
        (nothing to send, no DevTools client, a renderer that does not
        answer). It is open-then-close, in that order:
        the new page is created first, then every page that was already open
        is retired. The close half is not tidiness — `/json/new` *creates
        a target*, it does not re-point one, and before the close existed every
        navigate left the previous dashboard fully alive behind the wall.
        Occluded pages under cage report themselves visible, so Chromium never
        throttles them: the kitchen was found running two complete dashboards,
        the hidden one decoding its own camera stream, at ~18% of a core for
        fifteen hours. Hidden is not stopped; closed is. Either way one page
        is left.
        """
        if not url.startswith(("http://", "https://")):
            # A file:// or javascript: URL arriving over MQTT would be a way to
            # turn a broker foothold into code running in the panel's session.
            # Logged without a query: the homing URL carries the panel token.
            log.warning("navigate_rejected", url=_bare(url))
            return False
        return self._open(url)

    def show_local(self) -> bool:
        """Put the agent's own offline page on the glass (offline.py).

        The one file:// URL the kiosk is ever sent to, and not one a caller
        can choose: it is the page the service registered in `local_page`,
        so a directive (which goes through `navigate`) still cannot reach
        any local file.
        """
        url = self.local_page
        if not url or not url.startswith("file:///"):
            return False
        return self._open(url)

    def _open(self, url: str) -> bool:
        """Put `url` on the glass and leave it the only page.

        The page that is up (the first DevTools lists, the one `current_url`
        reports) is navigated in place when `url` is on the server it is
        already on, and the pages behind it are closed. Otherwise, or if
        that cannot be done, `url` is opened in a new page and every page
        that was open is retired, the hung one included.
        """
        pages = [
            t
            for t in (self._targets() or [])
            if t.get("type") == "page" and isinstance(t.get("id"), str)
        ]
        stale = [t["id"] for t in pages]
        if pages:
            why_not = self._navigate_in_place(pages[0], url)
            if why_not is None:
                closed = sum(1 for target_id in stale[1:] if self._close_target(target_id))
                log.info("kiosk_navigated", url=_bare(url), closed=closed, how="in-place")
                return True
            # Never the URL: a DevTools error can quote it, token and all.
            log.info("kiosk_navigate_new_page", url=_bare(url), why=why_not)
        try:
            # PUT, and it is load-bearing: Chromium removed GET for /json/new in
            # M111 and answers it with an error ever since. This path had been
            # broken on every panel for as long as they have run a modern
            # browser, and nothing noticed because nothing ever called navigate —
            # the same shape as the missing --remote-debugging-port, found the
            # same way: the first real caller arrived and the wall went blank.
            # Quoted: urllib drops a `#fragment` from the request line, and
            # the setup page's token (and the code page's code) ride there.
            # Chromium unescapes the query of /json/new. `&` is quoted too:
            # left bare, the address was cut at the first one, and a page
            # with two parameters lost the second (seen in the Pi lab).
            target = urllib.parse.quote(url, safe=":/?=+,;@%")
            self._opener(f"http://127.0.0.1:{self._port}/json/new?{target}", 5.0, method="PUT")
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            # Token stripped, same as the success line below: a failure path
            # that logs the full homing URL puts the panel token in the
            # journal — security-7.
            log.error("navigate_failed", url=_bare(url), error=str(exc))
            return False
        closed = sum(1 for target_id in stale if self._close_target(target_id))
        log.info("kiosk_navigated", url=_bare(url), closed=closed, how="new-page")
        return True

    def _navigate_in_place(self, page: dict, url: str) -> str | None:
        """Send `page` to `url` where it stands: None when it went, else why
        it did not (and nothing was changed)."""
        if not _same_origin(page.get("url"), url):
            return "another-origin"
        ws_url = page.get("webSocketDebuggerUrl")
        if not isinstance(ws_url, str) or not ws_url:
            return "no-debugger-url"
        if not self._navigator_resolved:
            self._navigator_resolved = True
            try:
                import websocket  # type: ignore[import-untyped]  # noqa: F401
            except ImportError:
                self._navigator = None
            else:
                port = self._port
                self._navigator = lambda ws, to: _cdp_navigate(
                    ws, to, origin=f"http://127.0.0.1:{port}"
                )
        if self._navigator is None:
            return "no-devtools-client"
        try:
            return self._navigator(ws_url, url)
        except Exception as exc:  # noqa: BLE001 - the new page is the answer to any of it
            return f"error:{type(exc).__name__}"

    def _close_target(self, target_id: str) -> bool:
        try:
            self._opener(
                f"http://127.0.0.1:{self._port}/json/close/{target_id}", 5.0
            )
            return True
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            # The navigation already happened; a page that refused to close is
            # worth a line, not a failed directive.
            log.warning("kiosk_close_failed", target=target_id, error=str(exc))
            return False

    def prune_extra_pages(self, keep_url_prefix: str) -> int:
        """Close every page behind the one the wall is showing.

        The garbage collector for the leak `navigate` used to have: a kiosk
        that accumulated duplicate dashboards (or still carries its
        ``about:blank`` boot tab) sheds them here without a restart. The page
        `current_url()` reports — the first on the server — is the one kept,
        so the watchdog and this pruner agree about which page is *the* page.
        """
        targets = [t for t in (self._targets() or []) if t.get("type") == "page"]
        keeper_seen = False
        closed = 0
        for target in targets:
            url, target_id = target.get("url"), target.get("id")
            if not isinstance(target_id, str):
                continue
            if (
                not keeper_seen
                and isinstance(url, str)
                and url.startswith(keep_url_prefix)
            ):
                keeper_seen = True
                continue
            if self._close_target(target_id):
                closed += 1
        return closed

    def reload(self) -> bool:
        targets = self._targets() or []
        page = next((t for t in targets if t.get("type") == "page"), None)
        if not page or not page.get("id"):
            return self.restart()
        # Re-navigating to the same URL is a reload for our purposes and
        # needs no second code path: the page is loaded again where it
        # stands, or, when it does not answer, swapped for a new one.
        url = page.get("url")
        return self.navigate(url) if isinstance(url, str) else self.restart()

    # --- recovery ---------------------------------------------------------

    #: Recovery attempts after which the next rung is the host's recovery
    #: ladder rather than another kiosk restart. Two restarts that left the
    #: page dead mean the browser is not the thing that is broken — on this
    #: fleet that is the EGL wedge, whose only cure has ever been a reboot.
    #: On the own-mode fleet the first rung is already that reboot: systemctl
    #: refuses the unprivileged agent, and the request file it falls back to
    #: is hadash-kiosk-restart.service, which reboots the host.
    ESCALATE_AFTER = 2

    #: No reboot request below this uptime. Caps the ladder so a structurally
    #: broken kiosk (bad flags, bad URL) cannot reboot-loop the wall faster
    #: than once per ten minutes; hadash-kiosk-restart.service enforces the
    #: same floor with an ExecCondition, so the cap holds even against an
    #: agent that predates it.
    REBOOT_MIN_UPTIME_SECONDS = 600.0

    #: How many times per boot a young screen's browser alone is restarted for
    #: a changed env file (`restart_for_flags`). A screen just adopted has up
    #: to three changes in its first minute, none of them a server changing
    #: its mind: the flags its config serves, the sound server's line, and
    #: the flags for the hardware it names in its first report (#248).
    FLAGS_SIGNALS_PER_BOOT = 3

    def restart_for_flags(self) -> bool:
        """The restart new browser flags need (#204).

        On this fleet a kiosk restart asked of an unprivileged agent is a
        *reboot*, and a reboot is held below ten minutes of uptime (here and,
        as a floor of its own, in hadash-kiosk-restart.service), so a Pi that
        was only just set up kept the browser on the old flags until the
        ten-minute mark. A browser that young has nothing to lose: it is
        signaled instead, and the unit's Restart=always starts the compositor
        and browser again on the env file the agent has already written. That
        is a restart of the browser alone, and a few times per boot
        (`FLAGS_SIGNALS_PER_BOOT`): a server that keeps changing its flags
        falls back to the reboot rung and its floor, so it cannot loop the
        wall. It was once per boot, and a Pi just adopted asks more than
        once (#248): the second request was held as a reboot and the Pi
        restarted at the ten-minute mark, under whoever had just paired it.
        Past the floor, or when the signal finds no browser, nothing
        changes: the ordinary restart."""
        if (
            self._uptime() < self.REBOOT_MIN_UPTIME_SECONDS
            and self._flags_signals < self.FLAGS_SIGNALS_PER_BOOT
            and not self._user_service
            and self._restart_strategy != "signal"
        ):
            self._flags_signals += 1
            if self._restart_by_signal():
                return True
        return self.restart()

    def restart_browser_only(self) -> bool:
        """Stop the browser so systemd starts the kiosk again (compositor and
        browser), and with it the kiosk's guard (touchguard.py, #189). Never
        a reboot: False where a bare kiosk restart is not this screen's way
        (the reboot strategy, #130; a browser that is not a system unit)."""
        if self._restart_strategy != "unit" or self._user_service:
            return False
        return self._restart_by_signal()

    def restart(self) -> bool:
        if self._restart_strategy == "reboot":
            # Served for boards whose GPU wedges on a bare kiosk restart
            # (#130): skip the rung the fleet already proved futile.
            return self._request_reboot(reason="strategy")
        if self._failed_recoveries > self.ESCALATE_AFTER:
            return self._request_reboot(reason="kiosk-restart-ineffective")
        if self._restart_strategy == "signal":
            restarted = self._restart_by_signal()
            if restarted:
                self._count("kiosk")
            return restarted
        log.warning("kiosk_restart", service=self._service, strategy="unit")
        try:
            argv = ["systemctl"]
            if self._user_service:
                argv.append("--user")
            argv += ["restart", self._service]
            result = self._runner(
                argv,
                capture_output=True,
                timeout=30,
                check=False,
            )
            # A *system* unit from an unprivileged agent: plain systemctl says
            # "Interactive authentication required", and sudo is structurally
            # impossible here — the agent runs with NoNewPrivileges=true, which
            # refuses setuid at exec, so the sudoers grant only ever worked
            # from an interactive shell (measured on the desk: the same command
            # succeeded by hand and returned 1 from the agent). The mechanism
            # that fits the sandbox is a request file: touch something we own
            # and root's hadash-kiosk-restart.path does the restart. Async by
            # nature — the watchdog's next is_alive() pass is the confirmation.
            if getattr(result, "returncode", 0) != 0 and not self._user_service:
                # On this fleet the request file *is* a reboot, so it goes
                # through the reboot rung: the uptime floor, the
                # kiosk_reboot_requested line, and an honest False when the
                # floor defers it. The old direct fallback said "restarted"
                # for a request root's ExecCondition was silently refusing.
                return self._request_reboot(reason="unit-refused")
        except (OSError, subprocess.SubprocessError) as exc:
            log.error("kiosk_restart_failed", error=str(exc))
            return False
        if getattr(result, "returncode", 0) != 0:
            log.error("kiosk_restart_nonzero", returncode=result.returncode)
            return False
        self._last_alive = self._clock()
        self._count("kiosk")
        return True

    def _count(self, kind: str) -> None:
        """One more watchdog restart of `kind` in the running totals — only
        the watchdog's own: a restart for new flags or an admin's reload is
        not the screen healing itself."""
        if self._restarts is None or not self._recovering:
            return
        try:
            self._restarts.note(kind, self._recover_reason or "the page stopped answering")
        except Exception as exc:  # noqa: BLE001 - counting must never stop a recovery
            log.warning("restart_count_failed", kind=kind, error=str(exc))

    #: Where the restart request lands; hadash-kiosk-restart.path watches it.
    #: What the watcher's service *does* is the host's decision — on this
    #: fleet it is a full reboot (hadash-kiosk-restart.service: "a fresh GPU
    #: is the only restart these Pis honor"), which is why every refused
    #: unit restart above lands here rather than touching the file directly.
    RESTART_REQUEST = "/run/hadash/kiosk-restart"

    def _request_reboot(self, *, reason: str, deferred: bool = False) -> bool:
        """Ask the host's recovery ladder for a reboot, uptime-capped.

        Inside the floor the request is *deferred*, not dropped: it is held
        and re-touched once on the first tick past the floor. A served flag
        change that lands while the panel is young — the 04:30 reboot starts
        the kiosk on the old env, then the agent syncs and rewrites it —
        used to wait for the following night's reboot. Said once per
        episode in the log; the request itself is made once.
        """
        uptime = self._uptime()
        if uptime < self.REBOOT_MIN_UPTIME_SECONDS:
            self._deferred = reason
            self._deferred_by_watchdog = False
            self.last_outcome = "reboot-deferred"
            if not self._deferral_logged:
                self._deferral_logged = True
                log.warning(
                    "kiosk_reboot_deferred",
                    reason=reason,
                    uptime=int(uptime),
                    floor=int(self.REBOOT_MIN_UPTIME_SECONDS),
                )
            return False
        # The watchdog's own reboot: asked for now, or held behind the uptime
        # floor and re-touched now. The second kind used to go uncounted (the
        # re-touch is not made from inside a recovery): a page convicted a
        # few minutes after every boot (#189) rebooted its Pi each time the
        # floor passed, with the ledger never told, so safe mode and its
        # spacing never came and the loop had no end.
        by_watchdog = self._recovering or (deferred and self._deferred_by_watchdog)
        counted = by_watchdog and self._ledger is not None
        if counted and not self._ledger.may_reboot():
            # Safe mode spaces reboots out: a panel that wedges even with the
            # GPU path off is not helped by rebooting every ten minutes.
            self.last_outcome = "safe-mode-held"
            if not self._deferral_logged:
                self._deferral_logged = True
                log.warning("kiosk_reboot_held_safe_mode", reason=reason)
            return False
        if counted and self._ledger.note_reboot() and self._on_safe_mode is not None:
            # Entering safe mode: the conservative flags go into the env file
            # before the reboot that will start the browser on them.
            self._on_safe_mode()
        log.warning("kiosk_reboot_requested", reason=reason, after_deferral=deferred)
        # A restart the screen made; one for new flags is not.
        if self._request_restart():
            if by_watchdog and self._restarts is not None:
                try:
                    self._restarts.note(
                        "reboot", self._recover_reason or _REBOOT_REASONS.get(reason, reason)
                    )
                except Exception as exc:  # noqa: BLE001 - never stop a recovery
                    log.warning("restart_count_failed", kind="reboot", error=str(exc))
            self._deferred = None
            self._deferred_by_watchdog = False
            self._deferral_logged = False
            self.last_outcome = "reboot-requested"
            self._last_alive = self._clock()
            return True
        return False

    def _retouch_deferred(self) -> None:
        """Re-issue a floor-deferred reboot request once the floor has passed."""
        if self._deferred is None or self._uptime() < self.REBOOT_MIN_UPTIME_SECONDS:
            return
        reason, self._deferred = self._deferred, None
        self._request_reboot(reason=reason, deferred=True)

    def _recover(self, reason: str = "") -> str:
        """The watchdog's own restart, with a deferral named honestly."""
        self._failed_recoveries += 1
        if reason:
            self._recover_reason = reason
        self._recovering = True
        try:
            restarted = self.restart()
        finally:
            self._recovering = False
        if restarted:
            return "restarted"
        if self._deferred is not None:
            # The floor held it. It is re-touched when the floor passes —
            # unless the page comes back first, in which case the hang it was
            # for has cleared and the request is dropped (`_page_proved_alive`).
            self._deferred_by_watchdog = True
            return "reboot-deferred"
        return "restart-failed"

    def give_page_time(self) -> None:
        """A page was just sent somewhere: it gets the full hang allowance to
        load before the watchdog may call it hung."""
        self._last_alive = self._clock()

    def _page_proved_alive(self) -> None:
        self._last_alive = self._clock()
        self._failed_recoveries = 0
        self._recover_reason = ""
        self._deferral_logged = False
        if self._deferred is not None and self._deferred_by_watchdog:
            # A reboot at 600 s uptime for a hang that cleared on its own
            # would be this rung becoming the bug; a request made for a flag
            # change is kept — the page is alive on the old flags.
            self._deferred = None
            self._deferred_by_watchdog = False
            self.last_outcome = None

    def _request_restart(self) -> bool:
        try:
            from pathlib import Path

            path = Path(self.RESTART_REQUEST)
            if not path.parent.is_dir():
                # No watcher installed on this machine; nothing will hear us.
                return False
            path.touch()
            log.warning("kiosk_restart_requested", via=str(path))
            return True
        except OSError as exc:
            log.error("kiosk_restart_request_failed", error=str(exc))
            return False

    # Chromium's own name for itself varies by distribution, and the wrong one
    # matches nothing while looking like it worked. Ordered most specific first
    # so `chromium` never swallows a `chromium-browser` install.
    _BROWSER_NAMES = ("chromium-browser", "chromium", "google-chrome", "chrome")

    def _restart_by_signal(self) -> bool:
        """Kill the browser and let whatever supervises it start it again.

        The only recovery available when the browser is the X client: there is no
        unit to restart, and killing X to fix a hung page would take the display
        down with it. The supervisor here is a loop inside .xinitrc, which
        outlives the browser precisely so this works.

        `pkill --oldest` targets the parent rather than a renderer — the parent
        started first by construction, and killing it takes its children with it.
        """
        log.warning("kiosk_restart", strategy="signal")
        for name in self._BROWSER_NAMES:
            try:
                result = self._runner(
                    ["pkill", "--oldest", "--exact", name],
                    capture_output=True,
                    timeout=10,
                    check=False,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                log.error("kiosk_signal_failed", name=name, error=str(exc))
                return False
            # pkill exits 1 when nothing matched, which is not an error here —
            # it just means this distribution calls the browser something else.
            if getattr(result, "returncode", 1) == 0:
                log.info("kiosk_signalled", name=name)
                self._last_alive = self._clock()
                if self._restarts is not None and not self._recovering:
                    # Asked of us (new flags, the touch guard, an admin), not
                    # the watchdog healing: the unit starting the browser
                    # again is not it failing (restarts.py `expect_restart`).
                    try:
                        self._restarts.expect_restart("the browser was restarted on request")
                    except Exception as exc:  # noqa: BLE001 - never stop a restart over it
                        log.warning("restart_expect_failed", error=str(exc))
                return True
        log.error("kiosk_signal_no_match", tried=list(self._BROWSER_NAMES))
        return False

    #: How many watchdog ticks pass between capture probes while everything
    #: is healthy — ~100 s at the 10 s tick (service.py `run`). After a miss
    #: the next tick probes again; confirmation should not wait the period.
    PRESENT_PROBE_EVERY = 10
    #: Consecutive unanswered captures that convict the glass. One can be a
    #: probe outage; two, thirty seconds apart, on a page whose evaluate is
    #: answering, is the wedge.
    PRESENT_MISSES = 2

    def _glass_presents(self) -> bool | None:
        """Whether the compositor is demonstrably presenting frames.

        `Page.captureScreenshot` cannot complete without the browser producing
        a frame, which is exactly what a wedged compositor stops doing while
        `Runtime.evaluate` keeps answering — the kitchen ran a whole afternoon
        with a live DOM behind dark glass (2026-08-19), every evaluate under a
        second and every capture hanging forever. Returns None when the probe
        cannot run at all (no page, no websocket-client), which must never be
        read as "not presenting".
        """
        page = next(
            (t for t in (self._targets() or []) if t.get("type") == "page"), None
        )
        ws_url = (page or {}).get("webSocketDebuggerUrl")
        if not isinstance(ws_url, str) or not ws_url:
            return None
        if self._capturer is not None:
            return self._capturer(ws_url)
        if self._resolve_evaluator() is None:
            return None
        return _cdp_capture_returns(
            ws_url, origin=f"http://127.0.0.1:{self._port}"
        )

    def check(self, *, hung_after_seconds: float = 90.0, intent_on: bool = True) -> str:
        """One watchdog tick. Returns what it decided, for logging and tests.

        A *missing* browser is left alone: systemd owns process restarts and two
        supervisors racing to restart the same unit produces a boot loop that
        looks exactly like the crash it was meant to fix.

        A browser whose DevTools port answers is no longer taken at its word:
        the answer comes from the browser process, and the page it fronts can
        be frozen for days behind it. When the page can be probed, only paint
        evidence keeps the staleness clock fresh; when it cannot (no
        websocket-client, no debugger URL), CDP answering keeps the old
        meaning rather than restart-looping a panel we cannot see into.
        """
        self._retouch_deferred()
        answering = self.is_alive()
        if answering:
            probe = self.probe_page()
            if probe["painting"] or not probe["available"]:
                # The renderer answered — now, occasionally, make the glass
                # answer too. Only while the display is *meant* to be on: an
                # intentionally dark panel composites nothing on some stacks,
                # and rebooting the bedroom at 2am over its own sleep would be
                # this probe becoming the bug it exists to catch.
                if intent_on and probe["painting"]:
                    self._present_tick += 1
                    due = self._present_misses > 0 or (
                        self._present_tick >= self.PRESENT_PROBE_EVERY
                    )
                    if due:
                        self._present_tick = 0
                        presents = self._glass_presents()
                        self.last_probe["presenting"] = presents
                        if presents is False:
                            self._present_misses += 1
                            if self._present_misses >= self.PRESENT_MISSES:
                                log.error(
                                    "glass_not_presenting",
                                    misses=self._present_misses,
                                    hint="evaluate answers, captureScreenshot "
                                    "never returns — the compositor has "
                                    "stopped presenting (the EGL-wedge "
                                    "shape); recovering through the ladder",
                                )
                                self._present_misses = 0
                                return self._recover(
                                    "the screen stopped showing new frames "
                                    "(the page answered, the glass did not)"
                                )
                            return "glass-suspect"
                        if presents is True:
                            self._present_misses = 0
                else:
                    self._present_misses = 0
                self._page_proved_alive()
                return "alive"
        else:
            # No browser to probe: the last verdict is about a page that no
            # longer exists and must not ride along in the next report.
            self.last_probe = {
                "available": False, "painting": None, "screensaver": None,
            }
        idle = self._clock() - self._last_alive
        if idle < hung_after_seconds:
            # One missed probe during a page load is not a hang.
            return "waiting"
        return self._recover(
            f"the page stopped answering for {int(idle)} s"
            if answering
            else f"the browser stopped answering for {int(idle)} s"
        )

    # --- the admin's eyes and finger -------------------------------------

    def _page_socket(self) -> str | None:
        page = next((t for t in (self._targets() or []) if t.get("type") == "page"), None)
        ws_url = (page or {}).get("webSocketDebuggerUrl")
        if not isinstance(ws_url, str) or not ws_url or self._resolve_evaluator() is None:
            return None
        return ws_url

    def evaluate(self, expression: str) -> str | None:
        """Run a script on the page (the voice satellite's state, voice.py);
        its string result, or None when the page could not be asked."""
        evaluator = self._resolve_evaluator()
        ws_url = self._page_socket()
        if evaluator is None or not ws_url:
            return None
        return evaluator(ws_url, expression)

    def screenshot(self, *, quality: int = 70) -> bytes | None:
        """What the glass shows, as a JPEG, for the admin's remote view."""
        ws_url = self._page_socket()
        if ws_url is None:
            return None
        results = _cdp_calls(
            ws_url,
            [("Page.captureScreenshot", {"format": "jpeg", "quality": int(quality)})],
            origin=f"http://127.0.0.1:{self._port}",
        )
        data = (results or [{}])[0].get("data")
        if not isinstance(data, str):
            return None
        import base64

        try:
            return base64.b64decode(data)
        except ValueError:
            return None

    def tap(self, x: float, y: float) -> bool:
        """A finger at (x, y) in CSS pixels — the admin's remote control."""
        ws_url = self._page_socket()
        if ws_url is None:
            return False
        point = [{"x": float(x), "y": float(y)}]
        results = _cdp_calls(
            ws_url,
            [
                # A screen set to ignore touch (#222) lets this one through:
                # the page's guard (runtime/ignore-touch.js) reads the mark.
                ("Runtime.evaluate", {"expression": "window.__hfRemoteTap=performance.now()"}),
                ("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": point}),
                ("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []}),
            ],
            origin=f"http://127.0.0.1:{self._port}",
        )
        return results is not None

    def note_alive(self) -> None:
        """Called when the panel reports in, so a slow probe is not a hang."""
        self._last_alive = self._clock()


def _same_origin(here: Any, there: str) -> bool:
    """Whether two addresses are http(s) pages of one server: the moves for
    which Chromium keeps the old page drawn until the new one has drawn."""
    if not isinstance(here, str):
        return False
    try:
        a, b = urllib.parse.urlsplit(here), urllib.parse.urlsplit(there)
        return (
            a.scheme in ("http", "https")
            and a.scheme == b.scheme
            and bool(a.hostname)
            and a.hostname == b.hostname
            and a.port == b.port
        )
    except ValueError:
        return False


def _bare(url: str) -> str:
    """`url` as it may be logged: no query (the panel's token rides there)
    and no fragment (a pairing code, or the setup page's own token: the
    journal used to keep every code a screen showed, #252)."""
    return url.split("?")[0].split("#")[0]


def _cdp_evaluate(
    ws_url: str, expression: str, *, origin: str, timeout: float = 3.0
) -> str | None:
    """One Runtime.evaluate over the page's DevTools websocket.

    Returns the string value, or None when the page could not answer — which
    for a frozen renderer *is* the answer. The origin matters: Chromium
    refuses the DevTools socket unless it matches --remote-allow-origins,
    which the kiosk unit pins to exactly this local one.
    """
    import websocket  # type: ignore[import-untyped]  # caller checked importability

    sock = None
    try:
        sock = websocket.create_connection(ws_url, timeout=timeout, origin=origin)
        sock.send(
            json.dumps(
                {
                    "id": 1,
                    "method": "Runtime.evaluate",
                    "params": {"expression": expression, "returnByValue": True},
                }
            )
        )
        while True:
            reply = json.loads(sock.recv())
            if reply.get("id") == 1:
                value = (reply.get("result") or {}).get("result", {}).get("value")
                return value if isinstance(value, str) else None
    except Exception:  # noqa: BLE001 - any failure means "could not answer"
        return None
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass


#: How long the page has to answer a one-line script before it is taken for
#: hung, and how long DevTools has to say what became of the navigation.
NAVIGATE_ALIVE_SECONDS = 3.0
NAVIGATE_ANSWER_SECONDS = 2.0


def _cdp_navigate(
    ws_url: str,
    url: str,
    *,
    origin: str,
    alive_timeout: float = NAVIGATE_ALIVE_SECONDS,
    answer_timeout: float = NAVIGATE_ANSWER_SECONDS,
) -> str | None:
    """Send the page behind `ws_url` to `url` in place (`Page.navigate`).

    None when the navigation was started; otherwise a word for why not, and
    the caller opens a new page instead. Three things decide it:

    - The page must first answer a one-line script. The browser process
      takes `Page.navigate` for a renderer that is frozen or gone, and then
      nothing is drawn: a page that cannot say "1" is left to the new-page
      path, which starts a renderer of its own and closes this one.
    - DevTools answers `Page.navigate` once the server has, so on a slow
      link no answer inside `answer_timeout` is the ordinary case, not a
      failure: the navigation is on its way and the old page stays up
      meanwhile (the point of all this). A page that failed to load
      (`errorText`) is where a new page would have ended too.
    - An answer with no `loaderId` is a navigation inside the document: the
      same page with another `#fragment` (the code page's next code, the
      setup page's next token). A new page would have loaded it afresh, so
      it is loaded again.
    """
    import websocket  # type: ignore[import-untyped]  # caller checked importability

    sock = None
    try:
        sock = websocket.create_connection(ws_url, timeout=alive_timeout, origin=origin)
        timed_out = (getattr(websocket, "WebSocketTimeoutException", TimeoutError), TimeoutError)

        def call(call_id: int, method: str, params: dict, timeout: float) -> dict | None:
            """The reply to one call; None when none came in time."""
            sock.settimeout(timeout)
            sock.send(json.dumps({"id": call_id, "method": method, "params": params}))
            deadline = time.monotonic() + timeout
            while True:
                try:
                    reply = json.loads(sock.recv())
                except timed_out:
                    return None
                if isinstance(reply, dict) and reply.get("id") == call_id:
                    return reply
                left = deadline - time.monotonic()
                if left <= 0:
                    return None
                sock.settimeout(left)

        alive = call(1, "Runtime.evaluate", {"expression": "1", "returnByValue": True}, alive_timeout)
        if alive is None:
            return "page-silent"
        if ((alive.get("result") or {}).get("result") or {}).get("value") != 1:
            return "page-dead"
        went = call(2, "Page.navigate", {"url": url}, answer_timeout)
        if went is None:
            return None
        if "error" in went:
            return "navigate-refused"
        result = went.get("result") or {}
        if result.get("errorText"):
            log.warning("kiosk_navigation_error", url=_bare(url), error=str(result["errorText"])[:80])
        elif not result.get("loaderId"):
            # Once the page is at the new address: a reload sent before
            # that loads the old one again, and the move is lost.
            deadline = time.monotonic() + answer_timeout
            call_id = 3
            while time.monotonic() < deadline:
                at = call(call_id, "Runtime.evaluate", {"expression": "location.href", "returnByValue": True}, answer_timeout)
                call_id += 1
                if at is None or ((at.get("result") or {}).get("result") or {}).get("value") == url:
                    break
                time.sleep(0.1)
            call(call_id, "Page.reload", {}, answer_timeout)
        return None
    except Exception as exc:  # noqa: BLE001 - any failure means "open a new page"
        return f"devtools:{type(exc).__name__}"
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass


def _cdp_capture_returns(ws_url: str, *, origin: str, timeout: float = 12.0) -> bool:
    """Whether one Page.captureScreenshot completes within the timeout.

    The image is discarded — the probe's whole result is that a frame was
    produced. Requested as jpeg quality 10 so a healthy answer stays cheap on
    a Pi. A timeout is False; a transport failure is also False, because the
    caller only convicts on *consecutive* misses and a flapping socket on a
    healthy panel resets on the next success.
    """
    import websocket  # type: ignore[import-untyped]  # caller checked importability

    sock = None
    try:
        sock = websocket.create_connection(ws_url, timeout=timeout, origin=origin)
        sock.send(
            json.dumps(
                {
                    "id": 1,
                    "method": "Page.captureScreenshot",
                    "params": {"format": "jpeg", "quality": 10},
                }
            )
        )
        while True:
            reply = json.loads(sock.recv())
            if reply.get("id") == 1:
                return bool((reply.get("result") or {}).get("data"))
    except Exception:  # noqa: BLE001 - could not produce a frame in time
        return False
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass


def _cdp_calls(
    ws_url: str, calls: list[tuple[str, dict]], *, origin: str, timeout: float = 12.0
) -> list[dict] | None:
    """Several DevTools calls over one socket, in order; their results, or
    None if any failed. For the admin's screenshot and remote tap."""
    import websocket  # type: ignore[import-untyped]  # caller checked importability

    sock = None
    try:
        sock = websocket.create_connection(ws_url, timeout=timeout, origin=origin)
        results = []
        for index, (method, params) in enumerate(calls, start=1):
            sock.send(json.dumps({"id": index, "method": method, "params": params}))
            while True:
                reply = json.loads(sock.recv())
                if reply.get("id") == index:
                    if "error" in reply:
                        return None
                    results.append(reply.get("result") or {})
                    break
        return results
    except Exception:  # noqa: BLE001 - any failure means "could not do it"
        return None
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass


def _system_uptime() -> float:
    try:
        with open("/proc/uptime") as handle:
            return float(handle.read().split()[0])
    except (OSError, ValueError, IndexError):
        # Unreadable uptime must not veto recovery forever; the service-side
        # ExecCondition still holds the floor where it matters.
        return float("inf")


def _default_opener(url: str, timeout: float, method: str = "GET") -> bytes:
    # Every caller builds this from the literal http://127.0.0.1:<port> prefix,
    # and navigate() rejects a non-http target before it reaches here, so the
    # scheme is never attacker-controlled.
    request = urllib.request.Request(url, method=method)
    with urllib.request.urlopen(request, timeout=timeout) as response:  # nosec B310
        return response.read()


def ensure_kiosk_home(
    kiosk: KioskController,
    *,
    server_url: str,
    kiosk_path: str | None,
    token: str | None,
    offline_url: str | None = None,
    server_down: bool = False,
) -> str:
    """Put a browser that is nowhere onto the panel's own page.

    The installer boots the kiosk to ``about:blank`` on purpose — the boot URL is
    the server's to decide, not the device's (ENDPOINT-CONTRACT.md). But the half
    that *acted* on that decision was never written: the agent stored the served
    ``kiosk_path`` and read it nowhere, and the server's ``navigate`` directive has
    no callers. So a panel that rebooted sat on a blank screen until somebody
    intervened — the bedroom was one power blip away from exactly that, and the
    desk's launcher was hand-patched around it.

    The rule is deliberately narrow: a browser anywhere on *our* server is left
    alone. Reassignments, reactive switches and admin-driven navigation all move
    the page within ``server_url``, and an agent that "corrects" those is an agent
    fighting the house. Only a page that is somewhere else entirely — blank, an
    error page, a chrome:// screen — is brought home.

    With the server unreachable (`server_down`) "home" is somewhere the
    browser cannot get to: sent there, Chromium shows its own error page, and
    the wall reads as broken for as long as the server is down — at a cold
    boot with the server off, that was the whole morning. So a browser that
    is nowhere, or on Chromium's error page for our server, is given the
    agent's offline page instead (`offline_url`, offline.py): a clock, the
    next alarm (rung there if it comes), and a probe that puts the board back
    on its own the moment the server answers. The offline page itself counts
    as "not home yet", exactly like about:blank: once the server answers, the
    next pass sends the browser home if the page has not already gone.

    Returns what it decided, for logging and for the tests.
    """
    if not token or not server_url:
        return "unconfigured"
    show_local = getattr(kiosk, "show_local", None)
    can_go_offline = bool(offline_url) and callable(show_local)
    if not kiosk_path and not (server_down and can_go_offline):
        return "unconfigured"

    current = kiosk.current_url()
    if current is None:
        # No browser to steer. The watchdog owns that condition; navigating a
        # browser that is not there just logs an error a minute.
        return "no-browser"
    if _on_code_page(current, server_url):
        # The pairing code's page (adopt.py) is the server's own, so it used
        # to pass for "home": a Pi adopted from the admin kept its code on the
        # screen until something restarted its browser (#189: the only thing
        # that tried was a restart for new flags, which a young Pi defers).
        # This runs only with a token, which is to say after the adoption:
        # the code has done its work, and the page is nowhere, like a blank
        # one. The board is opened over DevTools; nothing restarts.
        log.info("kiosk_code_page_done")
        current = "about:blank"
    if server_down and can_go_offline and current.startswith(server_url):
        # Listed on our server, but with the server down that is very likely
        # Chromium's error page for it (the target keeps the URL it failed
        # to load; the document is chrome-error://).
        committed = _committed(kiosk)
        if committed is not None and committed.startswith(ERROR_PAGE_PREFIXES):
            current = committed
    if server_down and can_go_offline and offline_url and current.startswith(offline_url):
        # Already showing the offline page; it comes home by itself. Unless
        # the page never loaded (the boot URL named it before this agent had
        # written it, say): then it is shown again.
        committed = _committed(kiosk)
        if committed is None or not committed.startswith(ERROR_PAGE_PREFIXES):
            return "offline"
    elif current.startswith(server_url) and _stuck_on_the_way(kiosk, server_url):
        # Listed as home, but the document never left about:blank: the boot
        # URL's navigation never committed. Nothing else notices (the target
        # URL looks right) and the glass is a blank page until the watchdog
        # reboots, which on a cold board can loop. Sent again, it loads.
        log.warning("kiosk_navigation_stuck", listed=current.split("?")[0])
        current = "about:blank"
    if current.startswith(server_url):
        # Home, but possibly not *alone*: a browser that lived through the
        # tab-leaking navigate (or still carries its about:blank boot tab)
        # sheds the extras here, on the ordinary tick, without a restart.
        closed = kiosk.prune_extra_pages(server_url)
        if closed:
            log.info("kiosk_pruned_stray_pages", closed=closed)
        return "home"

    if server_down and can_go_offline:
        log.info("kiosk_sent_offline", was=current.split("?")[0])
        return "sent-offline" if show_local() else "navigate-failed"
    if not kiosk_path:
        return "unconfigured"
    destination = f"{server_url}{kiosk_path}?token={token}"
    # The URL is logged without its token: `navigate` logs the target, so the
    # controller is handed the real thing and the decision is logged here bare.
    log.info("kiosk_sent_home", was=current.split("?")[0])
    return "sent-home" if kiosk.navigate(destination) else "navigate-failed"


#: The ladder's reboot reasons in words, for `last_restart` when no
#: watchdog verdict came with it.
_REBOOT_REASONS = {
    "strategy": "the page stopped answering; this screen restarts by rebooting",
    "kiosk-restart-ineffective": "restarting the browser did not bring the page back",
    "unit-refused": "the browser could not be restarted on its own",
}


#: The server's page that draws a pairing code (adopt.code_url).
CODE_PAGE_PATH = "/agent/code"


def _on_code_page(current: str, server_url: str) -> bool:
    base = server_url.rstrip("/")
    if not current.startswith(base + "/"):
        return False
    path = current[len(base):].split("#", 1)[0].split("?", 1)[0]
    return path.rstrip("/") == CODE_PAGE_PATH


#: Where Chromium puts a page it could not load.
ERROR_PAGE_PREFIXES = ("chrome-error://", "chrome://network-error")


def _committed(kiosk: Any) -> str | None:
    committed_url = getattr(kiosk, "committed_url", None)
    value = committed_url() if callable(committed_url) else None
    return value if isinstance(value, str) else None


#: How long a listed-but-uncommitted navigation may last before it is sent
#: again: a slow server's first load commits well inside this.
STUCK_NAVIGATION_SECONDS = 30.0


def _stuck_on_the_way(kiosk: Any, server_url: str) -> bool:
    """Whether the page is listed on our server while its document is not."""
    committed_url = getattr(kiosk, "committed_url", None)
    committed = committed_url() if callable(committed_url) else None
    clock = getattr(kiosk, "_clock", time.monotonic)
    if committed is None or committed.startswith(server_url):
        kiosk._stuck_since = None
        return False
    since = getattr(kiosk, "_stuck_since", None)
    if since is None:
        kiosk._stuck_since = clock()
        return False
    if clock() - since < STUCK_NAVIGATION_SECONDS:
        return False
    kiosk._stuck_since = None
    return True
