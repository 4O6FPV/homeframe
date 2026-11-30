"""Feature detection against a real house's shape (anonymised), and its invariants.

The admin told a house that used everything it had that half of it was "not
working" (2026-11-29): Pi wall screens and tablets that were working, a reverse
proxy, HTTPS and single sign-on in use at that very moment, a bed sensor, phone
notifications, Seerr, Mealie and Music Assistant all in use. Each was a detector
reading the wrong thing:

- the screen verdict is `working`, the detector asked for `ok`;
- every store's `is_configured` is a property, and calling it raised;
- Home Assistant's entity registry list has no device class (it is in the
  state), so no bed or presence sensor was ever found;
- the admin page asking may be open at home, so "this request did not come
  through the proxy" was read as "the proxy is broken";
- the tablets keep their own charge limit; the smart plug is the other way.

This file is that house, with its names taken out, and what it must read.
"""

from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any

import pytest

from homeframe.api.features import _attention, _broken_needs, in_sentence
from homeframe.core.forwarded import ProxyEvidence
from homeframe.features import detect, registry
from homeframe.features.gates import feature_state, need_state
from tests.unit.test_feature_detect import FakeRegistry, entity, fake_ctx


def _entity(entity_id: str, platform: str = "", device_class: str | None = None,
            area_id: str | None = None) -> SimpleNamespace:
    found = entity(entity_id, platform=platform, device_class=device_class)
    found.area_id = area_id
    return found


def _screen(screen_id: str, kind: str, state: str, source: str = "panel") -> dict[str, Any]:
    return {"id": screen_id, "kind": kind, "source": source, "name": screen_id.title(),
            "status": {"state": state, "word": state.title(), "tone": "ok", "detail": "",
                       "seen": "2026-11-29T18:31:00+00:00"}}


# The house's screens as /api/status listed them: three Pis on agent 0.3.x,
# two tablets, four TVs mostly asleep, an e-ink display low on battery.
SCREENS = [
    _screen("kitchen", "wall", "working"),
    _screen("bedroom", "wall", "working"),
    _screen("desk", "wall", "working"),
    _screen("bedside", "tablet", "working"),
    _screen("lounge_tablet", "tablet", "working"),
    _screen("office", "tv", "asleep", "tv"),
    _screen("lounge", "tv", "asleep", "tv"),
    _screen("bedroom_tv", "tv", "working", "tv"),
    _screen("garage", "tv", "asleep", "tv"),
    _screen("entry", "eink", "attention", "eink"),
]


def _tablet(panel_id: str) -> SimpleNamespace:
    return SimpleNamespace(
        id=panel_id, kind="agent", charger_switch=None, battery_care="builtin",
        android=SimpleNamespace(platform="android", charge_limit="on", adb_reachable=True),
    )


def _pi(panel_id: str) -> SimpleNamespace:
    return SimpleNamespace(id=panel_id, kind="agent", charger_switch=None,
                           battery_care="builtin", android=None)


class Board:
    """The status board as the slow re-probes leave it: every service answering."""

    def __init__(self, ok: set[str]) -> None:
        self._ok = ok

    def get(self, key: str) -> Any:
        if key in self._ok:
            return SimpleNamespace(state="ok", message="", fix="", since=1.0)
        return None


