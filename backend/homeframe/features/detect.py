"""The detector runtime: each dependency's state, from what the server knows.

A dependency's `detect` has up to three stages, each a check
(registry.yaml's header has the methods):

    found       it exists                 fails -> "missing"
    configured  Homeframe can use it      fails -> "found"        (found, not set up)
    working     a live check passes       fails -> "not_working"  (set up, not working)
    (all pass)                                   -> "working"

A stage left out passes when the one before it passed. A check answers True,
False, or None: None is "Homeframe cannot tell from here" (a check that would
need a live probe on page load, a question only the household can answer).
None never counts against a dependency: the state stops at the last stage
that passed, with `checked: false`, and the admin says it could not check
rather than inventing a failure.

Nothing here talks to another system. Every answer comes from state the
server already holds: Home Assistant's registry and connection, the
connection records, the screens, the request in hand, and the status board
(core/dependency_status.py) that the slow re-probes and the degrading parts
push to. Detection only reads; nothing is installed or configured (§16.2).
"""

from __future__ import annotations

import fnmatch
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.features.registry import Dependency, Registry

log = get_logger(__name__)

STATES = ("missing", "found", "configured", "not_working", "working")
# The states in which a dependency does its job, as far as anyone can tell.
USABLE = frozenset({"configured", "working"})


@dataclass
class Probe:
    """What a detector run may look at. `request` is the admin's own request
    (for the request_header checks); `screens` is /api/status's listing."""

    ctx: Any
    request: Any = None
    screens: list[dict[str, Any]] | None = None


Answer = bool | None
Method = Callable[[Probe, dict[str, Any]], Answer]

# --- Home Assistant ---------------------------------------------------------


def _registry(probe: Probe) -> Any:
    reg = getattr(probe.ctx, "registry", None)
    return reg if reg is not None and getattr(reg, "is_synced", False) else None


def _entities(probe: Probe, domain: str | None = None) -> list[Any] | None:
    reg = _registry(probe)
    if reg is None:
        return None
    found = reg.search(domains=[domain]) if domain else reg.search()
    return [e for e in found if not getattr(e, "disabled", False)]


def ha_connected(probe: Probe, _p: dict[str, Any]) -> Answer:
    return bool(probe.ctx.ha.is_connected)


def _version(text: str) -> tuple[int, ...]:
    parts: list[int] = []
    for piece in text.split(".")[:3]:
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits or 0))
    return tuple(parts)


def ha_version(probe: Probe, p: dict[str, Any]) -> Answer:
    version = probe.ctx.ha.info().ha_version
    if not version:
        return None
    return _version(version) >= _version(str(p["min"]))


def ha_integration(probe: Probe, p: dict[str, Any]) -> Answer:
    domains = set(p.get("domains") or [p["domain"]])
    entities = _entities(probe)
    if entities is None:
        return None
    # An integration shows up as the platform of its entities (Music
    # Assistant's players, Bermuda's area sensors) or, for one that makes
    # entities of its own domain, the domain itself.
    return any(e.platform in domains or e.domain in domains for e in entities)


def ha_entity_domain(probe: Probe, p: dict[str, Any]) -> Answer:
    entities = _entities(probe, p["domain"])
    if entities is None:
        return None
    return len(entities) >= int(p.get("min_count", 1))


def ha_device_class(probe: Probe, p: dict[str, Any]) -> Answer:
    entities = _entities(probe, p["domain"])
    if entities is None:
        return None
    classes = set(p["device_classes"])
    return any(e.device_class in classes for e in entities)


def ha_entity_pattern(probe: Probe, p: dict[str, Any]) -> Answer:
    entities = _entities(probe)
    if entities is None:
        return None
    return any(fnmatch.fnmatch(e.entity_id, p["pattern"]) for e in entities)


# Service calls the server relies on, and the Home Assistant release that has
# them for every entity of the domain. The server keeps no service list, so
# the version stands in for it; any other service cannot be told from here.
_SERVICE_SINCE = {
    ("weather", "get_forecasts"): "2024.3",
    ("calendar", "get_events"): "2023.12",
    ("todo", "get_items"): "2023.11",
}


