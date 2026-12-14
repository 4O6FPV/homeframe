"""The `hello` frame a panel receives on connect, and what goes into it."""

from __future__ import annotations

from homeframe.api.runtime import build_id
from homeframe.core import arrange, frames
from homeframe.core.languages import screen_choice
from homeframe.core.logging import get_logger
from homeframe.core.screensavers import board_for_wall
from homeframe.models.person import person_id_for
from homeframe.models.rotation import page_rotation
from homeframe.models.tiers import capabilities_for

log = get_logger(__name__)


class HelloMixin:
    """`PanelConnection`'s opening frames: the board, its profile, its rooms.

    Mixed into `PanelConnection`, which owns every attribute used here.
    """

    def _area_map(self) -> dict[str, dict[str, str | None]]:
        """`entity_id -> {area_id, area_name}` for this panel's own entities."""
        snapshot = self._ctx.registry.snapshot
        rooms: dict[str, dict[str, str | None]] = {}
        for entity_id in self._entity_ids:
            info = snapshot.entities.get(entity_id)
            if info is None or not info.area_id:
                continue
            rooms[entity_id] = {
                "area_id": info.area_id,
                "area_name": info.area_name or info.area_id,
            }
        return rooms

    def _players(self) -> dict[str, list[str]]:
        """The speakers that are this screen's own, for Now Playing (#128):
        `own` is the tablet itself where it is a speaker (models/panel.py
        `TabletSpeaker`): the media player its ESPHome device gives Home
        Assistant, and Music Assistant's player for it, which carries the
        screen's name; `room` is every media player in the screen's room.
        Only entities Home Assistant has, so a house without them (or without
        Music Assistant) says none and the screen draws nothing."""
        panel = self._ctx.panels.get(self._panel_id) if self._panel_id else None
        if panel is None:
            return {"own": [], "room": []}
        entities = self._ctx.registry.snapshot.entities

        def known(entity_id: str) -> bool:
            info = entities.get(entity_id)
            return info is not None and info.domain == "media_player" and not info.disabled

        own: list[str] = []
        if getattr(getattr(panel, "tablet_speaker", None), "enabled", False):
            slug = panel.tablet_voice.device_name(panel.id).replace("-", "_")
            esphome = f"media_player.{slug}_media_player"
            own = [esphome] if known(esphome) else []
            wanted = panel.name.strip().casefold()
            own += sorted(
                info.entity_id
                for info in entities.values()
                if getattr(info, "platform", "") == "music_assistant"
                and known(info.entity_id)
                and wanted
                in {
                    str(getattr(info, "name", "") or "").strip().casefold(),
                    str(getattr(info, "device_name", "") or "").strip().casefold(),
                }
            )
        room: list[str] = []
        if panel.room_id:
            room = sorted(
                info.entity_id
                for info in entities.values()
                if info.area_id == panel.room_id
                and known(info.entity_id)
                and info.entity_id not in own
            )
        return {"own": own, "room": room}

    def _night_window(self) -> dict | None:
        """The panel's own deep-night window, as `{start, end}` in HH:MM."""
        panel = self._ctx.panels.get(self._panel_id) if self._panel_id else None
        screen = getattr(panel, "screen", None)
        start = getattr(screen, "night_start", None)
        end = getattr(screen, "night_end", None)
        # The model refuses one without the other, so it is both or neither — but a
        # record predating that rule could be half set, and half a window is not a
        # window.
        if not start or not end:
            return None
        return {"start": start, "end": end}

    def _text_size(self) -> dict[str, str | None]:
        """Larger text (models/text_size.py): the screen's step, and the
        person's own where this screen is theirs (a signed-in phone or
        browser); the runtime picks the person's first."""
        panel = self._ctx.panels.get(self._panel_id) if self._panel_id else None
        person = None
        user_id = getattr(self, "_viewer_user", None)
        account = self._ctx.users.get(user_id) if user_id else None
        if account is not None and account.person_entity_id:
            record = self._ctx.people.get(person_id_for(account.person_entity_id))
            person = record.text_size if record is not None else None
        if self._simple():
            # A Simple screen (docs/PERMISSIONS.md): the largest step, whoever looks.
            return {"screen": "larger", "person": "larger"}
        return {"screen": getattr(panel, "text_size", None) or "standard", "person": person}

    def _page_rotation(self) -> str | None:
        panel = self._ctx.panels.get(self._panel_id) if self._panel_id else None
        return page_rotation(panel) if panel is not None else None

    def _policies(self) -> list:
        """Who may do what on this socket (docs/PERMISSIONS.md); [] for none."""
        permissions = getattr(self._ctx, "permissions", None)
        if permissions is None:
            return []
        try:
            return permissions.policies_for(self._caller)
        except Exception:  # noqa: BLE001 - logged; the gate still refuses on the call
            log.exception("hello_permissions_failed", caller=self._caller)
            return []

    def _simple(self) -> bool:
        return any(policy.profile == "simple" for policy in self._policies())

    def _board(self) -> dict:
        """The board as served: a window board's photos are this wall's
        screensaver photos, a Frame's board is filled from its settings, and
        what this screen's profile may not switch is left off (doors as status
        only)."""
        panel = self._ctx.panels.get(self._panel_id) if self._panel_id else None
        # The wall's photos are its plan's: its room's, a "same as" (#122).
        albums = list(frames.photo_plan(self._ctx, panel).albums) if panel is not None else None
        record = frames.fill_board(
            board_for_wall(self._dashboard.to_record(), self._screensaver(), albums),
            self._ctx,
            panel,
        )
        if record.get("arrange"):
            # The arrangement this screen's shape draws (#149, core/arrange.py):
            # a phone's, a tablet's or a TV's own where the board has one, else
            # the board's.
            profile = self._ctx.profiles.get(self._dashboard.profile_id)
            shape = arrange.shape_of(
                form=getattr(panel, "form", None),
                device_class=getattr(profile, "device_class", None),
                glass=getattr(self, "_glass", None),
            )
            record = {**record, "arrange": arrange.resolve(record["arrange"], shape)}
        if record.get("custom_tiles"):
            record = {**record, "custom_tiles": self._custom_tiles()}
        policies = self._policies()
        permissions = getattr(self._ctx, "permissions", None)
        if not policies or permissions is None:
            return record
        return permissions.board_for(policies, record)

    def _custom_tiles(self) -> list[dict]:
        """The board's custom tiles as this screen is handed them (#42,
        tiles/grants.py `served`): none while the feature is off; each one
        marked `runs: false` where this screen does not run third-party code
        (a low-tier board, a TV), and it draws a plain card instead."""
        from homeframe.api.custom_tiles import enabled
        from homeframe.tiles import grants
        from homeframe.tiles.store import tiles_of

        if not enabled(self._ctx):
            return []
        profile = self._ctx.profiles.get(self._dashboard.profile_id)
        why = None
        try:
            if getattr(profile, "device_class", None) == "tv":
                why = "screen"
            elif profile is not None and self._resolved_tier(profile) == "low":
                why = "screen"
        except Exception:  # noqa: BLE001 - unknown hardware does not run them
            log.exception("hello_custom_tiles_tier", panel=self._panel_id)
            why = "screen"
        store = tiles_of(self._ctx)
        return [
            grants.served(
                placement, store.get(placement.tile, placement.hash), runs=why is None, why=why,
                revoked=store.revoked(placement.hash) is not None,
            )
            for placement in self._dashboard.custom_tiles
        ]

    def _access(self) -> dict | None:
        permissions = getattr(self._ctx, "permissions", None)
        access = permissions.hello(self._policies()) if permissions is not None else None
        if access and access.get("profile") == "guest" and self._panel_id:
            # A Guest screen with the guests' Wi-Fi set has its card (moments/guest.py).
            from homeframe.moments.guest import wifi_for_screen

            try:
                access = {**access, "wifi": wifi_for_screen(self._ctx, self._panel_id) is not None}
            except Exception:  # noqa: BLE001 - no card is no card
                log.debug("hello_wifi_unknown", panel=self._panel_id)
        return access

    def _watch(self) -> dict | None:
        """Video on this screen itself (#234): its settings where the hardware
        may and the screen's own switch is on; None everywhere else, and the
        page then never fetches the player."""
        panel = self._ctx.panels.get(self._panel_id) if self._panel_id else None
        service = getattr(self._ctx, "wall_watch", None)
        return service.served(panel) if service is not None and panel is not None else None

    def _ignore_touch(self) -> bool:
        panel = self._ctx.panels.get(self._panel_id) if self._panel_id else None
        return bool(getattr(panel, "ignore_touch", False))

    def _now_playing(self) -> bool:
        """Whether this screen shows Now Playing (#202): on unless its own
        switch is off."""
        panel = self._ctx.panels.get(self._panel_id) if self._panel_id else None
        return getattr(panel, "now_playing", True) is not False

    def _home_after_s(self) -> int | None:
        """Seconds without a touch before this screen goes back to its home
        board (runtime/home-return.js). None where the screen is a person's
        own (a signed-in phone or browser): their phone stays where they put
        it."""
        panel = self._ctx.panels.get(self._panel_id) if self._panel_id else None
        if panel is None or getattr(panel, "use", "room") == "personal":
            return None
        return int(getattr(panel, "home_after_s", 120) or 0)

    def _home_stay_open(self) -> list[str] | None:
        """What stays open through the quiet spell: the screen's own pick,
        else the house's (models/stay_open.py). None where no panel."""
        panel = self._ctx.panels.get(self._panel_id) if self._panel_id else None
        if panel is None:
            return None
        own = getattr(panel, "home_stay_open", None)
        if own is not None:
            return list(own)
        return list(self._ctx.appearance.get().home_stay_open)

    def _appearance(self) -> dict:
        """The house's appearance, in the language this screen says its words
        in (core/languages.py `screen_choice`): the viewer's own where this
        screen is theirs (a signed-in phone or browser), else the screen's
        own, else the house's."""
        out = self._ctx.appearance.get().model_dump(mode="json")
        user_id = getattr(self, "_viewer_user", None)
        account = self._ctx.users.get(user_id) if user_id else None
        panel = self._ctx.panels.get(self._panel_id) if self._panel_id else None
        out["locale"] = screen_choice(
            out.get("locale"),
            getattr(panel, "locale", None),
            account.locale if account is not None else None,
        )
        return out

    def _resolved_tier(self, profile) -> str:
        """What this panel can render, machine first and screen second."""
        from homeframe.panels.tiering import panel_tier

        panel = self._ctx.panels.get(self._panel_id) if self._panel_id else None
        return panel_tier(self._ctx, panel, profile)

    def _screensaver(self):
        panel = self._ctx.panels.get(self._panel_id) if self._panel_id else None
        return self._ctx.screensavers.resolve(getattr(panel, "screensaver_id", None))

    async def _send_hello(self) -> None:
        profile = self._ctx.profiles.get(self._dashboard.profile_id)
        await self._send(
            {
                "type": "hello",
                # A window board's photos are this wall's screensaver photos.
                # A Frame's board is filled from the Frame's own settings, then
                # what this screen's profile may not switch is left off.
                "dashboard": self._board(),
                # This screen's profile (docs/PERMISSIONS.md), when it has one
                # that restricts anything; absent for Admin and Adult.
                **({"access": access} if (access := self._access()) else {}),
                # `resolved_tier` alongside the raw field: the panel needs the
                # answer, not the `auto` that produced it.
                #
                # The *panel's* tier wins where it has one. A profile describes
                # a screen and a tier describes the board driving it, and those
                # are not the same fact: the desk kiosk is a `tablet`-shaped
                # profile, which resolves to `standard`, on a Pi 3 that needs
                # `low`. The panel's own answer comes from the probe at install
                # time; `auto` falls back to the profile, so anything nobody
                # has probed behaves exactly as before.
                "profile": (
                    {**profile.model_dump(mode="json"),
                     "resolved_tier": self._resolved_tier(profile),
                     # Derived here rather than in the panel, so one definition
                     # of "9mm of glass" serves the runtime, the builder preview
                     # and anything else that needs to know how big a control
                     # has to be on this particular screen.
                     "ppi": profile.ppi,
                     "touch_min_px": profile.touch_min_px}
                    if profile
                    else None
                ),
                # The bundle the server is serving right now. The panel compares
                # it across reconnects and reloads itself when it changes, so a
                # deploy reaches the wall without anyone republishing a dashboard
                # or power-cycling a panel.
                "build": build_id(self._ctx.settings),
                # The room this panel is in, so a room-targeted house alert is
                # shown where HA asked for it and nowhere else (alerts.js).
                "room_id": self._room_id(),
                # House-wide appearance: the clock format, the accent, the night
                # palette. Sent with `hello` rather than fetched separately so a
                # panel cannot paint a frame before it knows how to write the time
                # — the 16:32/3:17 PM split was exactly that kind of gap.
                # With it, the theme this screen wears (its own, its room's or
                # the house's), compiled: tokens per stage and the variants.
                "appearance": {
                    **self._appearance(),
                    "theme": self._theme(),
                },
                # What this board may attempt, from the one table on the server.
                #
                # The tier already decided how *rich* the panel looks; this is the
                # other half — how many live streams it may open, which transports
                # to try, and which priority bands fit. Sent rather than compiled
                # in, so raising the ladder is one edit here and not a visit to
                # three machines. See ENDPOINT-CONTRACT.md.
                "capabilities": capabilities_for(
                    self._resolved_tier(profile)
                ).model_dump(mode="json"),
                # When this panel considers it deep night, so the runtime's phase
                # resolver and the agent's screen schedule cannot disagree.
                #
                # Taken from the panel's own screen policy rather than a second
                # setting: it already says when the room is asleep (the desk is
                # 22:00-07:00), and two windows would drift the first time somebody
                # edited one. Absent where a panel has no night schedule, in which
                # case a board that enables `night` simply never reaches it.
                "night_window": self._night_window(),
                # The tablet's own player and its room's speakers: what Now
                # Playing on this screen follows (the board context's `players`).
                "players": self._players(),
                # Larger text: the screen's step and its person's (text-size.js).
                "text_size": self._text_size(),
                # The turn the page draws itself in, where nothing else can
                # turn the screen (models/rotation.py, runtime/rotation.js).
                "rotation": self._page_rotation(),
                # Go back home after a quiet spell (runtime/home-return.js).
                "home_after_s": self._home_after_s(),
                "home_stay_open": self._home_stay_open(),
                # The screen takes no touch (#222, runtime/ignore-touch.js).
                "ignore_touch": self._ignore_touch(),
                # Now Playing on this screen (#202, core/now-playing-pref.js).
                "now_playing": self._now_playing(),
                # Watch on this screen (#234, runtime/wall-watch.js): null is no.
                "watch": self._watch(),
                "page_id": self._page_id,
                "ha_connected": self._ctx.house_answering,
                # "standalone": no Home Assistant; the screen leaves out what needs it.
                "mode": self._ctx.mode(),
                # Which room each of this panel's entities is in.
                #
                # Sent because the panel cannot work it out: an entity's area is
                # inherited from its device, and the panel only ever sees state.
                # Without it the room rail has nothing to group by and the
                # auto-list widget's area filter — FR-W-12 — silently matched
                # nothing, which is what it had been doing, because the runtime
                # initialized its registry to an empty object and never filled
                # it in.
                #
                # Scoped to the entities this panel already holds, so it is a
                # few dozen rows rather than a copy of the registry.
                "areas": self._area_map(),
            }
        )
        # Initial snapshot so the panel can render immediately rather than
        # waiting for the first change of each entity.
        await self._send(
            {
                "type": "states",
                "states": self._ctx.states.get_many(self._entity_ids),
            }
        )

    def _theme(self) -> dict | None:
        """The compiled theme this screen wears; None (the stylesheet's own
        look) rather than no hello at all when it cannot be made."""
        try:
            if self._simple():
                # High contrast, whatever the room wears (docs/PERMISSIONS.md).
                return self._ctx.themes.compiled("clear")
            return self._ctx.themes.for_panel(
                panel_id=self._panel_id, room_id=self._room_id()
            )
        except Exception:  # noqa: BLE001
            log.exception("hello_theme_failed", panel=self._panel_id)
            return None

    def _room_id(self) -> str | None:
        if not self._panel_id:
            return None
        panel = self._ctx.panels.get(self._panel_id)
        return panel.room_id if panel else None
