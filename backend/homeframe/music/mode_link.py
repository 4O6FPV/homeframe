"""Music mode's reach into the rest of the house (music/mode.py `HouseLink`).

The TVs: their power, their screen state, and their sockets. The panels: the
directive bus. And discovery: which Music Assistant player is in which room,
read from what Homeframe already knows rather than written into code.

**TV power.** The house rule (media/watch.py): a TV powers through the room's
Harmony activity where one is configured (the watch target for that TV), never
`media_player.turn_on`. The box is then woken over ADB as the watch chain does
(tv/watch_link.py). Off is the same in reverse: the Harmony remote's
`remote.turn_off` where one is configured, else the box's KEYCODE_SLEEP, which
takes the set with it over HDMI-CEC (tv/actions.py `tv_off`).

The only Home Assistant services this module can call are `remote.turn_on`
and `remote.turn_off` on a `remote.*` entity, and `media_player.join` /
`media_player.unjoin` on a Sonos speaker's own entity (grouping where Music
Assistant refuses): music mode never reaches a lock, a door or an alarm, by
construction rather than by care. It reads the Sonos entities' `group_members`
to reconcile the group (music/mode.py).
"""

from __future__ import annotations

import json
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.music.client import MusicError
from homeframe.music.follow import Sighting
from homeframe.music.mode import MusicMode
from homeframe.music.mode_settings import COLLECTION, SCHEMA_VERSION, ModeSettings, SettingsStore

log = get_logger(__name__)

# Music Assistant player types that are not one speaker.
_GROUP_TYPES = {"group", "sync_group", "universal_group"}


def _tv_rows() -> list[dict[str, Any]]:
    try:
        from homeframe.tv import store as tv_store

        return tv_store.q("select id, name, room, config, last_ip, adb_port from tvs")
    except Exception:  # noqa: BLE001 - no TV side on this server
        return []


def _music_entity(row: dict[str, Any]) -> str:
    try:
        return str(json.loads(row.get("config") or "{}").get("music_player") or "")
    except ValueError:
        return ""


def default_rooms(
    areas: list[dict[str, str]],
    ma_entities: list[dict[str, Any]],
    players: list[dict[str, Any]],
    tvs: list[dict[str, Any]],
    settings: ModeSettings,
) -> list[dict[str, Any]]:
    """The rooms registry nobody wrote: one room per house room that has a
    Music Assistant speaker (in that room, by Home Assistant's area) or a TV
    whose music player is one.

    A speaker that can group with others is `audio: "speaker"`; one that can
    group with nothing (a Chromecast TV) is `audio: "tv"`. Pure, so the rule is
    tested without a house."""
    by_id = {p.get("player_id"): p for p in players if isinstance(p, dict)}
    by_name = {str(p.get("name") or p.get("display_name") or "").lower(): p
               for p in players if isinstance(p, dict)}

    def player_for(entity: dict[str, Any] | None) -> dict[str, Any] | None:
        if not entity:
            return None
        found = by_id.get(entity.get("unique_id"))
        if found is None and entity.get("name"):
            found = by_name.get(str(entity["name"]).lower())
        if found is None or str(found.get("type") or "").lower() in _GROUP_TYPES:
            return None
        return found

    entity_by_id = {e["entity_id"]: e for e in ma_entities if e.get("entity_id")}
    rooms = []
    used: set[str] = set()
    for area in areas:
        area_id = area["id"]
        tv = next((t for t in tvs if t.get("room") == area_id), None)
        speakers = [player_for(e) for e in ma_entities if e.get("area_id") == area_id]
        speakers = [p for p in speakers if p is not None]
        groupable = [p for p in speakers if p.get("can_group_with")]
        chosen = groupable[0] if groupable else None
        audio = "speaker"
        if chosen is None and tv is not None:
            chosen = player_for(entity_by_id.get(tv.get("music_entity") or ""))
            if chosen is not None and not chosen.get("can_group_with"):
                audio = "tv"
        if chosen is None and speakers:
            chosen = speakers[0]
            audio = "tv" if not chosen.get("can_group_with") else "speaker"
        if chosen is None or chosen["player_id"] in used:
            continue
        used.add(chosen["player_id"])
        rooms.append({
            "id": area_id,
            "name": area.get("name") or area_id,
            "player_id": chosen["player_id"],
            "audio": audio,
            "tv": tv["id"] if tv else None,
            "normal_volume": settings.default_normal_volume,
            "start_volume": "keep",
            "wake_tv": True,
            "everywhere": True,
        })
    return rooms


