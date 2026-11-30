"""The computed dependency statuses (core/degraded_checks.py)."""

from __future__ import annotations

from types import SimpleNamespace

from homeframe.core import degraded_checks as checks


class Registry:
    is_synced = True

    def __init__(self, domains: dict[str, list[str]]) -> None:
        self._domains = domains

    def search(self, domains):
        return [SimpleNamespace(entity_id=e) for d in domains for e in self._domains.get(d, [])]


def ctx(hosts: str = "", speakers: bool = True) -> SimpleNamespace:
    settings = SimpleNamespace(
        port=8080, allowed_hosts_list=[h for h in hosts.split(",") if h])
    registry = Registry({"media_player": ["media_player.kitchen"]} if speakers else {})
    return SimpleNamespace(settings=settings, registry=registry)


def test_speakers_without_a_plain_address_say_what_to_add(monkeypatch):
    monkeypatch.setattr(checks, "_lan_address", lambda: "192.0.2.7")
    found = checks.speakers_status(ctx("homeframe.example.com"))
    assert found.state == "needs"
    assert found.message.startswith("Speakers can't reach Homeframe")
    assert "Add 192.0.2.7:8080" in found.fix and found.help == "speaker-address"


def test_an_ip_in_allowed_hosts_is_enough():
    assert checks.speakers_status(ctx("homeframe.example.com,192.0.2.7:8080")).state == "ok"


def test_a_house_without_speakers_is_not_nagged():
    assert checks.speakers_status(ctx("", speakers=False)).state == "off"


# --- why a feature is empty -------------------------------------------------------

def person(pid, *, where=False, face=None, travel=None):
    return SimpleNamespace(
        id=pid, display_name=pid.title(), frigate_face=face,
        where=SimpleNamespace(configured=where),
        brief=SimpleNamespace(travel_time=travel, sleep_duration=None))


def house(people, *, mqtt=True, face_recognition=None, states=None, registry=()):
    reg = SimpleNamespace(is_synced=True,
                          get_entity=lambda e: SimpleNamespace() if e in registry else None)
    return SimpleNamespace(
        people=SimpleNamespace(list=lambda: people),
        mqtt_config=SimpleNamespace(is_configured=mqtt), mqtt=SimpleNamespace(connected=mqtt),
        frigate=SimpleNamespace(face_recognition=face_recognition),
        registry=reg, states=SimpleNamespace(get=lambda e: (states or {}).get(e)))


def test_a_person_without_a_presence_source_is_named():
    found = checks.room_presence(house([person("alex", where=True), person("sam")]))
    assert found.state == "needs" and found.message.startswith("Sam has no presence source")
    assert checks.room_presence(house([person("sam")])) is None, "not in use: not nagged"


def test_greetings_without_face_recognition_say_so():
    found = checks.greeting_by_name(house([person("alex", face="alex")], face_recognition=False))
    assert found.state == "needs" and "face recognition" in found.message
    found = checks.greeting_by_name(house([person("alex", face="alex")], mqtt=False))
    assert found.state == "needs" and found.message.startswith("Needs MQTT")


def test_a_brief_line_that_drops_out_is_named():
    people = [person("alex", travel="sensor.alex_commute")]
    found = checks.morning_brief(house(
        people, registry=("sensor.alex_commute",),
        states={"sensor.alex_commute": {"state": "unavailable"}}))
    assert found.state == "degraded" and "Alex's leave-by line" in found.message
    assert checks.morning_brief(house(people)).message.endswith("is not in Home Assistant).")
    ok = checks.morning_brief(house(people, registry=("sensor.alex_commute",),
                                    states={"sensor.alex_commute": {"state": "23"}}))
    assert ok.state == "ok"


def test_a_tablet_without_a_charge_limit_homeframe_knows_says_not_supported():
    def tablet(pid, care, limit, maker):
        return SimpleNamespace(id=pid, name=pid.title(), battery_care=care, platform="android",
                               android=SimpleNamespace(charge_limit=limit, manufacturer=maker))

    panels = [tablet("hall", "builtin", "unsupported", "lenovo"),
              tablet("den", "builtin", "on", "samsung"), tablet("loft", "plug", "unsupported", "")]
    found = checks.battery_care(SimpleNamespace(panels=SimpleNamespace(list=lambda: panels)))
    assert found.state == "needs" and found.message.startswith("Not supported: Hall (lenovo)")
    assert "smart plug" in found.fix
    none = SimpleNamespace(panels=SimpleNamespace(list=lambda: panels[1:]))
    assert checks.battery_care(none) is None