def ha_service(probe: Probe, p: dict[str, Any]) -> Answer:
    """`domain`.`service` (a glob: `mobile_app_*`) is registered, from the
    service list the registry pulls with each sync; else, for the services
    every entity of a domain has, the release that brought them."""
    reg = _registry(probe)
    services = getattr(reg, "services", None) if reg is not None else None
    if isinstance(services, dict):
        names = services.get(p["domain"]) or frozenset()
        if any(fnmatch.fnmatch(name, p["service"]) for name in names):
            return True
    # Not in the list (or no list): for a service every entity of its domain
    # has, the release that brought it decides, so a list that left a domain
    # out never reads as weather or calendars broken.
    since = _SERVICE_SINCE.get((p["domain"], p["service"]))
    if since is None:
        return False if isinstance(services, dict) else None
    if not ha_entity_domain(probe, {"domain": p["domain"]}):
        return False
    return ha_version(probe, {"min": since})


def ha_event_seen(_probe: Probe, _p: dict[str, Any]) -> Answer:
    return None


# --- Homeframe's own records -------------------------------------------------


def _flag(value: Any) -> bool:
    """A store's `is_configured`: a property on every store today. Called as
    a method it raised, and every connection read "cannot tell" (Mealie,
    Music Assistant and Seerr all said "Found, not set up" while in use)."""
    return bool(value() if callable(value) else value)


def _record_configured(ctx: Any, record: str) -> Answer:
    if record == "mqtt":
        return _flag(ctx.mqtt_config.is_configured)
    if record == "frigate":
        return ctx.frigate_config.get() is not None
    if record == "music":
        return _flag(ctx.music_config.is_configured)
    if record == "overseerr":
        return _flag(ctx.overseerr_config.is_configured)
    if record == "mealie":
        return _flag(ctx.mealie_config.is_configured)
    if record == "immich":
        return bool(ctx.immich_config.url())
    if record == "proxy_signin":
        settings = ctx.proxy_signin.get()
        return bool(getattr(settings, "enabled", False))
    return None


def service_record(probe: Probe, p: dict[str, Any]) -> Answer:
    try:
        return _record_configured(probe.ctx, p["record"])
    except Exception:  # noqa: BLE001 - a broken record reads as "cannot tell"
        log.warning("feature_detect_record_failed", record=p["record"])
        return None


def _hooks(ctx: Any) -> dict[str, str]:
    hooks = getattr(ctx, "ha_hooks", None)
    return dict(hooks.get().scripts) if hooks is not None else {}


def _tv_car(_ctx: Any) -> bool:
    """A TV reads a car: its own car role or the one found for it (tv/defaults.py).
    Raises before the TV hub has opened its database: "cannot tell"."""
    from homeframe.tv import config as tv_config
    from homeframe.tv import defaults as tv_defaults
    from homeframe.tv import store as tv_store

    if tv_store._conn is None:  # noqa: SLF001
        raise RuntimeError("the TV hub has not opened its database")
    found = tv_defaults.found_entities()
    for row in tv_store.q("select config from tvs"):
        stored = json.loads(row["config"] or "{}")
        car = tv_config.effective_entities(stored.get("entities"), found).get("car") or {}
        if car.get("level") or car.get("range"):
            return True
    return False


def _window_car(ctx: Any) -> bool:
    """A published window board names its car's battery (models/dashboard.py)."""
    for board in ctx.dashboards.list_published():
        for page in board.pages:
            for widget in page.widgets:
                car = (widget.config or {}).get("car") if widget.type == "window" else None
                if isinstance(car, dict) and car.get("battery"):
                    return True
    return False


# The registry's setting keys are names for things the server keeps in
# several places; each resolves to the value it stands for.
_SETTINGS: dict[str, Callable[[Any], Any]] = {
    "ha.url": lambda ctx: ctx.ha_config.is_configured,
    "mqtt.frigate_prefix": lambda ctx: getattr(ctx.mqtt_config.get(), "frigate_prefix", None),
    "seasons.plex_url": lambda ctx: ctx.seasons.store.plex_url(),
    "plex.token": lambda ctx: ctx.seasons.store.plex_token(),
    "trusted_local_cidrs": lambda ctx: ctx.settings.trusted_local_cidrs,
    "trusted_proxy_ips": lambda ctx: ctx.settings.trusted_proxy_ips,
    "ha_hooks.scripts": _hooks,
    "panel.battery_care.switch": lambda ctx: any(
        getattr(p, "battery_care", "smart_plug") == "smart_plug" and p.charger_switch
        for p in ctx.panels.list()
    ),
    "panel.battery_care.builtin": lambda ctx: any(
        getattr(p, "battery_care", None) == "builtin" and _is_android(p)
        for p in ctx.panels.list()
    ),
    "voice_search_stt": lambda ctx: getattr(ctx.settings, "voice_search_stt", ""),
    "tv.car": _tv_car,
    "window.car.battery": _window_car,
}