class Link:
    """The real house, for a running server."""

    def __init__(self, ctx: Any) -> None:
        self._ctx = ctx
        self._watched: list[str] = []
        self._unlisten: Any = None

    # --- TVs --------------------------------------------------------------------

    def _row(self, tv_id: str) -> dict[str, Any] | None:
        return next((r for r in _tv_rows() if r["id"] == tv_id), None)

    def tv_screen(self, tv_id: str) -> bool | None:
        """Whether the TV is on: the set's own word where Homeframe can read it
        (screen_watch), else the box's last report of being awake. A Google TV
        Streamer has neither a webOS set nor a CEC reading, and an unknown counted
        as "on", so a garage TV woken for music mode stayed on afterwards
        (2026-11-26)."""
        try:
            from homeframe.tv import screen_watch

            seen = screen_watch.current.get(tv_id)
        except Exception:  # noqa: BLE001
            seen = None
        if seen is not None:
            return seen
        try:
            from homeframe.tv import store as tv_store

            rows = tv_store.q("select state from tvs where id = ?", tv_id)
            awake = json.loads((rows[0].get("state") if rows else None) or "{}").get("awake")
        except Exception:  # noqa: BLE001 - no TV side on this server
            return None
        return awake if isinstance(awake, bool) else None

    def _harmony(self, tv_id: str) -> tuple[str, str] | None:
        watch_targets = getattr(self._ctx, "watch_targets", None)
        if watch_targets is None:
            return None
        for target in watch_targets.list():
            if target.tv_id == tv_id and target.power_remote and target.power_activity:
                return target.power_remote, target.power_activity
        return None

    async def _remote(self, service: str, entity: str, data: dict[str, Any]) -> str | None:
        if service not in ("turn_on", "turn_off") or not entity.startswith("remote."):
            return f"refused {service} on {entity}"
        try:
            result = await self._ctx.services.call(
                "remote", service, service_data=data, target={"entity_id": entity},
                caller="music_mode",
            )
        except Exception as exc:  # noqa: BLE001 - refused before HA (limiter, validation)
            return str(exc) or "refused"
        return None if result.ok else (result.error or "Home Assistant said no")

    # --- Sonos grouping through Home Assistant ---------------------------------

    def speaker_entity(self, player_id: str) -> str | None:
        """Home Assistant's own Sonos entity for a Music Assistant player: both
        carry the speaker's id as their unique id. Used to group natively when
        Music Assistant refuses (it splits speakers between its Sonos and its
        legacy S1 provider and will not group across the two)."""
        registry = getattr(self._ctx, "registry", None)
        if registry is None:
            return None
        for entity in registry.search(domains=["media_player"], include_hidden=True):
            sonos = getattr(entity, "platform", "") == "sonos"
            if sonos and getattr(entity, "unique_id", None) == player_id:
                return entity.entity_id
        return None

    async def _media(self, service: str, entity: str, data: dict[str, Any]) -> str | None:
        try:
            result = await self._ctx.services.call(
                "media_player", service, service_data=data, target={"entity_id": entity},
                caller="music_mode",
            )
        except Exception as exc:  # noqa: BLE001 - refused before HA (limiter, validation)
            return str(exc) or "refused"
        return None if result.ok else (result.error or "Home Assistant said no")

    async def speaker_join(self, leader: str, members: list[str]) -> str | None:
        lead = self.speaker_entity(leader)
        found = [self.speaker_entity(m) for m in members]
        if lead is None or any(e is None for e in found):
            return "no Home Assistant Sonos entity for one of the speakers"
        return await self._media("join", lead, {"group_members": found})

    async def speaker_unjoin(self, player_id: str) -> str | None:
        entity = self.speaker_entity(player_id)
        if entity is None:
            return "no Home Assistant Sonos entity"
        return await self._media("unjoin", entity, {})

    def _player_of(self, entity_id: str) -> str | None:
        registry = getattr(self._ctx, "registry", None)
        entity = registry.get_entity(entity_id) if registry is not None else None
        return getattr(entity, "unique_id", None) if entity is not None else None

    def speaker_members(self, player_id: str) -> list[str] | None:
        """The speakers in this one's Sonos group, as Home Assistant's Sonos
        integration sees them (`group_members`, mapped back to the player ids
        both share): the speakers' own word, which also sees a group joined
        natively behind Music Assistant's back. None when Home Assistant has
        no reading (no Sonos entity, or its state not held: `watch_speakers`)."""
        entity = self.speaker_entity(player_id)
        states = getattr(self._ctx, "states", None)
        if entity is None or states is None:
            return None
        state = states.get(entity)
        members = ((state or {}).get("attributes") or {}).get("group_members")
        if not isinstance(members, list) or not members:
            return None
        return [self._player_of(e) or e for e in members if isinstance(e, str)]

    def _speaker_attributes(self, player_id: str) -> dict[str, Any] | None:
        entity = self.speaker_entity(player_id)
        states = getattr(self._ctx, "states", None)
        if entity is None or states is None:
            return None
        return (states.get(entity) or {}).get("attributes") or None

    def speaker_has_tv_input(self, player_id: str) -> bool:
        """A soundbar: its Sonos entity offers a "TV" source (the set's sound)."""
        attributes = self._speaker_attributes(player_id) or {}
        return "TV" in (attributes.get("source_list") or [])

    def speaker_source(self, player_id: str) -> str | None:
        """The speaker's own source now ("TV" while it plays its set's sound)."""
        source = (self._speaker_attributes(player_id) or {}).get("source")
        return source if isinstance(source, str) else None

    async def watch_speakers(self, player_ids: list[str], on_change: Any) -> None:
        """Hold the speakers' Sonos entities (so `speaker_members` can read
        them) and call `on_change()` when one of them changes."""
        await self.unwatch_speakers()
        states = getattr(self._ctx, "states", None)
        entities = [e for e in (self.speaker_entity(p) for p in player_ids) if e]
        if states is None or not entities:
            return
        await states.acquire(entities)
        self._watched = entities
        wanted = set(entities)

        def changed(changes: dict[str, Any]) -> None:
            if wanted.intersection(changes):
                on_change()

        self._unlisten = states.listen(changed)

    async def unwatch_speakers(self) -> None:
        if self._unlisten is not None:
            self._unlisten()
            self._unlisten = None
        states = getattr(self._ctx, "states", None)
        if self._watched and states is not None:
            await states.release(self._watched)
        self._watched = []

    async def tv_power_on(self, tv_id: str) -> str | None:
        harmony = self._harmony(tv_id)
        if harmony is not None:
            problem = await self._remote("turn_on", harmony[0], {"activity": harmony[1]})
            if problem is not None:
                return problem
        from homeframe.tv.watch_link import TvWatchLink

        return await TvWatchLink().wake(tv_id)

    async def tv_power_off(self, tv_id: str) -> str | None:
        """Off the way the TV's own "TV off" button does it (tv/actions.py, the
        house's `tv_action` hook where it has one): one press, by one party.
        The watch target's remote is the power-*on* path; for the living room
        it is the Shield's own remote, and its turn_off slept the Shield and
        left the set on (CEC standby is off there). Before, the TV app also
        ran its TV-off on "close: off", and that second press of a toggle-power
        remote woke the Shield and the set again (2026-11-27)."""
        own = await self._tv_off_button(tv_id)
        if own is None:
            return None
        log.info("music_mode_tv_off_fallback", tv=tv_id, error=own)
        harmony = self._harmony(tv_id)
        if harmony is not None:
            return await self._remote("turn_off", harmony[0], {})
        row = self._row(tv_id)
        if row is None or not row.get("last_ip"):
            return "No address for the TV yet"
        from homeframe.tv import adb

        try:
            target = await adb.connect(row["last_ip"], int(row.get("adb_port") or 5555))
            await adb.shell(target, "input keyevent KEYCODE_SLEEP", timeout=10)
        except Exception as exc:  # noqa: BLE001 - AdbError, a timeout
            return f"Could not reach the TV: {exc}"
        return None

    async def _tv_off_button(self, tv_id: str) -> str | None:
        try:
            from homeframe.tv import store as tv_store
            from homeframe.tv import tv_api
        except Exception as exc:  # noqa: BLE001 - no TV side on this server
            return str(exc) or "no TV side"
        actions = getattr(tv_api, "tv_actions", None)
        rows = tv_store.q("select * from tvs where id = ?", tv_id) if actions is not None else []
        if actions is None or not rows:
            return "no TV actions"
        try:
            await actions.run(dict(rows[0]), "button", {"action": "tv_off"})
        except Exception as exc:  # noqa: BLE001 - ActionError, a hook that failed
            return str(exc) or "refused"
        return None

    async def tv_send(self, tv_id: str, message: dict[str, Any]) -> bool:
        from homeframe.tv.pubsub import hub

        return await hub.send(tv_id, message)

    async def tv_broadcast(self, message: dict[str, Any]) -> None:
        from homeframe.tv.pubsub import hub

        for tv_id in list(hub.sockets):
            await hub.send(tv_id, message)

    # --- panels -----------------------------------------------------------------

    def panels_send_all(self, message: dict[str, Any]) -> None:
        self._ctx.directives.send_all(message)

    def panel_send(self, key: str, message: dict[str, Any]) -> None:
        self._ctx.directives.send(key, message)

    # --- discovery --------------------------------------------------------------

    async def discover(self, music: Any, settings: ModeSettings) -> dict[str, Any]:
        """What the admin's pickers offer: Music Assistant's players, the TVs,
        the house's rooms, and the registry those would make."""
        try:
            players = [p for p in await music.command("players/all") or [] if isinstance(p, dict)]
        except MusicError as exc:
            log.info("music_mode_discover_no_players", error=str(exc))
            players = []
        areas = [{"id": r.id, "name": r.name} for r in self._ctx.panels.list_rooms()]
        registry = getattr(self._ctx, "registry", None)
        entities = []
        if registry is not None and getattr(registry, "is_synced", False):
            entities = [
                {"entity_id": e.entity_id, "unique_id": e.unique_id, "area_id": e.area_id,
                 "name": e.name}
                for e in registry.search(domains=["media_player"], include_hidden=True)
                if e.platform == "music_assistant"
            ]
        from homeframe.tv.pubsub import hub

        tvs = [
            {"id": r["id"], "name": r["name"], "room": r["room"],
             "music_entity": _music_entity(r), "online": hub.online(r["id"])}
            for r in _tv_rows()
        ]
        return {
            "players": [
                {
                    "id": p.get("player_id"),
                    "name": p.get("name") or p.get("display_name") or "",
                    "provider": p.get("provider") or "",
                    "type": p.get("type") or "",
                    "available": bool(p.get("available", True)),
                    "can_group_with": sorted(p.get("can_group_with") or []),
                    "volume": p.get("volume_level"),
                }
                for p in players
            ],
            "tvs": [{k: v for k, v in tv.items() if k != "music_entity"} for tv in tvs],
            "house_rooms": areas,
            "rooms": default_rooms(areas, entities, players, tvs, settings),
        }


