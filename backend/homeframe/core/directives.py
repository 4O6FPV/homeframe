"""Directive bus — FR-R-1/2/5, FR-P-6.

§6½ puts rule evaluation on the backend and has it push *directives* to panels:
"the panel just executes ('switch to dashboard X', 'show popup Y', 'wake')".
This is the transport for that — an in-process pub/sub keyed by panel id, which
connected panel sockets subscribe to.

Two properties matter more than the plumbing:

- **A directive is never required to be delivered.** A panel that is offline
  simply does not get it, and the system stays consistent because the panel
  re-reads its assignment on reconnect. Queueing directives for offline panels
  would mean a panel waking at 3am to a stale motion popup from yesterday.
- **Dismissal is always possible.** FR-R-5 requires that an overlay can never
  trap a panel. The bus therefore carries no directive that disables input, and
  every popup directive carries an explicit dismissal contract.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from homeframe.core.logging import get_logger

log = get_logger(__name__)

Directive = dict[str, Any]
Subscriber = Callable[[Directive], None]

# Directives that must run exactly once per panel, with who runs them, in order
# of preference. Everything else goes to every socket under the panel.
#
# A reload went to both the page and the Pi agent: the page reloaded itself,
# and the agent reloaded the kiosk under it a moment later — two reloads, the
# second landing on a page mid-boot (healer review, 2026-10-27). The page is
# the better executor when it is there (it waits until nobody is using the
# panel); the agent, or the Fully bridge standing in for one, covers a page
# that is wedged or gone.
# Directives worth a line in a panel's history: the ones that change what the
# screen does. Alerts, toasts and HA status go to every panel and are noise here.
OBSERVED = frozenset({
    "reload", "screensaver", "screen_power", "brightness", "switch_dashboard",
    "switch_page", "reassign", "navigate", "presence_reroute", "popup_widget",
    "leave_safe_mode", "greet", "photo", "rotation", "page_rotation",
})

SINGLE_EXECUTOR: dict[str, tuple[str, ...]] = {
    "reload": ("browser", "agent"),
    # "Read your config again" (the tablet's camera stream changed): the
    # agent's business; a page has no config to read.
    "agent_config": ("agent",),
    # "Which screen is this?" (api/panels.py identify): the page draws the card.
    "identify": ("browser",),
    # Which way up (models/rotation.py): the Pi's agent turns the display, and
    # the page turns itself only where nothing else can.
    "rotation": ("agent",),
    "page_rotation": ("browser",),
    # A message's chime (messages/chime.py): the page plays it, never twice.
    "message_chime": ("browser",),
    # The tablet's music dips under that chime (#85): the app's business.
    "speaker_duck": ("agent",),
    # A wall's camera kept for its page while a call shows it (#242,
    # intercom/calls.py): the agent's business, the house camera stands down.
    "camera_hold": ("agent",),
}


class DirectiveBus:
    def __init__(self) -> None:
        # panel_id → subscribers. A panel may briefly have two during a
        # reconnect, so this is a list rather than a single slot.
        self._subscribers: dict[str, list[Subscriber]] = {}
        # Parallel to `_subscribers`: what each handler is. See `subscribe`.
        self._kinds: dict[str, list[str]] = {}
        # Parallel again: the dashboard each socket declared at connect. See
        # `showing` for why the bus carries this rather than anyone inferring it.
        self._boards: dict[str, list[str | None]] = {}
        # Told of every directive that changes what a screen does, with how
        # many sockets took it — the per-panel event history (core/panel_events).
        self.observer: Callable[[str, Directive, int], None] | None = None

    def subscribe(
        self,
        panel_id: str,
        handler: Subscriber,
        *,
        kind: str = "agent",
        dashboard_id: str | None = None,
    ) -> Callable[[], None]:
        """Register for this panel's directives.

        `kind` distinguishes the Pi *agent* from the *browser*, which both
        subscribe here. They fail independently and the difference matters: the
        kitchen panel spent hours with a healthy agent — heartbeating,
        reporting, obeying screen commands — while its browser pointed at an
        address that had moved, painting cached state behind a small
        "Reconnecting…" pill. Cameras read "not found", the forecast was empty,
        history said "no recorded history", and every one of those looked like
        a separate integration fault.

        Nothing could see it, because a browser that never connects leaves no
        socket to miss. Recording which kind is present is what makes
        "the agent is fine and the screen is not" a thing the server can say.

        `dashboard_id` is what the socket is showing, from the socket itself.
        A browser subscribes for exactly the lifetime of one loaded board, so
        the registration is the one record that cannot drift from the screen.
        """
        self._subscribers.setdefault(panel_id, []).append(handler)
        self._kinds.setdefault(panel_id, []).append(kind)
        self._boards.setdefault(panel_id, []).append(dashboard_id)

        def unsubscribe() -> None:
            handlers = self._subscribers.get(panel_id)
            if not handlers:
                return
            if handler in handlers:
                index = handlers.index(handler)
                handlers.remove(handler)
                kinds = self._kinds.get(panel_id) or []
                if index < len(kinds):
                    kinds.pop(index)
                boards = self._boards.get(panel_id) or []
                if index < len(boards):
                    boards.pop(index)
            if not handlers:
                self._subscribers.pop(panel_id, None)
                self._kinds.pop(panel_id, None)
                self._boards.pop(panel_id, None)

        return unsubscribe

    @property
    def connected_panels(self) -> set[str]:
        return set(self._subscribers)

    def has_browser(self, panel_id: str) -> bool:
        """Whether a *browser* is attached, as against only the agent."""
        return "browser" in (self._kinds.get(panel_id) or [])

    def has_agent(self, panel_id: str) -> bool:
        """Whether an *agent* is attached — the thing a `screen_power` needs.

        `send()` counts every subscriber, so "delivered 1" can mean the
        browser heard a backlight command the agent never will. The Fully
        bridge subscribes as this kind on the tablet's behalf, so a tablet
        answers yes for as long as the bridge holds its registration.
        """
        return "agent" in (self._kinds.get(panel_id) or [])

    def is_connected(self, panel_id: str) -> bool:
        return bool(self._subscribers.get(panel_id))

    def showing(self, panel_id: str) -> set[str]:
        """The boards the live sockets under this key declared at connect.

        From the subscription, not from serve-time bookkeeping: a record of
        "what we last pushed" assumes its own pushes landed, and a directive
        aimed on that assumption navigates a phone on the strength of a guess.
        Empty when nothing under this key said what it is showing (an agent
        subscription, or no socket at all).
        """
        return {board for board in (self._boards.get(panel_id) or []) if board}

    # --- sending -----------------------------------------------------------

    def send(self, panel_id: str, directive: Directive) -> int:
        """Deliver to one panel. Returns how many sockets received it."""
        handlers = list(self._subscribers.get(panel_id) or [])
        preference = SINGLE_EXECUTOR.get(str(directive.get("type")))
        if preference:
            kinds = self._kinds.get(panel_id) or []
            for kind in preference:
                chosen = [h for h, k in zip(handlers, kinds, strict=False) if k == kind]
                if chosen:
                    handlers = chosen
                    break
        delivered = 0
        for handler in handlers:
            try:
                handler(directive)
                delivered += 1
            except Exception:  # noqa: BLE001 - one bad socket must not stop the rest
                log.exception("directive_delivery_failed", panel_id=panel_id)
        if self.observer is not None and directive.get("type") in OBSERVED:
            try:
                self.observer(panel_id, directive, delivered)
            except Exception:  # noqa: BLE001 - history must never block a directive
                log.exception("directive_observer_failed", panel_id=panel_id)
        return delivered

    def broadcast(self, panel_ids: list[str], directive: Directive) -> int:
        return sum(self.send(panel_id, directive) for panel_id in panel_ids)

    def send_all(self, directive: Directive) -> int:
        return sum(self.send(panel_id, directive) for panel_id in list(self._subscribers))

    # --- typed helpers -----------------------------------------------------

    def volume(self, panel_id: str, percent: int | None, *, levels: dict | None = None) -> int:
        """A tablet's media stream (the Homeframe app); a Pi has none to set.
        `levels` (models/panel.py `TabletVolume`) ride along for an app that
        sets each kind of sound; an older one follows `percent` alone, and
        ignores a directive without one."""
        directive: dict = {"type": "volume"}
        if percent is not None:
            directive["percent"] = max(0, min(100, int(percent)))
        if levels is not None:
            directive["levels"] = levels
        return self.send(panel_id, directive)

    def reassign(self, panel_id: str, dashboard_id: str | None) -> int:
        """FR-P-6: a reassignment reaches the panel without it polling."""
        return self.send(
            panel_id, {"type": "reassign", "dashboard_id": dashboard_id}
        )

    def switch_dashboard(self, panel_id: str, dashboard_id: str, page_id: str | None = None) -> int:
        """FR-R-1: context switch."""
        return self.send(
            panel_id,
            {"type": "switch_dashboard", "dashboard_id": dashboard_id, "page_id": page_id},
        )

    def popup(
        self,
        panel_id: str,
        widget: dict[str, Any],
        *,
        duration: float | None = 30.0,
        dismiss_on: str = "tap",
        rule_id: str | None = None,
        label: str | None = None,
    ) -> int:
        """FR-R-2: pop up a widget, dismissible by tap and/or timeout.

        `duration` and `dismiss_on` are both carried so the panel always has at
        least one way out — FR-R-5's "an overlay must NEVER trap the panel" is
        enforced at the point the directive is constructed, not left to the
        panel to remember.
        """
        return self.send(
            panel_id,
            {
                "type": "popup_widget",
                "widget": widget,
                "duration": duration if duration and duration > 0 else 30.0,
                "dismiss_on": dismiss_on if dismiss_on in ("tap", "timeout", "state") else "tap",
                "rule_id": rule_id,
                # What it is, in words: the window's attention card says it
                # under the picture; the classic overlay uses it as its name.
                **({"label": label[:200]} if label else {}),
            },
        )

    def show_button(
        self, panel_id: str, label: str, widget: dict[str, Any], *, rule_id: str | None = None
    ) -> int:
        """FR-R-2's "button mode": offer rather than interrupt."""
        return self.send(
            panel_id,
            {"type": "show_button", "label": label, "widget": widget, "rule_id": rule_id},
        )

    def dismiss(self, panel_id: str, rule_id: str | None = None) -> int:
        return self.send(panel_id, {"type": "dismiss_overlay", "rule_id": rule_id})

    def toast(self, panel_id: str, message: str, tone: str = "info") -> int:
        return self.send(panel_id, {"type": "toast", "message": message, "tone": tone})

    def screensaver(
        self,
        panel_id: str,
        state: str,
        *,
        mode: str = "black",
        appearance: str = "dark",
        dimmed: bool = False,
        okwake: dict[str, Any] | None = None,
    ) -> int:
        """Tell the *page* to enter or leave the screensaver. `dimmed` (with
        "off"): the backlight is only dimmed, so the page makes the first tap
        brighten it and go no further.

        Separate from the MQTT switch the screen agent owns, and both are
        needed: the agent cuts the backlight, this stops the page rendering
        behind it. Either one alone leaves half the cost — a dark backlight over
        a live dashboard still burns CPU, and a black overlay over a lit
        backlight is the wallpanel behavior FR-P-2 exists to replace.

        There was a `dim` here and it was never once sent as anything but zero:
        a second implementation of dimming that could not work, because dimming
        is a backlight concern and this directive drives a page. The real one is
        `ScreenPolicy.dim_percent`, and the `dim` screen mode is handled by
        `rules/screen.py` leaving the page entirely alone — sending the page a
        `dim` mode it does not recognize once made a bedroom panel go fully
        black, which is precisely what dim exists not to do.
        """
        return self.send(
            panel_id,
            {"type": "screensaver", "state": state, "mode": mode,
             "appearance": appearance, **({"dimmed": True} if dimmed else {}),
             # The ok-to-wake clock's picture over the black page (#136,
             # rules/okwake.py): only a page that knows it draws it.
             **({"okwake": okwake} if okwake else {})},
        )

    def ha_status(self, connected: bool) -> int:
        """Tell every attached browser whether Home Assistant is reachable.

        The panels are told once, in their hello, and were never told again — so
        a Home Assistant that dies under a healthy backend leaves every wall
        holding values from before the outage with nothing on the glass to say
        so. Every tile still reads plausibly; the house has simply stopped
        answering. "Offline says offline" is the chrome's whole contract, and
        this is the half of it the panel cannot work out for itself: its own
        socket is fine.

        Broadcast rather than aimed, because it is true of every panel at once.
        """
        return self.send_all({"type": "ha_status", "connected": bool(connected)})

    def screen_power(self, panel_id: str, on: bool) -> int:
        """Ask the panel's agent to change the actual backlight (FR-P-2).

        Separate from `screensaver`: one stops the page rendering, the other
        cuts the display. HA turning `switch.<panel>_screen` off means both,
        and a caller that sends only one gets half a blackout.
        """
        return self.send(panel_id, {"type": "screen_power", "on": bool(on)})

    def brightness(self, panel_id: str, percent: int, *, ramp_ms: int = 0) -> int:
        """Set the backlight. `ramp_ms`: walk to the level over that long
        rather than jump (a level that follows the room, rules/screen.py). A
        screen that does not know the field jumps, as before."""
        directive: dict[str, Any] = {
            "type": "brightness", "percent": max(1, min(100, int(percent))),
        }
        if ramp_ms > 0:
            directive["ramp_ms"] = min(int(ramp_ms), 30_000)
        return self.send(panel_id, directive)

    def navigate(self, panel_id: str, url: str) -> int:
        """Point the kiosk somewhere else.

        Rejected here rather than at the panel when it is not http(s): a
        `javascript:` or `file:` URL arriving over MQTT would turn a broker
        foothold into code running in the panel's browser session, and the
        panel should never have to be the last line of defense for something
        the server could refuse outright.
        """
        if not isinstance(url, str) or not url.startswith(("http://", "https://")):
            log.warning("navigate_rejected", panel_id=panel_id, url=str(url)[:80])
            return 0
        return self.send(panel_id, {"type": "navigate", "url": url})

    def reload(
        self,
        panel_id: str,
        *,
        text_size: dict[str, str | None] | None = None,
        by: str | None = None,
    ) -> int:
        """Sent on publish so panels pick up a new dashboard version.

        `text_size` (a text-size change: `{"screen": step}` or `{"person": step}`,
        hello's shape) travels with it so the page writes the new step into its
        offline cache before it reloads: the reload boots from that cache, and
        without it the first paint is the old size until hello lands.

        `by="person"` says a signed-in person asked for this reload (a theme
        picked, Refresh screen): the page does not hold it to the runaway-reload
        limit that automatic reloads get (core/reload.js). An older page ignores
        the key, and so does the Pi agent.
        """
        directive: Directive = {"type": "reload"}
        if by:
            directive["by"] = by
        if text_size:
            directive["text_size"] = dict(text_size)
        return self.send(panel_id, directive)

    def language(self, panel_id: str, locale: str) -> int:
        """A screen's language changed (its own, or back to the house's):
        `locale` is what it says its words in now, as hello's
        `appearance.locale` would carry it ("auto" included). The page
        switches in place, fetching the catalog and turning its direction."""
        return self.send(panel_id, {"type": "language", "locale": locale})

    def reload_all(self, *, by: str | None = None) -> int:
        """For settings that are not scoped to one dashboard.

        The ignore list is the case this exists for: it is a single house-wide
        record that the dock and the summary strip derive their contents from, so
        hiding an entity has to reach every panel rather than the panels showing
        one board. Adding the Tesla to the list and watching it stay on the wall
        is what made the feature look broken.
        """
        return self.send_all({"type": "reload", "by": by} if by else {"type": "reload"})


def run_soon(coro: Any) -> None:
    """Schedule a coroutine from sync code, ignoring the absence of a loop.

    Directives are emitted from synchronous request handlers and from the HA
    read loop; both may or may not have a running loop underneath.
    """
    try:
        asyncio.get_running_loop().create_task(coro)
    except RuntimeError:
        pass