def _is_android(panel: Any) -> bool:
    return getattr(getattr(panel, "android", None), "platform", None) == "android"


def setting_set(probe: Probe, p: dict[str, Any]) -> Answer:
    keys = p.get("keys") or p.get("any_keys") or []
    values: list[Answer] = []
    for key in keys:
        resolve = _SETTINGS.get(key)
        if resolve is None:
            values.append(None)
            continue
        try:
            values.append(bool(resolve(probe.ctx)))
        except Exception:  # noqa: BLE001
            values.append(None)
    known = [v for v in values if v is not None]
    if "any_keys" in p:
        return True if any(known) else (None if len(known) < len(values) else False)
    if len(known) < len(values):
        return None if all(known) else False
    return all(known)


def hook_set(probe: Probe, p: dict[str, Any]) -> Answer:
    return bool(_hooks(probe.ctx).get(p["hook"]))


def url_reachable(_probe: Probe, _p: dict[str, Any]) -> Answer:
    return None  # a live probe; never on page load


# --- screens ------------------------------------------------------------------


def screen_kind(probe: Probe, p: dict[str, Any]) -> Answer:
    if probe.screens is None:
        return None
    return any(s.get("kind") == p["kind"] for s in probe.screens)


_CAPABILITY_KIND = {"agent": "wall", "android_app": "tablet", "tv_screen_state": "tv"}
# The screen verdicts (core/screen_status.py) in which the device behind the
# screen is answering: "asleep" is a screen off on its schedule, and
# "attention" is a device that is talking about a problem of its own (a low
# battery, a frozen page), which its own row on Home already says.
_ANSWERING = frozenset({"working", "asleep", "attention"})


def _verdict(screen: dict[str, Any]) -> str:
    return str((screen.get("status") or {}).get("state") or "")


def screen_reports(probe: Probe, p: dict[str, Any]) -> Answer:
    """At least one screen of the kind is answering, by the one status source
    (/api/status's verdicts), whatever agent or app version it runs: the
    verdict already asks each device only what it can answer."""
    if probe.screens is None:
        return None
    capability = p["capability"]
    if capability == "fully":
        # A Fully tablet is a panel record of kind "fully"; the listing does
        # not say, so the panels are asked. None of them: not used, known.
        try:
            return any(getattr(p, "kind", None) == "fully" for p in probe.ctx.panels.list())
        except Exception:  # noqa: BLE001
            return None
    kind = _CAPABILITY_KIND.get(capability)
    if kind is None:
        return None
    mine = [_verdict(s) for s in probe.screens if s.get("kind") == kind]
    if any(v in _ANSWERING for v in mine):
        return True
    # Screens still being set up say nothing about the hardware yet.
    return False if any(v == "offline" for v in mine) else None


# --- people and rooms ----------------------------------------------------------


def _people(ctx: Any) -> list[Any]:
    try:
        return list(ctx.people.list())
    except Exception:  # noqa: BLE001
        return []


def _rooms(ctx: Any) -> list[Any]:
    try:
        return list(ctx.panels.list_rooms())
    except Exception:  # noqa: BLE001
        return []


def role_assigned(probe: Probe, p: dict[str, Any]) -> Answer:
    ctx, role = probe.ctx, p["role"]
    if role == "person.home_away":
        return ha_entity_domain(probe, {"domain": "person"})
    if role == "room.occupancy_sources":
        return any(r.occupancy_sources for r in _rooms(ctx))
    if role == "room.sleep.bed_entities":
        # The sleep service (sleep/service.py) holds which sensors are each
        # room's bed; not made here if nothing has made it yet.
        sleep = getattr(ctx, "_sleep", None)
        if sleep is None:
            return None
        return any(cfg.enabled and cfg.beds() for cfg in sleep.rooms().values())
    if role == "person.frigate_face_matched":
        return _face_matched(probe)
    if role in ("person.brief.travel_time", "person.brief.sleep_duration"):
        attr = role.rsplit(".", 1)[1]
        return any(
            getattr(getattr(person, "brief", None), attr, None)
            # Commutes are drive times too.
            or (attr == "travel_time" and getattr(getattr(person, "brief", None), "commutes", None))
            for person in _people(ctx)
        )
    if role == "person.where.area_sensor":
        return any(
            getattr(person.where, "watch", None) or getattr(person.where, "phone", None)
            for person in _people(ctx)
        )
    return None