FOLLOW_FEATURE = "music_follow"
# The household switch is read from the store at most this often (seconds).
_SWITCH_TTL = 5.0


class FollowLink:
    """The real house, for "Follow me" (music/follow.py `FollowHouse`): the
    household switch, who can be followed and where they are ("Where is
    everyone"), which rooms are asleep (sleep/service.py) and what a person's
    profile allows (permissions). It only reads."""

    def __init__(self, ctx: Any) -> None:
        self._ctx = ctx
        self._switch: tuple[float, bool] | None = None

    def enabled(self) -> bool:
        import time

        now = time.monotonic()
        if self._switch is not None and now - self._switch[0] < _SWITCH_TTL:
            return self._switch[1]
        on = False
        try:
            from homeframe.features import registry
            from homeframe.features.gates import FeatureGates
            from homeframe.ha.config import CONFIG_COLLECTION, HA_SCHEMA_VERSION

            feature = registry.load().features.get(FOLLOW_FEATURE)
            gates = FeatureGates(
                self._ctx.store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION))
            on = feature is not None and gates.enabled(feature)
        except Exception:  # noqa: BLE001 - no switches to read: off
            on = False
        self._switch = (now, on)
        return on

    def _where(self) -> Any:
        return getattr(self._ctx, "where", None)

    def people(self) -> list[dict[str, Any]]:
        where = self._where()
        if where is None:
            return []
        return [{"id": person_id, "name": name, "signal": signal}
                for person_id, name, signal in where.room_signals()]

    def sighting(self, person_id: str) -> Sighting:
        from homeframe.where.model import AWAY, LOW

        where = self._where()
        if where is None:
            return Sighting()
        placement = where.placement_of(person_id)
        if placement.room == AWAY:
            return Sighting(away=True)
        if placement.room is None:
            return Sighting()
        # Since when, where the service can say (a stand-in may not).
        since = getattr(where, "there_since", None)
        return Sighting(room=placement.room, confident=placement.confidence != LOW,
                        since=since(person_id) if since is not None else None,
                        sensed=bool(getattr(placement, "sensed", False)))

    def room_name(self, room_id: str) -> str:
        where = self._where()
        return where.room_name(room_id) if where is not None else room_id

    def _sleep(self) -> Any:
        return getattr(self._ctx, "_sleep", None)

    def asleep(self, room_id: str) -> bool:
        sleep = self._sleep()
        if sleep is None:
            return False
        try:
            return sleep.sleep_state(room_id) in ("in_bed", "asleep")
        except Exception:  # noqa: BLE001 - unknown is not asleep
            return False

    def bedroom(self, room_id: str) -> bool:
        where = self._where()
        if where is not None and room_id in where.bedrooms():
            return True
        sleep = self._sleep()
        try:
            return sleep is not None and sleep.room_config(room_id) is not None
        except Exception:  # noqa: BLE001
            return False

    def may_play(self, person_id: str, room_id: str) -> bool:
        """Whether this person's profile lets them play music in this room now
        (a Kid's rooms and hours, a guest's "queue only")."""
        permissions = getattr(self._ctx, "permissions", None)
        if permissions is None:
            return True
        try:
            if not permissions.get().restricts_anything:
                return True
            from datetime import datetime

            from homeframe.permissions.policy import check_category

            policies = permissions.person_policies(person_id)
            if check_category(policies, "music", now=datetime.now().astimezone()) is not None:
                return False
            return all(p.rooms is None or room_id in p.rooms for p in policies)
        except Exception:  # noqa: BLE001 - a profile that cannot be read allows nothing new
            return False

    def minute(self, now: float) -> int:
        from datetime import datetime

        from homeframe.alarms.schedule import house_zone

        local = datetime.fromtimestamp(now, house_zone())
        return local.hour * 60 + local.minute