def house(**over: Any) -> SimpleNamespace:
    entities = [
        _entity("person.alex"), _entity("person.sam"),
        _entity("sensor.alex_phone_battery", platform="mobile_app"),
        _entity("binary_sensor.bed_presence_occupied_either", platform="esphome",
                device_class="occupancy", area_id="bedroom"),
        _entity("binary_sensor.bedroom_radar_occupancy", platform="esphome",
                device_class="occupancy", area_id="bedroom"),
        _entity("binary_sensor.hall_motion", device_class="motion", area_id="hall"),
        _entity("assist_satellite.kitchen_voice", platform="esphome", area_id="kitchen"),
        _entity("assist_satellite.office_voice", platform="esphome", area_id="office"),
        _entity("switch.lamp"),
        _entity("weather.home"), _entity("calendar.family"), _entity("todo.shopping"),
        _entity("sensor.alex_work_travel_time", platform="waze_travel_time"),
        _entity("stt.local_whisper", platform="wyoming"),
        _entity("camera.front", platform="frigate"),
        _entity("sensor.broker_uptime", platform="mqtt"),
    ]
    reg = FakeRegistry(entities)
    reg.services = {
        "notify": frozenset({"mobile_app_alex_phone", "mobile_app_sam_phone", "notify"}),
        "weather": frozenset({"get_forecasts"}),
        "calendar": frozenset({"get_events", "create_event"}),
        "todo": frozenset({"get_items", "add_item"}),
    }
    configured = SimpleNamespace(is_configured=True, get=lambda: None)
    sleep = SimpleNamespace(rooms=lambda: {"bedroom": SimpleNamespace(
        enabled=True, beds=lambda: ["binary_sensor.bed_presence_occupied_either"])})
    ctx = fake_ctx(
        mqtt_config=SimpleNamespace(is_configured=True,
                                    get=lambda: SimpleNamespace(frigate_prefix="frigate")),
        music_config=configured,
        overseerr_config=configured,
        mealie_config=configured,
        frigate_config=SimpleNamespace(is_configured=True, get=lambda: SimpleNamespace()),
        frigate=SimpleNamespace(
            cached_cameras=lambda: [object()],
            config_raw={"go2rtc": {"streams": {"front": ["rtsp://camera"]}},
                        "mqtt": {"enabled": True}, "face_recognition": {"enabled": False}},
            _webrtc_path="/api/go2rtc/webrtc",
        ),
        mqtt=SimpleNamespace(connected=True, heard={"frigate": time.time() - 60}),
        panels=SimpleNamespace(
            list=lambda: [_pi("kitchen"), _pi("bedroom"), _pi("desk"),
                          _tablet("bedside"), _tablet("lounge_tablet")],
            list_rooms=lambda: [SimpleNamespace(occupancy_sources=["x"])],
        ),
        settings=SimpleNamespace(
            trusted_local_cidrs="", trusted_proxy_ips="proxy",
            allowed_hosts_list=["homeframe.example.org", "10.1.2.3"],
            voice_search_stt="stt.local_whisper",
        ),
        proxy_signin=SimpleNamespace(get=lambda: SimpleNamespace(enabled=True)),
        status=Board({"overseerr", "music_assistant", "frigate", "immich", "mqtt"}),
    )
    ctx.registry = reg
    ctx._sleep = sleep
    for key, value in over.items():
        setattr(ctx, key, value)
    return ctx


def states(ctx: SimpleNamespace, request: Any = None) -> dict[str, detect.DependencyState]:
    probe = detect.Probe(ctx=ctx, request=request, screens=SCREENS)
    return detect.dependency_states(probe, registry.load())


# What this house has, and what each must read. A dependency with no live
# check of its own reads "working" once it is set up (detect.py's stage rule).
EXPECTED = {
    "raspberry_pi": "working",
    "android_tablet": "working",
    "android_tv": "working",
    "hdmi_cec": "working",
    "ha_companion_app": "working",
    "bed_sensor": "working",
    "mmwave": "working",
    "assist_satellite": "working",
    "go2rtc": "working",
    "frigate_events_mqtt": "working",
    "music_assistant": "working",
    "overseerr": "working",
    "mealie": "configured",
    "builtin_charge_limit": "working",
    "adb_debugging": "working",
    "voice_pipeline": "working",
}


@pytest.mark.parametrize(("dep_id", "want"), sorted(EXPECTED.items()))
def test_what_this_house_uses_reads_as_in_use(dep_id: str, want: str) -> None:
    assert states(house())[dep_id].state == want


def test_nothing_in_this_house_reads_not_working() -> None:
    broken = {k: v.state for k, v in states(house()).items() if v.state == "not_working"}
    assert broken == {}


def test_a_legacy_kiosk_the_house_does_not_use_is_known_missing() -> None:
    found = states(house())["fully_kiosk"]
    assert (found.state, found.checked) == ("missing", True)


# --- remote access -------------------------------------------------------------


def test_remote_access_opened_at_home_is_not_checked_rather_than_broken() -> None:
    lan = SimpleNamespace(headers={}, url=SimpleNamespace(scheme="http"))
    found = states(house(), lan)
    for dep_id in ("reverse_proxy", "tls_domain", "forward_auth"):
        assert found[dep_id].state != "not_working", dep_id
        assert found[dep_id].checked is False, dep_id


def test_remote_access_seen_through_the_proxy_reads_working_even_from_home() -> None:
    evidence = ProxyEvidence()
    evidence.note_proxied({"headers": [(b"x-forwarded-proto", b"https")]})
    evidence.note_signed_in()
    lan = SimpleNamespace(headers={}, url=SimpleNamespace(scheme="http"))
    found = states(house(proxy_evidence=evidence), lan)
    assert {d: found[d].state for d in ("reverse_proxy", "tls_domain", "forward_auth")} == {
        "reverse_proxy": "working", "tls_domain": "working", "forward_auth": "working",
    }


# --- features ------------------------------------------------------------------


def _feature_states(ctx: SimpleNamespace) -> dict[str, str]:
    reg = registry.load()
    probe = detect.Probe(ctx=ctx, screens=SCREENS)
    deps = detect.dependency_states(probe, reg)
    return {
        f.id: feature_state([need_state(probe, n, deps) for n in f.needs])
        for f in reg.features.values()
    }