# --- Frigate ---------------------------------------------------------------------


def _face_names(probe: Probe) -> set[str] | None:
    """The names in Frigate's face library, case-folded, as the client last read
    them (frigate/client.py `face_names`); None before a read."""
    names = getattr(getattr(probe.ctx, "frigate", None), "face_names", None)
    if not isinstance(names, (list, tuple, set, frozenset)):
        return None
    return {str(name).strip().casefold() for name in names if str(name).strip()}


def _face_matched(probe: Probe) -> Answer:
    """Somebody in the household is a face Frigate knows: the name each person is
    matched by (models/person.py `frigate_face_of`: their own face name, else
    `person.alex` is `alex`) is in Frigate's face library. Before the library
    has been read, a face name set by hand is taken at its word."""
    from homeframe.models.person import frigate_face_of, person_id_for

    records = {getattr(p, "id", None): p for p in _people(probe.ctx)}
    entities = _entities(probe, "person") or []
    ids = {e.entity_id for e in entities} | {
        p.entity_id for p in records.values()
        if str(getattr(p, "entity_id", "") or "").startswith("person.")
    }
    wanted = {frigate_face_of(entity_id, records.get(person_id_for(entity_id)))
              for entity_id in ids}
    # A kid profile has no person entity: only its own face name.
    wanted |= {p.frigate_face.strip().casefold() for p in records.values()
               if getattr(p, "frigate_face", None) and not getattr(p, "entity_id", "")}
    library = _face_names(probe)
    if library is None:
        return True if any(getattr(p, "frigate_face", None) for p in records.values()) else None
    return bool(wanted & library)



def frigate_config(probe: Probe, p: dict[str, Any]) -> Answer:
    """`path` in Frigate's own config is set, from the copy the client keeps
    of its last /api/config read. None before one has been read."""
    raw = getattr(getattr(probe.ctx, "frigate", None), "config_raw", None)
    if not isinstance(raw, dict):
        return None
    value: Any = raw
    for part in str(p["path"]).split("."):
        if not isinstance(value, dict):
            return False
        value = value.get(part)
    return bool(value)


def frigate_api(probe: Probe, p: dict[str, Any]) -> Answer:
    if p["endpoint"] == "/api/faces":
        # The face library has somebody in it (Frigate's own training folder,
        # unnamed attempts, does not count: the client leaves it out).
        names = _face_names(probe)
        return None if names is None else bool(names)
    if p["endpoint"] != "/api/config":
        return None
    cached = probe.ctx.frigate.cached_cameras()
    return None if cached is None else True


# --- the request and the server ----------------------------------------------------


def request_header(probe: Probe, p: dict[str, Any]) -> Answer:
    """The admin's own request carries `header`. Only ever True or None: the
    page may be open on the home network, straight to the port, which says
    nothing about a proxy in front for everyone else."""
    if probe.request is None:
        return None
    return True if probe.request.headers.get(p["header"]) else None


# How long a sign of remote access is believed: a house that last opened
# Homeframe from outside a week ago still has its proxy.
PROXY_EVIDENCE_S = 7 * 24 * 3600


def proxy_seen(probe: Probe, p: dict[str, Any]) -> Answer:
    """A request arrived through a trusted proxy recently (core/forwarded.py's
    ProxyEvidence): `what` is proxied, https or signed_in. Never False: not
    having seen one is not knowing, not a failure."""
    evidence = getattr(probe.ctx, "proxy_evidence", None)
    if evidence is None:
        return None
    return True if evidence.seen(p["what"], PROXY_EVIDENCE_S) else None