def music_mode_of(ctx: Any) -> MusicMode:
    """The house's one music session, made on first use (as alarms/service.py).

    On first use rather than at startup: a session that was running when the
    server stopped is picked up again here (`resume`), and the first thing to
    ask after a restart is a screen reconnecting, within seconds."""
    service = getattr(ctx, "_music_mode", None)
    if service is None:
        settings = SettingsStore(ctx.store.collection(COLLECTION, current_version=SCHEMA_VERSION))
        service = MusicMode(ctx.music, settings, Link(ctx))
        service.follow.house = FollowLink(ctx)
        where = getattr(ctx, "where", None)
        if where is not None and hasattr(where, "listen"):
            # The person moved: looked at now, not at following's next tick.
            where.listen(service.follow.nudge)
        ctx._music_mode = service  # noqa: SLF001
        # A wall screen's sound as a source (music/screen_sound.py): what the
        # screens are told of it, and its capture stopped with the session.
        sound = screen_sound_of(ctx)
        service.screen_sound_view = sound.view
        service.on_live_end = sound.live_ended
        service.guest_badges = lambda: _guest_badges(ctx)
        service.resume()
        _start_tv_volume_mirror(ctx, service)
    return service


def screen_sound_of(ctx: Any) -> Any:
    """The house's screen-sound service (music/screen_sound.py), made on
    first use. Making it starts nothing, and does not make the music session:
    a screen's agent is answered from here on every report."""
    service = getattr(ctx, "_screen_sound", None)
    if service is None:
        from homeframe.music.screen_sound import ScreenSoundService

        service = ScreenSoundService(
            ctx, mode=lambda: music_mode_of(ctx), asleep=FollowLink(ctx).asleep)
        ctx._screen_sound = service  # noqa: SLF001
    return service


def screen_sound_switched(ctx: Any) -> None:
    """The household's "a screen's sound in other rooms" switch moved
    (api/features.py): a running stream stops, and screens with music mode
    open are told what is offered now. A house whose music session was never
    made has nobody to tell, and is not made for this."""
    screen_sound_of(ctx).feature_changed()
    mode = getattr(ctx, "_music_mode", None)
    if mode is not None:
        mode.changed()


def _guest_badges(ctx: Any) -> bool:
    """Whether the queue says which songs guests added (Permissions, #67)."""
    permissions = getattr(ctx, "permissions", None)
    try:
        return bool(permissions is not None and permissions.get().guest_badges)
    except Exception:  # noqa: BLE001 - no record is no badges
        return False


def _start_tv_volume_mirror(ctx: Any, service: MusicMode) -> None:
    """The rooms' TV volume keys as their music in music mode (music/tv_volume_mirror.py)."""
    import asyncio

    from homeframe.music.tv_volume_mirror import TvVolumeMirror

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return  # no loop (a synchronous test): nothing to watch with
    mirror = TvVolumeMirror(ctx, service)
    ctx._tv_volume_mirror = mirror  # noqa: SLF001
    loop.create_task(mirror.start())