@pytest.mark.parametrize(
    "feature_id",
    ["battery_care", "seasons", "intercom", "wall_screens", "tablet_app", "sleep_detection",
     "meal_plan", "music", "requests", "voice_search", "cameras", "camera_popups"],
)
def test_features_this_house_uses_are_ready(feature_id: str) -> None:
    ctx = house(seasons=SimpleNamespace(store=SimpleNamespace(
        plex_url=lambda: "http://plex", plex_token=lambda: "t")))
    assert _feature_states(ctx)[feature_id] == "ready"


def test_battery_care_by_smart_plug_alone_is_ready_too() -> None:
    plugged = SimpleNamespace(id="t", kind="agent", charger_switch="switch.lamp",
                              battery_care="smart_plug",
                              android=SimpleNamespace(platform="android", charge_limit=None,
                                                      adb_reachable=None))
    ctx = house(panels=SimpleNamespace(list=lambda: [plugged], list_rooms=lambda: []))
    assert _feature_states(ctx)["battery_care"] == "ready"


def test_a_healthy_house_has_nothing_that_needs_attention() -> None:
    reg = registry.load()
    probe = detect.Probe(ctx=house(), screens=SCREENS)
    deps = detect.dependency_states(probe, reg)
    for f in reg.features.values():
        assert _broken_needs(reg, [need_state(probe, n, deps) for n in f.needs]) == [], f.id


# --- invariants -------------------------------------------------------------------

_SCREEN_KIND = {"raspberry_pi": "wall", "android_tablet": "tablet", "android_tv": "tv",
                "eink_device": "eink", "hdmi_cec": "tv"}


@pytest.mark.parametrize("dep_id", sorted(_SCREEN_KIND))
@pytest.mark.parametrize("verdict", ["working", "asleep", "attention"])
def test_every_screen_of_a_kind_answering_means_its_hardware_is_not_broken(
    dep_id: str, verdict: str
) -> None:
    kind = _SCREEN_KIND[dep_id]
    screens = [_screen(f"{kind}{i}", kind, verdict) for i in range(3)]
    reg = registry.load()
    found = detect.evaluate(detect.Probe(ctx=house(), screens=screens), dep_id,
                            reg.dependencies[dep_id].detect)
    assert found.state != "not_working"


def test_hardware_is_not_working_only_when_every_screen_of_it_is_offline() -> None:
    reg = registry.load()
    offline = [_screen("kitchen", "wall", "offline"), _screen("desk", "wall", "offline")]
    found = detect.evaluate(detect.Probe(ctx=house(), screens=offline), "raspberry_pi",
                            reg.dependencies["raspberry_pi"].detect)
    assert found.state == "not_working"


@pytest.mark.parametrize("dep_id", ["reverse_proxy", "tls_domain", "forward_auth"])
def test_remote_access_is_never_not_working_from_inside(dep_id: str) -> None:
    """Whatever the request in hand: the server cannot see the internet side."""
    for request in (None, SimpleNamespace(headers={}, url=SimpleNamespace(scheme="http"))):
        for ctx in (house(), fake_ctx()):
            reg = registry.load()
            found = detect.evaluate(detect.Probe(ctx=ctx, request=request), dep_id,
                                    reg.dependencies[dep_id].detect)
            assert found.state != "not_working"


# --- the words ------------------------------------------------------------------


def test_a_broken_dependency_names_what_it_stops_what_is_wrong_and_what_to_do() -> None:
    reg = registry.load()
    broken = detect.DependencyState("mqtt_broker", "not_working", True,
                                    "The broker refused the sign-in.", "Check the password.")
    row = _attention(reg, "mqtt_broker", [reg.features["camera_popups"]], broken)
    assert row["text"] == "Camera popups can't work right now"
    assert row["detail"] == "The broker refused the sign-in. Check the password."
    assert "has stopped" not in row["text"]


def test_dependency_names_read_as_part_of_a_sentence() -> None:
    plug = "A smart plug for the tablet's charger"
    assert in_sentence(plug) == "a smart plug for the tablet's charger"
    assert in_sentence("Home Assistant") == "Home Assistant"
    sso = "Single sign-on (Authelia, Authentik)"
    assert in_sentence(sso) == "single sign-on (Authelia, Authentik)"


def test_a_service_list_that_leaves_out_a_domain_does_not_break_weather_or_calendars() -> None:
    """The admin crawl's mock Home Assistant lists services without weather or
    calendar; the version rule decides those, so nothing reads "not working"."""
    ctx = house()
    ctx.registry.services = {"notify": frozenset({"mobile_app_alex_phone"})}
    found = states(ctx)
    assert found["ha_weather"].state == "working"
    assert found["ha_calendar"].state == "working"
    assert found["ha_companion_app"].state == "working"
    ctx.registry.services = {"notify": frozenset({"notify"})}
    assert states(ctx)["ha_companion_app"].state == "found"