def _served_over_https(probe: Probe) -> Answer:
    """This request reached Homeframe over https: the scheme is the
    forwarded one only when a trusted proxy said so (core/forwarded.py), so a
    client's own X-Forwarded-Proto is not believed. Plain http is the home
    network's own way in, not proof there is no https outside: None."""
    if probe.request is None:
        return None
    return True if probe.request.url.scheme in ("https", "wss") else None


def _is_name(host: str) -> bool:
    host = host.strip().lower().lstrip("*.")
    if not host or host in ("localhost",) or host.endswith((".local", ".lan", ".home.arpa")):
        return False
    if host.replace(".", "").isdigit() or ":" in host:
        return False  # an IPv4 or IPv6 address
    return "." in host


def _public_address_set(probe: Probe) -> Answer:
    """A domain name is among the names Homeframe answers to (Setup → Network).
    None when there is none: an install may use a tunnel without naming it."""
    hosts = list(getattr(probe.ctx.settings, "allowed_hosts_list", None) or [])
    return True if any(_is_name(h) for h in hosts) else None


def _satellite_has_area(probe: Probe) -> Answer:
    satellites = _entities(probe, "assist_satellite")
    if satellites is None:
        return None
    return any(getattr(e, "area_id", None) for e in satellites)


def _adb_connected(probe: Probe) -> Answer:
    """A tablet's ADB answered the server's last check (panels/android.py).
    Only True or None: an ADB that did not answer this time is the installer's
    to say, and the tablet keeps working without it."""
    for panel in probe.ctx.panels.list():
        if getattr(getattr(panel, "android", None), "adb_reachable", None) is True:
            return True
    return None


# Frigate's events: one on the bus in the last day says they reach Homeframe.
FRIGATE_HEARD_S = 24 * 3600


def _frigate_heard(probe: Probe) -> Answer:
    heard = getattr(probe.ctx.mqtt, "heard", None)
    prefix = getattr(probe.ctx.mqtt_config.get(), "frigate_prefix", None) or "frigate"
    if not isinstance(heard, dict):
        return None
    at = heard.get(prefix)
    return True if at is not None and time.time() - at <= FRIGATE_HEARD_S else None


def _charge_limit_on(probe: Probe) -> Answer:
    """The tablet's own charge limit, as the server last found it over ADB
    (panels/charge_limit.py): on for a tablet that uses it, or it cannot be
    set ("unsupported": a brand Homeframe does not know)."""
    found: list[str] = []
    for panel in probe.ctx.panels.list():
        if getattr(panel, "battery_care", None) != "builtin" or not _is_android(panel):
            continue
        state = getattr(panel.android, "charge_limit", None)
        if state:
            found.append(state)
    if "on" in found:
        return True
    return False if "unsupported" in found else None


def _vehicle_found(probe: Probe) -> Answer:
    """Home Assistant has a car with a battery or range Homeframe can show
    (ha/vehicles.py), from whichever integration."""
    from homeframe.ha import vehicles

    if _registry(probe) is None:
        return None
    return any(car.battery or car.range for car in vehicles.discover(probe.ctx.registry))


def _integration_tokens(ctx: Any) -> list[Any]:
    return [t for t in ctx.api_tokens.list() if t.scope == "integration"]


_SERVER_CHECKS: dict[str, Callable[[Probe], Answer]] = {
    "rooms_synced_from_areas": lambda probe: bool(_rooms(probe.ctx)),
    "integration_token_issued": lambda probe: bool(_integration_tokens(probe.ctx)),
    "integration_called_recently": lambda probe: any(
        t.last_used_at for t in _integration_tokens(probe.ctx)
    ),
    "plex_feed_rows_recent": lambda probe: (
        True if probe.ctx.plex_rows.publisher_fresh() else None
    ),
    "mqtt_connected": lambda probe: bool(getattr(probe.ctx.mqtt, "connected", False)),
    "satellite_has_area": lambda probe: _satellite_has_area(probe),
    "adb_connected": lambda probe: _adb_connected(probe),
    "frigate_mqtt_message_seen": lambda probe: _frigate_heard(probe),
    "webrtc_negotiates": lambda probe: (
        True if getattr(probe.ctx.frigate, "_webrtc_path", None) else None
    ),
    "charge_limit_on": lambda probe: _charge_limit_on(probe),
    "vehicle_found": lambda probe: _vehicle_found(probe),
    "served_over_https": lambda probe: _served_over_https(probe),
    "public_address_set": lambda probe: _public_address_set(probe),
    # Homeframe's own sources (standalone/hub.py).
    "local_calendars_set": lambda probe: any(
        not c.by_account for c in probe.ctx.local.config().calendars
    ),
    "local_calendars_answering": lambda probe: _local_calendars_answering(probe),
    "local_weather_set": lambda probe: probe.ctx.local.config().weather is not None,
    "local_weather_answering": lambda probe: probe.ctx.local.weather_now() is not None,
    "local_lists": lambda probe: bool(probe.ctx.local.config().lists),
    "local_weather_service_set": lambda probe: _local_weather_service(probe) is not None,
    "local_weather_service_answering": lambda probe: _local_weather_service_answering(probe),
    "local_accounts_set": lambda probe: bool(probe.ctx.local.config().accounts),
    "local_accounts_answering": lambda probe: _local_accounts_answering(probe),
    "allowed_hosts_has_ipv4": lambda probe: any(
        host.replace(".", "").isdigit() for host in probe.ctx.settings.allowed_hosts_list
    ),
}


def _local_calendars_answering(probe: Probe) -> Answer:
    """Every calendar link has been read, and none is failing outright."""
    local = probe.ctx.local
    states = [
        local.feed_status(c.id)["state"] for c in local.config().calendars if not c.by_account
    ]
    if not states or "pending" in states:
        return None
    return "failed" not in states


def _local_weather_service(probe: Probe) -> str | None:
    """The weather service chosen instead of Open-Meteo, if one is."""
    place = probe.ctx.local.config().weather
    if place is None or place.provider == "open_meteo":
        return None
    return place.provider


def _local_weather_service_answering(probe: Probe) -> Answer:
    """The chosen service gave the forecast now showing (not Open-Meteo standing in)."""
    chosen = _local_weather_service(probe)
    if chosen is None or probe.ctx.local.weather_now() is None:
        return None
    return probe.ctx.local.weather_from == chosen


def _local_accounts_answering(probe: Probe) -> Answer:
    """Every account still signed in, and its calendars read without failing outright."""
    local = probe.ctx.local
    config = local.config()
    if not config.accounts:
        return None
    if any(local.account_errors.get(a.id) == "signed_out" for a in config.accounts):
        return False
    states = [local.feed_status(c.id)["state"] for c in config.calendars if c.by_account]
    if not states or "pending" in states:
        return None
    return "failed" not in states


def server_check(probe: Probe, p: dict[str, Any]) -> Answer:
    check = _SERVER_CHECKS.get(p["check"])
    if check is None:
        return None
    try:
        return check(probe)
    except Exception:  # noqa: BLE001
        log.warning("feature_server_check_failed", check=p["check"])
        return None


def manual(_probe: Probe, _p: dict[str, Any]) -> Answer:
    return None


def any_of(probe: Probe, p: dict[str, Any]) -> Answer:
    answers = [run(probe, check) for check in p["checks"]]
    if any(a is True for a in answers):
        return True
    return None if any(a is None for a in answers) else False


def all_of(probe: Probe, p: dict[str, Any]) -> Answer:
    answers = [run(probe, check) for check in p["checks"]]
    if any(a is False for a in answers):
        return False
    return None if any(a is None for a in answers) else True


METHODS: dict[str, Method] = {
    "ha_connected": ha_connected,
    "ha_version": ha_version,
    "ha_integration": ha_integration,
    "ha_entity_domain": ha_entity_domain,
    "ha_device_class": ha_device_class,
    "ha_entity_pattern": ha_entity_pattern,
    "ha_service": ha_service,
    "ha_event_seen": ha_event_seen,
    "service_record": service_record,
    "setting_set": setting_set,
    "hook_set": hook_set,
    "url_reachable": url_reachable,
    "screen_kind": screen_kind,
    "screen_reports": screen_reports,
    "role_assigned": role_assigned,
    "frigate_config": frigate_config,
    "frigate_api": frigate_api,
    "request_header": request_header,
    "proxy_seen": proxy_seen,
    "server_check": server_check,
    "manual": manual,
    "any_of": any_of,
    "all_of": all_of,
}


def run(probe: Probe, check: dict[str, Any]) -> Answer:
    method = METHODS.get(check.get("method", ""))
    if method is None:
        log.warning("feature_detect_unknown_method", method=check.get("method"))
        return None
    try:
        return method(probe, check)
    except Exception:  # noqa: BLE001 - one broken detector must not blank the page
        log.warning("feature_detect_failed", method=check.get("method"))
        return None


# --- a dependency's state ----------------------------------------------------------

# The status board's keys (core/dependency_status.py on graceful-degrade) and
# the registry dependency each one reports on. Explicit, because they differ
# ("mqtt" is the broker, "speakers" the address speakers fetch sounds from);
# tests/unit/test_feature_detect.py checks every one names a real dependency.
BOARD_TO_DEPENDENCY: dict[str, str] = {
    "home_assistant": "home_assistant",
    "mqtt": "mqtt_broker",
    "speakers": "speaker_address",
    "immich": "immich",
    "frigate": "frigate",
    "overseerr": "overseerr",
    "music_assistant": "music_assistant",
    "phone_notifications": "ha_companion_app",
}
_BOARD_KEYS = {dep: board for board, dep in BOARD_TO_DEPENDENCY.items()}


@dataclass(frozen=True)
class DependencyState:
    id: str
    state: str
    # False when a stage could not be told from here: the state is the last
    # stage that passed, not a failure.
    checked: bool = True
    message: str = ""
    fix: str = ""
    since: float | None = None
    # False when the registry has no way to tell whether it exists (no `found`
    # stage) and it is not set up: the admin says "Not set up", never "Found".
    presence_known: bool = True

    @property
    def usable(self) -> bool:
        return self.state in USABLE

    def public(self) -> dict[str, Any]:
        out: dict[str, Any] = {"id": self.id, "state": self.state, "checked": self.checked}
        if not self.presence_known:
            out["presence_known"] = False
        if self.message:
            out["message"] = self.message
        if self.fix:
            out["fix"] = self.fix
        if self.since is not None:
            out["since"] = self.since
        return out


_FAIL_STATE = {"found": "missing", "configured": "found", "working": "not_working"}
_PASS_STATE = {"found": "found", "configured": "configured", "working": "working"}


def evaluate(probe: Probe, dep_id: str, detect: dict[str, dict[str, Any]]) -> DependencyState:
    reached: str | None = None  # the last stage known to pass
    previous: Answer = True  # an absent stage passes when the one before passed
    checked = True
    for stage in ("found", "configured", "working"):
        check = detect.get(stage)
        answer = previous if check is None else run(probe, check)
        if answer is False:
            if not checked:
                # A failure after a stage nobody could check says nothing about
                # the stages before it: stop at what is known.
                break
            # Not set up, and nothing could say it exists: "found" would claim
            # something nobody saw (a reverse proxy on a fresh install).
            unseen = stage == "configured" and detect.get("found") is None
            return _with_board(
                probe, DependencyState(dep_id, _FAIL_STATE[stage], presence_known=not unseen)
            )
        if answer is None:
            checked = False
        else:
            reached = stage
        previous = answer
    state = _PASS_STATE[reached] if reached else "missing"
    return _with_board(probe, DependencyState(dep_id, state, checked=checked))


def _with_board(probe: Probe, found: DependencyState) -> DependencyState:
    """The status board knows what a live check found since: a configured
    service that stopped answering is "not working", with its own words."""
    board = getattr(probe.ctx, "status", None)
    if board is None or not hasattr(board, "get"):
        return found
    status = board.get(_BOARD_KEYS.get(found.id, found.id))
    if status is None:
        return found
    if status.state == "degraded" and found.state in USABLE:
        return DependencyState(
            found.id, "not_working", True, status.message, status.fix, status.since
        )
    if status.state == "ok" and found.state == "configured":
        return DependencyState(found.id, "working", True, status.message, status.fix, status.since)
    if status.state == "needs" and found.state in USABLE:
        return DependencyState(found.id, "found", True, status.message, status.fix, status.since)
    return found


def dependency_states(probe: Probe, registry: Registry) -> dict[str, DependencyState]:
    return {dep.id: evaluate(probe, dep.id, dep.detect) for dep in registry.dependencies.values()}


def dependency(registry: Registry, dep_id: str) -> Dependency:
    return registry.dependencies[dep_id]
