"""The doorbell rings, with no automation (moments/doorbell.py, #142), as a
call on the screens (#135; the call itself is in test_intercom.py)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from homeframe.moments import doorbell as bell_mod
from homeframe.moments.doorbell import (
    Doorbell,
    DoorbellMoment,
    PersonView,
    TvView,
    camera_for,
    discover,
    plan,
    pressed,
    who_is_there,
)


def entity(entity_id, name="", *, area=None, device=None, device_class=None, disabled=False):
    return SimpleNamespace(
        entity_id=entity_id, domain=entity_id.split(".", 1)[0], name=name, area_id=area,
        device_id=device, device_class=device_class, disabled=disabled,
    )


# --- finding it ------------------------------------------------------------------


def test_an_event_doorbell_is_found_with_the_camera_on_its_device() -> None:
    found = discover([
        entity("event.g4_doorbell_ring", "G4 Doorbell", area="porch", device="d1",
               device_class="doorbell"),
        entity("binary_sensor.g4_doorbell_doorbell", "G4 Doorbell", area="porch", device="d1"),
        entity("binary_sensor.g4_doorbell_motion", "Motion", device="d1", device_class="motion"),
        entity("camera.g4_doorbell_high", "G4 Doorbell High", area="porch", device="d1"),
        entity("camera.garden", "Garden", area="garden"),
    ])
    # One per device, the event first; its motion is not a press.
    assert found == [Doorbell("event.g4_doorbell_ring", "G4 Doorbell", "porch", "g4_doorbell_high")]


def test_a_sensor_named_for_a_doorbell_finds_its_camera_by_name() -> None:
    found = discover([
        entity("binary_sensor.front_door_ding", "Front Door Ding"),
        entity("binary_sensor.front_door", "Front Door", device_class="door"),
        entity("camera.front_door", "Front Door"),
        entity("camera.front", "Front"),
    ])
    assert [(b.entity_id, b.camera) for b in found] == [("binary_sensor.front_door_ding",
                                                         "front_door")]
    assert found[0].place == "the front door"
    assert found[0].key == "doorbell-front_door_ding"


def test_frigates_own_name_wins_for_the_screens() -> None:
    bell = entity("event.front_door_doorbell", "Front Door Doorbell", area="hall",
                  device_class="doorbell")
    cams = [entity("camera.front_door_camera", "Front Door Camera", area="hall")]
    assert camera_for(bell, cams) == "front_door_camera"
    assert camera_for(bell, cams, ["front_door", "garden"]) == "front_door"
    # A camera elsewhere and nothing named like it: the words alone.
    assert camera_for(bell, [entity("camera.garden", area="garden")]) == ""


def test_the_admin_can_name_the_doorbells_and_a_camera() -> None:
    entities = [
        entity("event.front_door_doorbell", "Front Door Doorbell", device_class="doorbell"),
        entity("input_button.ring", "Ring"),
        entity("binary_sensor.gate_button", "Gate"),
    ]
    found = discover(entities, only=["binary_sensor.gate_button"],
                     cameras_set={"binary_sensor.gate_button": "drive"})
    assert [(b.entity_id, b.camera) for b in found] == [("binary_sensor.gate_button", "drive")]


def test_the_admin_can_set_the_speaker_at_a_door() -> None:
    entities = [
        entity("event.front_door_doorbell", "Front Door Doorbell", device_class="doorbell"),
        entity("event.back_door_doorbell", "Back Door Doorbell", device_class="doorbell"),
    ]
    found = discover(entities, speakers_set={"event.front_door_doorbell": "media_player.porch"})
    assert [(b.entity_id, b.speaker) for b in found] == [
        ("event.back_door_doorbell", ""), ("event.front_door_doorbell", "media_player.porch")]


def test_the_admin_can_choose_the_voice_that_speaks_at_a_door() -> None:
    """#261: per doorbell; none chosen is the first one, as before."""
    from pydantic import ValidationError

    from homeframe.moments.settings import MomentSettings

    assert MomentSettings().doorbell_tts == {}
    kept = MomentSettings(doorbell_tts={"event.front_door_doorbell": " tts.piper ",
                                        "event.back_door_doorbell": ""})
    assert kept.doorbell_tts == {"event.front_door_doorbell": "tts.piper"}
    for wrong in ("media_player.porch", "tts piper", "piper"):
        with pytest.raises(ValidationError):
            MomentSettings(doorbell_tts={"event.front_door_doorbell": wrong})
    entities = [
        entity("event.front_door_doorbell", "Front Door Doorbell", device_class="doorbell"),
        entity("event.back_door_doorbell", "Back Door Doorbell", device_class="doorbell"),
    ]
    found = discover(entities, speakers_set={"event.front_door_doorbell": "media_player.porch"},
                     tts_set=kept.doorbell_tts)
    assert [(b.entity_id, b.speaker, b.tts) for b in found] == [
        ("event.back_door_doorbell", "", ""),
        ("event.front_door_doorbell", "media_player.porch", "tts.piper")]


def test_the_speaker_and_the_replies_as_the_settings_keep_them() -> None:
    from pydantic import ValidationError

    from homeframe.moments.settings import DOOR_REPLIES, MomentSettings

    # As it comes: no speaker anywhere (nothing changes), three replies ready.
    fresh = MomentSettings()
    assert fresh.doorbell_speakers == {} and fresh.doorbell_replies == list(DOOR_REPLIES)
    kept = MomentSettings(
        doorbell_speakers={"event.front_door_doorbell": " assist_satellite.porch ",
                           "event.back_door_doorbell": ""},
        doorbell_replies=["  On   my way ", "", "No thanks", "On my way"])
    assert kept.doorbell_speakers == {"event.front_door_doorbell": "assist_satellite.porch"}
    assert kept.doorbell_replies == ["On my way", "No thanks"]
    for wrong in ({"doorbell_speakers": {"event.front_door_doorbell": "light.porch"}},
                  {"doorbell_replies": ["x" * 81]},
                  {"doorbell_replies": [f"Reply {n}" for n in range(7)]}):
        try:
            MomentSettings(**wrong)
        except ValidationError:
            continue
        raise AssertionError(f"{wrong} was kept")


def test_nothing_disabled_and_nothing_that_is_not_a_button() -> None:
    assert discover([
        entity("event.front_doorbell", device_class="doorbell", disabled=True),
        entity("binary_sensor.doorbell_battery", device_class="battery"),
        entity("sensor.doorbell_last_ring"),
        # The doorbell's own detections are not its button.
        entity("event.front_doorbell_motion", device_class="motion"),
        entity("event.front_doorbell_package"),
        entity("binary_sensor.front_doorbell_person"),
    ]) == []


def test_a_press_is_a_new_event_or_a_sensor_going_on() -> None:
    event = "event.front_door_doorbell"
    assert pressed(event, {"state": "2026-12-04T10:00:00"}, {"state": "2026-12-04T10:05:00"})
    assert pressed(event, {"state": "unknown"}, {"state": "2026-12-04T10:05:00"})
    # Home Assistant restarting restores the last press: not a new one.
    assert not pressed(event, {"state": "unavailable"}, {"state": "2026-12-04T10:00:00"})
    assert not pressed(event, {"state": "2026-12-04T10:00:00"}, {"state": "unavailable"})
    assert not pressed(event, None, {"state": "2026-12-04T10:05:00"})
    sensor = "binary_sensor.front_door_ding"
    assert pressed(sensor, {"state": "off"}, {"state": "on"})
    assert not pressed(sensor, {"state": "on"}, {"state": "off"})
    assert not pressed(sensor, {"state": "unavailable"}, {"state": "on"})


# --- where it goes ------------------------------------------------------------------


def test_awake_tvs_get_the_camera_and_the_phones_of_whoever_is_out() -> None:
    tvs = [TvView("living", "living_room"), TvView("kids", "kids_room", quiet=True),
           TvView("guest", "guest_room", cameras=False)]
    people = [PersonView("person.alex", "Alex", True, True),
              PersonView("person.sam", "Sam", False, True),
              PersonView("person.jamie", "Jamie", False, False),
              PersonView("person.kit", "Kit", False, True)]
    # Kit's phone is ringing with the call already: no message on top of it.
    decided = plan(tvs, people, camera="front_door", ringing=["person.kit"])
    assert decided.tvs_camera == ("living",)
    assert decided.tvs_plain == ("guest",)
    # Out, with a phone: Sam. Alex is home; Jamie has no phone.
    assert decided.phones == ("person.sam",)


def test_no_camera_found_is_the_words_everywhere_and_phones_can_be_off() -> None:
    decided = plan([TvView("t", "kitchen")], [PersonView("person.sam", "Sam", False, True)],
                   camera="", phones=False)
    assert decided.tvs_camera == ()
    assert decided.tvs_plain == ("t",)
    assert decided.phones == ()


# --- who is there -------------------------------------------------------------------


def seen(label, start, end=None, sub_label=None):
    return {"id": f"{label}-{start}", "camera": "front_door", "label": label,
            "start_time": start, "end_time": end, "sub_label": sub_label}


def test_frigate_names_the_faces_it_knows_at_the_door() -> None:
    now = 10_000.0
    who = who_is_there([
        seen("person", now - 8, sub_label="sam"),
        # The same face twice is one name; a sub label can be [name, score].
        seen("person", now - 40, now - 20, sub_label=["sam", 0.93]),
        seen("person", now - 5, sub_label="Alex Doe"),
        seen("car", now - 5, sub_label="a delivery van"),
    ], now=now)
    assert who == {"names": ["Sam", "Alex Doe"], "person": True, "package": False}


def test_a_person_frigate_does_not_know_and_a_package() -> None:
    now = 10_000.0
    assert who_is_there([seen("person", now - 3)], now=now) == {
        "names": [], "person": True, "package": False}
    assert who_is_there([seen("package", now - 120)], now=now) == {
        "names": [], "person": False, "package": True}


def test_nobody_there_now_is_nothing_said() -> None:
    now = 10_000.0
    assert who_is_there([], now=now) is None
    assert who_is_there([
        # Left ten minutes ago; a package there since this morning; a dog;
        # an event that never ended; one without a time; not an event.
        seen("person", now - 700, now - 600, sub_label="sam"),
        seen("package", now - 20_000),
        seen("dog", now - 3),
        seen("person", now - 7200),
        seen("person", None),
        "person",
    ], now=now) is None


# --- the moment -----------------------------------------------------------------------


class House:
    def __init__(self) -> None:
        self.alerts: dict = {}
        self.tv: list[tuple[dict, list]] = []
        self.camera_shown_at = 0.0
        self.camera_shown = ""

    def send_tvs(self, message, rooms):
        self.tv.append((message, rooms))


class Calls:
    """The intercom, as the doorbell uses it (intercom/calls.py)."""

    def __init__(self, rung=("panel:kitchen-wall",)) -> None:
        self.rung = list(rung)
        self.doors: list[dict] = []
        self.cancelled: list[str] = []
        self.who: list[tuple[str, dict]] = []
        self.open = True
        self.chimed: list[str] = []

    def door_end(self, entity_id, place):
        return SimpleNamespace(key=f"doorbell:{entity_id}", name=place)

    def ring_door(self, door, *, place, camera="", on_end=None, **flags):
        self.doors.append({"door": door.key, "place": place, "camera": camera, "on_end": on_end,
                           **flags})
        if not self.rung:
            return None
        return SimpleNamespace(id="call-1", ringing={key: SimpleNamespace(key=key)
                                                     for key in self.rung})

    def rechime(self, call_id):
        self.chimed.append(call_id)
        return True

    def ringing_names(self, call_id):
        return [key.removeprefix("panel:") for key in self.rung]

    def person_of(self, end):
        return "person.kit" if end.key == "user:kit" else None

    def door_open(self, call_id):
        return self.open

    def door_who(self, call_id, who):
        self.who.append((call_id, who))
        return True

    def cancel_door(self, call_id):
        self.cancelled.append(call_id)
        return True


class Frigate:
    def __init__(self, events=None, error=None) -> None:
        self.answers = list(events or [])
        self.error = error
        self.asked: list[str] = []

    async def events(self, *, camera=None, label=None, limit=20):
        self.asked.append(camera)
        if self.error:
            raise self.error
        return self.answers.pop(0) if len(self.answers) > 1 else list(self.answers[0])


def moment_with(monkeypatch, *, settings=None, gathered=None, calls=None, frigate=None):
    from homeframe.moments import settings as moment_settings

    monkeypatch.setattr(moment_settings, "load",
                        lambda _ctx: settings or moment_settings.MomentSettings())
    tvs, people = gathered or ([TvView("living", "living_room")], [])
    monkeypatch.setattr(bell_mod, "gather", lambda _ctx: (tvs, people))
    ctx = SimpleNamespace(house=House(), frigate=frigate)
    moment = DoorbellMoment(ctx, clock=lambda: 1000.0)
    moment.house_says_within = 0
    moment.house_late_within = 0
    moment.who_after = (0.0, 0.01)
    ctx.calls = calls or Calls()
    monkeypatch.setattr(moment, "_intercom", lambda: ctx.calls)
    learned: list = []
    monkeypatch.setattr(moment_settings, "note_house_rings_doorbell",
                        lambda _ctx, when: learned.append(when))
    monkeypatch.setattr(moment_settings, "house_rings_doorbell",
                        lambda _ctx: learned[-1] if learned else None)
    ctx.learned = learned
    return moment, ctx


BELL = Doorbell("event.front_door_doorbell", "Front Door Doorbell", "hall", "front_door")


def test_a_press_rings_the_screens_as_a_call_and_opens_the_tvs_camera(monkeypatch) -> None:
    moment, ctx = moment_with(monkeypatch)

    async def run() -> None:
        assert moment.press(BELL)
        # The same visitor pressing again at once is one ring.
        assert not moment.press(BELL)
        await asyncio.sleep(0.01)

    asyncio.run(run())
    [door] = ctx.calls.doors
    assert door["door"] == "doorbell:event.front_door_doorbell"
    assert door["place"] == "the front door"
    assert door["camera"] == "front_door"
    assert moment.calls == {BELL.entity_id: "call-1"}
    [(chip, tvs)] = ctx.house.tv
    assert tvs == ["living"]
    assert chip["data"]["pip"] is True and chip["data"]["camera"] == "front_door"
    assert chip["data"]["title"] == "Someone is at the front door"


def test_pressing_again_while_it_rings_chimes_again(monkeypatch) -> None:
    moment, ctx = moment_with(monkeypatch)

    async def run() -> None:
        assert moment.press(BELL)
        await asyncio.sleep(0.01)
        assert not moment.press(BELL)

    asyncio.run(run())
    assert len(ctx.calls.doors) == 1 and ctx.calls.chimed == ["call-1"]


def test_somebody_taking_the_door_clears_the_message_to_those_out(monkeypatch) -> None:
    from homeframe.messages import service as service_mod

    sent: list[str] = []
    cleared: list[str] = []

    class Service:
        def send(self, **kwargs):
            sent.append(kwargs["person"])
            return SimpleNamespace(id=f"m-{kwargs['person']}")

        def cancel(self, message_id):
            cleared.append(message_id)

    monkeypatch.setattr(service_mod, "messages_of", lambda _ctx: Service())
    people = [PersonView("person.sam", "Sam", False, True)]
    moment, ctx = moment_with(monkeypatch, gathered=([], people))
    moment.ring(BELL)
    assert sent == ["person.sam"]
    on_end = ctx.calls.doors[0]["on_end"]
    on_end(SimpleNamespace(reason="no_answer"))
    assert cleared == []
    on_end(SimpleNamespace(reason="answered"))
    assert cleared == ["m-person.sam"]
    on_end(SimpleNamespace(reason="answered"))
    assert cleared == ["m-person.sam"]


def test_a_press_while_it_still_rings_tells_the_phones_once(monkeypatch) -> None:
    """Past the cooldown the door may still be ringing (a ring lasts a minute):
    the same call. Whoever is out was sent a second message, and the first was
    never cleared when somebody took the door."""
    from homeframe.messages import service as service_mod

    sent: list[str] = []
    cleared: list[str] = []

    class Service:
        def send(self, **kwargs):
            sent.append(kwargs["person"])
            return SimpleNamespace(id=f"m{len(sent)}")

        def cancel(self, message_id):
            cleared.append(message_id)

    monkeypatch.setattr(service_mod, "messages_of", lambda _ctx: Service())
    people = [PersonView("person.sam", "Sam", False, True)]
    moment, ctx = moment_with(monkeypatch, gathered=([], people))
    moment.ring(BELL)
    moment.ring(BELL)
    assert len(ctx.calls.doors) == 2 and sent == ["person.sam"]
    ctx.calls.doors[0]["on_end"](SimpleNamespace(reason="answered"))
    assert cleared == ["m1"]


def test_a_test_ring_is_marked_and_tells_no_phone_and_no_tv_unless_asked(monkeypatch) -> None:
    people = [PersonView("person.sam", "Sam", False, True)]
    moment, ctx = moment_with(monkeypatch, gathered=([TvView("living", "living_room")], people))
    told: list = []
    monkeypatch.setattr(moment, "_phones", lambda bell, decided, title: told.append(decided.phones))
    monkeypatch.setattr(moment, "found", lambda: [])
    result = moment.test_ring(silent=True, screen="kitchen-wall")
    # No doorbell and no camera found: the words alone.
    assert result == {"rang": 1, "screens": ["kitchen-wall"], "camera": None,
                      "place": "the door", "skipped": []}
    [door] = ctx.calls.doors
    assert (door["test"], door["silent"], door["only"]) == (True, True, "kitchen-wall")
    assert door["anyway"] is False
    moment.test_ring(screen="kitchen-wall", anyway=True)
    assert ctx.calls.doors[-1]["anyway"] is True
    ctx.calls.doors.clear()
    assert ctx.house.tv == [] and told == [(), ()]
    moment.test_ring(tvs=True)
    [(chip, tvs)] = ctx.house.tv
    assert tvs == ["living"] and chip["data"]["title"].startswith("Test: ")


# --- quick replies at the door (#211) ----------------------------------------------


class Services:
    """Home Assistant's services, as the door's speaker is reached: never a real one."""

    def __init__(self, ok=True) -> None:
        self.ok = ok
        self.calls: list[tuple] = []

    async def call(self, domain, service, *, service_data=None, target=None, caller=""):
        self.calls.append((domain, service, service_data, target, caller))
        return SimpleNamespace(ok=self.ok, error=None if self.ok else "no")


def test_a_door_with_a_speaker_rings_with_its_quick_replies(monkeypatch) -> None:
    from homeframe.moments.settings import MomentSettings

    settings = MomentSettings(doorbell_replies=["Be right there", "No thanks"])
    moment, ctx = moment_with(monkeypatch, settings=settings)
    # No speaker out there: the ring is as it always was.
    moment.ring(BELL)
    assert "replies" not in ctx.calls.doors[-1] and "say" not in ctx.calls.doors[-1]
    porch = Doorbell(BELL.entity_id, BELL.name, BELL.area, BELL.camera, "assist_satellite.porch")
    moment.ring(porch)
    door = ctx.calls.doors[-1]
    assert door["replies"] == ["Be right there", "No thanks"]
    # What the intercom says a reply with is this door's speaker.
    ctx.services = Services()
    assert asyncio.run(door["say"]("No thanks", "panel:kitchen-wall")) is None
    assert ctx.services.calls == [(
        "assist_satellite", "announce", {"message": "No thanks"},
        {"entity_id": "assist_satellite.porch"}, "doorbell:panel:kitchen-wall")]
    # A test ring says nothing at the door, and with no replies kept there are none.
    moment.ring(porch, test=True)
    assert "replies" not in ctx.calls.doors[-1]
    monkeypatch.setattr("homeframe.moments.settings.load",
                        lambda _ctx: MomentSettings(doorbell_replies=[]))
    moment.ring(porch)
    assert "replies" not in ctx.calls.doors[-1]


def test_the_tvs_chips_carry_the_replies_only_for_a_door_with_a_speaker(monkeypatch) -> None:
    from homeframe.moments.settings import MomentSettings

    settings = MomentSettings(doorbell_replies=["Be right there", "No thanks"])
    tvs = [TvView("living", "living_room"), TvView("den", "den", cameras=False)]
    moment, ctx = moment_with(monkeypatch, settings=settings, gathered=(tvs, []))
    porch = Doorbell(BELL.entity_id, BELL.name, BELL.area, BELL.camera, "assist_satellite.porch")
    moment.ring(BELL)
    assert all("replies" not in message["data"] for message, _tvs in ctx.house.tv)
    ctx.house.tv.clear()
    moment.ring(porch)
    assert [message["data"]["replies"] for message, _tvs in ctx.house.tv] == [
        ["Be right there", "No thanks"]] * 2
    # A test ring says nothing at the door: its chip is as it was.
    ctx.house.tv.clear()
    moment.ring(porch, test=True, tvs=True)
    assert ctx.house.tv and all("replies" not in message["data"] for message, _tvs in ctx.house.tv)


class TvCalls(Calls):
    def __init__(self) -> None:
        super().__init__()
        self.tv_replies: list[tuple] = []

    async def door_reply_tv(self, call_id, tv_id, name, index):
        self.tv_replies.append((call_id, tv_id, name, index))
        return {"text": "No thanks", "by": name, "count": 1}


def test_the_tvs_chips_name_the_door_so_a_tv_says_it_in_its_own_language(monkeypatch) -> None:
    """#240: the TV app builds "Someone is at …" in the TV's language from `door`;
    the English title stays for a TV app from before then."""
    tvs = [TvView("living", "living_room"), TvView("den", "den", cameras=False)]
    moment, ctx = moment_with(monkeypatch, gathered=(tvs, []))
    moment.ring(BELL)
    doors = [m["data"]["door"] for m, _tvs in ctx.house.tv]
    # No house language to read here: none is said, and the ring goes all the same.
    assert doors == [{"place": BELL.place, "test": False, "name": "Front Door",
                      "lang": ""}] * 2
    assert all(m["data"]["title"] == f"Someone is at {BELL.place}" for m, _tvs in ctx.house.tv)
    ctx.house.tv.clear()
    moment.ring(BELL, test=True, tvs=True)
    assert ctx.house.tv and all(m["data"]["door"]["test"] is True for m, _tvs in ctx.house.tv)


def test_a_door_named_in_the_houses_language_is_sent_as_named(monkeypatch) -> None:
    """#240 leftover: the door as the household named it, and the language
    the house speaks, so an Arabic TV says an Arabic name as it is."""
    from homeframe.models.appearance import Appearance

    moment, ctx = moment_with(monkeypatch)
    ctx.appearance = SimpleNamespace(get=lambda: Appearance(locale="ar"))
    bell = Doorbell("event.bab_doorbell", "الباب الأمامي Doorbell", "hall", "front_door")
    moment.ring(bell)
    door = ctx.house.tv[0][0]["data"]["door"]
    assert (door["name"], door["lang"]) == ("الباب الأمامي", "ar")
    assert Doorbell("event.x", "Doorbell", None).words == ""


def test_a_tvs_reply_is_said_for_the_ring_its_chip_is_of(monkeypatch) -> None:
    from homeframe.intercom.calls import IntercomError

    moment, ctx = moment_with(monkeypatch, calls=TvCalls())
    porch = Doorbell(BELL.entity_id, BELL.name, BELL.area, BELL.camera, "assist_satellite.porch")
    # Nothing has rung: no chip of ours to reply from.
    with pytest.raises(IntercomError) as none:
        asyncio.run(moment.tv_reply("living", "Living room TV", porch.key, 1))
    assert none.value.code == "not_ringing"
    moment.ring(porch)
    for key in (porch.key, f"{porch.key}-words"):
        said = asyncio.run(moment.tv_reply("living", "Living room TV", key, 1))
        assert said["text"] == "No thanks"
    assert ctx.calls.tv_replies == [("call-1", "living", "Living room TV", 1)] * 2
    with pytest.raises(IntercomError):
        asyncio.run(moment.tv_reply("living", "Living room TV", "doorbell-elsewhere", 1))


def test_what_was_said_goes_to_each_tv_holding_the_chip_with_replies(monkeypatch) -> None:
    from homeframe.tv import pubsub

    sent: list[tuple[str, dict]] = []

    async def send(tv_id, message):
        sent.append((tv_id, message))
        return True

    hub = SimpleNamespace(send=send, chips={
        "living": {BELL.key: {"replies": ["No thanks"]}},
        "den": {f"{BELL.key}-words": {"replies": ["No thanks"]}},
        "old": {BELL.key: {"actions": []}},
        "office": {"timer-Tea": {"replies": ["x"]}},
    })
    monkeypatch.setattr(pubsub, "hub", hub)
    moment, ctx = moment_with(monkeypatch)
    ctx.services = Services()
    porch = Doorbell(BELL.entity_id, BELL.name, BELL.area, BELL.camera, "assist_satellite.porch")
    assert asyncio.run(moment.say(porch, "No thanks")) is None
    assert sent == [
        ("living", {"type": "door_said", "key": BELL.key, "text": "No thanks"}),
        ("den", {"type": "door_said", "key": f"{BELL.key}-words", "text": "No thanks"}),
    ]
    # Not said: the TVs are told nothing.
    sent.clear()
    ctx.services = Services(ok=False)
    assert asyncio.run(moment.say(porch, "No thanks")) == "failed"
    assert sent == []


def test_a_media_player_at_the_door_is_spoken_to_by_text_to_speech(monkeypatch) -> None:
    moment, ctx = moment_with(monkeypatch)
    ctx.services = Services()
    porch = Doorbell(BELL.entity_id, BELL.name, BELL.area, BELL.camera, "media_player.porch")
    # Home Assistant has no text-to-speech: nothing is called, and it says why.
    ctx.registry = SimpleNamespace(snapshot=SimpleNamespace(entities={}))
    assert asyncio.run(moment.say(porch, "Be right there")) == "no_tts"
    assert ctx.services.calls == []
    ctx.registry.snapshot.entities = {
        "tts.piper": entity("tts.piper"), "tts.cloud": entity("tts.cloud"),
        "tts.gone": entity("tts.gone", disabled=True),
    }
    assert asyncio.run(moment.say(porch, "Be right there")) is None
    assert ctx.services.calls == [(
        "tts", "speak", {"media_player_entity_id": "media_player.porch",
                         "message": "Be right there"},
        {"entity_id": "tts.cloud"}, "doorbell")]


def test_the_voice_chosen_for_a_door_speaks_there_and_the_first_one_when_it_is_gone(
    monkeypatch,
) -> None:
    moment, ctx = moment_with(monkeypatch)
    ctx.services = Services()
    ctx.registry = SimpleNamespace(snapshot=SimpleNamespace(entities={
        "tts.piper": entity("tts.piper"), "tts.cloud": entity("tts.cloud"),
        "tts.gone": entity("tts.gone", disabled=True),
    }))

    def spoke_with(tts: str) -> str:
        ctx.services.calls.clear()
        porch = Doorbell(BELL.entity_id, BELL.name, BELL.area, BELL.camera,
                         "media_player.porch", tts)
        assert asyncio.run(moment.say(porch, "Be right there")) is None
        (_domain, _service, _data, target, _caller), = ctx.services.calls
        return target["entity_id"]

    assert spoke_with("tts.piper") == "tts.piper"
    assert spoke_with("") == "tts.cloud", "none chosen: the first, as before"
    # Removed from Home Assistant, or disabled there, since it was chosen.
    assert spoke_with("tts.removed") == "tts.cloud"
    assert spoke_with("tts.gone") == "tts.cloud"
    # A voice satellite speaks with its own, whatever is chosen.
    ctx.services.calls.clear()
    satellite = Doorbell(BELL.entity_id, BELL.name, BELL.area, BELL.camera,
                         "assist_satellite.porch", "tts.piper")
    assert asyncio.run(moment.say(satellite, "Be right there")) is None
    assert ctx.services.calls[0][:2] == ("assist_satellite", "announce")
    # The admin's list carries the choice.
    moment.bells = {satellite.entity_id: satellite}
    assert moment.status()[0]["tts"] == "tts.piper"


def test_trying_the_speaker_says_one_line_there_and_tells_no_tv(monkeypatch) -> None:
    """#261, the admin's "Try the speaker": a quick reply's own way to the
    speaker, with no ring, no call and nothing sent to a TV."""
    from homeframe.moments.doorbell import SPEAKER_TEST_WORDS
    from homeframe.tv import pubsub

    sent: list = []

    async def send(tv_id, message):
        sent.append((tv_id, message))
        return True

    monkeypatch.setattr(pubsub, "hub", SimpleNamespace(
        send=send, chips={"living": {BELL.key: {"replies": ["No thanks"]}}}))
    moment, ctx = moment_with(monkeypatch)
    ctx.services = Services()
    ctx.registry = SimpleNamespace(snapshot=SimpleNamespace(entities={
        "tts.piper": entity("tts.piper"), "tts.cloud": entity("tts.cloud")}))
    assert asyncio.run(moment.try_speaker("assist_satellite.porch")) is None
    assert asyncio.run(moment.try_speaker("media_player.porch", "tts.piper", "Testing")) is None
    assert ctx.services.calls == [
        ("assist_satellite", "announce", {"message": SPEAKER_TEST_WORDS},
         {"entity_id": "assist_satellite.porch"}, "doorbell:speaker-test"),
        ("tts", "speak", {"media_player_entity_id": "media_player.porch", "message": "Testing"},
         {"entity_id": "tts.piper"}, "doorbell:speaker-test"),
    ]
    assert sent == [] and ctx.calls.doors == [] and ctx.house.tv == []
    # Why not, in the reply's own codes.
    ctx.registry.snapshot.entities = {}
    assert asyncio.run(moment.try_speaker("media_player.porch")) == "no_tts"
    ctx.services = Services(ok=False)
    assert asyncio.run(moment.try_speaker("assist_satellite.porch")) == "failed"


def test_a_speaker_that_fails_is_said_so_and_no_speaker_is_nothing(monkeypatch) -> None:
    moment, ctx = moment_with(monkeypatch)
    porch = Doorbell(BELL.entity_id, BELL.name, BELL.area, BELL.camera, "assist_satellite.porch")
    ctx.services = Services(ok=False)
    assert asyncio.run(moment.say(porch, "Be right there")) == "failed"

    async def broken(*_args, **_kwargs):
        raise RuntimeError("offline")

    ctx.services = SimpleNamespace(call=broken)
    assert asyncio.run(moment.say(porch, "Be right there")) == "failed"
    assert asyncio.run(moment.say(BELL, "Be right there")) == "no_speaker"


def test_the_phone_of_someone_out_is_told_unless_it_is_ringing(monkeypatch) -> None:
    people = [PersonView("person.sam", "Sam", False, True),
              PersonView("person.kit", "Kit", False, True)]
    moment, _ctx = moment_with(monkeypatch, gathered=([], people),
                               calls=Calls(rung=("panel:kitchen-wall", "user:kit")))
    monkeypatch.setattr(moment, "_phones", lambda bell, decided, title: 0)
    assert moment.ring(BELL).phones == ("person.sam",)


def test_answered_or_taken_back_the_tvs_chips_go_and_rung_out_they_stay(monkeypatch) -> None:
    moment, ctx = moment_with(monkeypatch)
    moment.ring(BELL)
    on_end = ctx.calls.doors[0]["on_end"]
    ctx.house.tv.clear()
    on_end(SimpleNamespace(reason="no_answer"))
    assert ctx.house.tv == []
    on_end(SimpleNamespace(reason="answered"))
    assert [(m["action"], m["data"]["key"]) for m, _rooms in ctx.house.tv] == [
        ("clear_alert", "doorbell-front_door_doorbell"),
        ("clear_alert", "doorbell-front_door_doorbell-words"),
    ]


def test_rung_out_the_tvs_chips_stay_without_their_replies(monkeypatch) -> None:
    """#261: once nobody answered, a reply can only fail ("no longer ringing"),
    so each TV still holding the chip with replies gets it again without them,
    for the time it had left, in the one way the TV app replaces a chip quietly
    (cleared, then marked `resend`: no pop over a film, no remote taken)."""
    from homeframe.moments.doorbell import SHOW_SECONDS
    from homeframe.tv import pubsub

    sent: list[tuple[str, dict]] = []

    async def send(tv_id, message):
        sent.append((tv_id, {k: v for k, v in message.items() if k != "id"}))
        return True

    chip = {"kind": "doorbell", "title": "Someone is at the front door", "message": "Doorbell",
            "seconds": SHOW_SECONDS, "actions": [], "replies": ["No thanks"]}
    hub = SimpleNamespace(send=send, chips={
        "living": {BELL.key: {**chip, "key": BELL.key, "camera": "front_door", "pip": True}},
        "den": {f"{BELL.key}-words": {**chip, "key": f"{BELL.key}-words", "camera": ""}},
        # Put away there, a chip with no replies, another door's: all left alone.
        "bedroom": {},
        "old": {BELL.key: {**{k: v for k, v in chip.items() if k != "replies"}, "key": BELL.key}},
        "office": {"doorbell-back_door": {**chip, "key": "doorbell-back_door"}},
    })
    monkeypatch.setattr(pubsub, "hub", hub)
    now = [1000.0]
    moment, ctx = moment_with(monkeypatch)
    moment._clock = lambda: now[0]
    porch = Doorbell(BELL.entity_id, BELL.name, BELL.area, BELL.camera, "assist_satellite.porch")

    async def ring_out(after: float) -> None:
        moment.ring(porch)
        now[0] += after
        ctx.calls.doors[-1]["on_end"](SimpleNamespace(reason="no_answer"))
        await asyncio.gather(*list(moment._tasks))

    asyncio.run(ring_out(60))
    quiet = {k: v for k, v in chip.items() if k != "replies"} | {"seconds": 60, "resend": True}
    assert sent == [
        ("living", {"type": "command", "action": "clear_alert", "data": {"key": BELL.key}}),
        ("living", {"type": "command", "action": "show_alert",
                    "data": {**quiet, "key": BELL.key, "camera": "front_door"}}),
        ("den", {"type": "command", "action": "clear_alert",
                 "data": {"key": f"{BELL.key}-words"}}),
        ("den", {"type": "command", "action": "show_alert",
                 "data": {**quiet, "key": f"{BELL.key}-words", "camera": ""}}),
    ]
    assert all("replies" not in m["data"] and "pip" not in m["data"] for _tv, m in sent)
    # With next to no time left the chip just goes, a moment early.
    sent.clear()
    asyncio.run(ring_out(SHOW_SECONDS - 2))
    assert [(tv, m["action"]) for tv, m in sent] == [("living", "clear_alert"),
                                                     ("den", "clear_alert")]
    # Answered: cleared everywhere, as before, and nothing is sent again.
    sent.clear()
    ctx.house.tv.clear()
    moment.ring(porch)
    ctx.calls.doors[-1]["on_end"](SimpleNamespace(reason="answered"))
    assert sent == [] and [m["action"] for m, _rooms in ctx.house.tv[-2:]] == ["clear_alert"] * 2


def test_frigate_is_asked_who_is_there_while_it_rings(monkeypatch) -> None:
    frigate = Frigate([
        [],
        [{"label": "person", "start_time": 995.0, "end_time": None, "sub_label": "sam"}],
    ])
    moment, ctx = moment_with(monkeypatch, frigate=frigate)

    async def run() -> None:
        moment.ring(BELL)
        await moment._who(BELL)  # noqa: SLF001

    asyncio.run(run())
    assert frigate.asked == ["front_door", "front_door"]
    # Nothing known at first is nothing said; then the face.
    assert ctx.calls.who == [("call-1", {"names": ["Sam"], "person": True, "package": False})]


def test_without_frigate_or_a_camera_nobody_is_asked(monkeypatch) -> None:
    # No Frigate at all.
    moment, ctx = moment_with(monkeypatch)
    moment.ring(BELL)
    asyncio.run(moment._who(BELL))  # noqa: SLF001
    assert ctx.calls.who == []
    # A Frigate that does not answer: asked once, and the ring stays "Someone".
    frigate = Frigate(error=RuntimeError("Frigate is not configured"))
    moment, ctx = moment_with(monkeypatch, frigate=frigate)
    moment.ring(BELL)
    asyncio.run(moment._who(BELL))  # noqa: SLF001
    assert frigate.asked == ["front_door"] and ctx.calls.who == []
    # A doorbell with no camera; a ring that has ended.
    frigate = Frigate([[]])
    moment, ctx = moment_with(monkeypatch, frigate=frigate)
    plain = Doorbell("event.gate_doorbell", "Gate Doorbell", None, "")
    moment.ring(plain)
    asyncio.run(moment._who(plain))  # noqa: SLF001
    ctx.calls.open = False
    moment.ring(BELL)
    asyncio.run(moment._who(BELL))  # noqa: SLF001
    assert frigate.asked == []


def test_the_houses_own_automation_rings_first_and_alone(monkeypatch) -> None:
    moment, ctx = moment_with(monkeypatch)
    ctx.house.alerts["doorbell"] = SimpleNamespace(local=False, since=1000.5, kind="door",
                                                   camera="front_door")
    asyncio.run(moment._ring_unless_said(BELL, 1000.0))  # noqa: SLF001
    assert ctx.calls.doors == []
    # A camera the house showed (homeframe.show_camera) counts too.
    ctx.house.alerts.clear()
    ctx.house.camera_shown_at = 1001.0
    asyncio.run(moment._ring_unless_said(BELL, 1000.0))  # noqa: SLF001
    assert ctx.calls.doors == []
    # Learned: from now on the doorbell is the house's, without waiting.
    assert ctx.learned == [1000.0, 1000.0]
    assert not moment.press(BELL)


def test_a_slower_automation_of_the_house_takes_over(monkeypatch) -> None:
    moment, ctx = moment_with(monkeypatch)
    moment.house_late_within = 2.0

    async def run() -> None:
        task = asyncio.create_task(moment._ring_unless_said(BELL, 1000.0))  # noqa: SLF001
        await asyncio.sleep(0.2)
        # The house's own automation, a second later (an AI check first).
        ctx.house.alerts["front_doorbell"] = SimpleNamespace(local=False, since=1001.0,
                                                             kind="door", camera="front_door")
        await task

    asyncio.run(run())
    # Ours rang at once, and is taken back when the house rings its own.
    assert len(ctx.calls.doors) == 1
    assert ctx.calls.cancelled == ["call-1"]
    assert ctx.learned == [1000.0]


def test_late_only_what_is_plainly_this_doorbell_hands_it_over(monkeypatch) -> None:
    moment, ctx = moment_with(monkeypatch)
    # A camera shown half a minute on may be the driveway's as the visitor leaves.
    ctx.house.camera_shown_at = 1030.0
    ctx.house.camera_shown = "driveway"
    assert moment._house_said(1000.0, bell=BELL, late=True) is None  # noqa: SLF001
    assert moment._house_said(1000.0, bell=BELL) == "a camera shown"  # noqa: SLF001
    # The door's own camera is the doorbell, however it is written.
    ctx.house.camera_shown = "camera.Front_Door"
    assert moment._house_said(1000.0, bell=BELL, late=True) == "a camera shown"  # noqa: SLF001
    ctx.house.camera_shown_at = 0.0
    alert = lambda kind, camera: SimpleNamespace(local=False, since=1030.0, kind=kind,  # noqa: E731
                                                 camera=camera)
    ctx.house.alerts["garage"] = alert("door", "garage")
    assert moment._house_said(1000.0, bell=BELL, late=True) is None  # noqa: SLF001
    assert moment._house_said(1000.0, bell=BELL) == "garage"  # noqa: SLF001
    ctx.house.alerts["garage"] = alert("door", "front_door")
    assert moment._house_said(1000.0, bell=BELL, late=True) == "garage"  # noqa: SLF001
    ctx.house.alerts = {"visitor": alert("doorbell", "porch")}
    assert moment._house_said(1000.0, bell=BELL, late=True) == "visitor"  # noqa: SLF001
    ctx.house.alerts = {"front_doorbell": alert("info", "")}
    assert moment._house_said(1000.0, bell=BELL, late=True) == "front_doorbell"  # noqa: SLF001


def test_an_automation_slower_than_twenty_seconds_is_still_found_and_learned(monkeypatch) -> None:
    from homeframe.moments.doorbell import HOUSE_LATE_WITHIN, SHOW_SECONDS

    # Watched for as long as Homeframe's own ring can be up.
    assert HOUSE_LATE_WITHIN >= SHOW_SECONDS
    moment, ctx = moment_with(monkeypatch)
    moment.house_soon_within = 0.0  # everything below is "late"
    moment.house_late_within = 3.0

    async def run() -> None:
        task = asyncio.create_task(moment._ring_unless_said(BELL, 1000.0))  # noqa: SLF001
        await asyncio.sleep(0.1)
        ctx.house.camera_shown_at, ctx.house.camera_shown = 1030.0, "driveway"
        await asyncio.sleep(0.7)
        assert ctx.calls.cancelled == [] and ctx.learned == []
        ctx.house.alerts["front_doorbell"] = SimpleNamespace(local=False, since=1031.0,
                                                             kind="door", camera="front_door")
        await task

    asyncio.run(run())
    assert len(ctx.calls.doors) == 1
    assert ctx.calls.cancelled == ["call-1"]
    assert ctx.learned == [1000.0]


def test_switched_off_it_does_nothing(monkeypatch) -> None:
    from homeframe.moments.settings import MomentSettings

    moment, ctx = moment_with(monkeypatch, settings=MomentSettings(doorbell=False))
    assert not moment.press(BELL)
    assert ctx.calls.doors == []


def test_a_change_in_the_state_stream_is_a_press(monkeypatch) -> None:
    moment, _ctx = moment_with(monkeypatch)
    moment.bells = {BELL.entity_id: BELL}
    pressed_now: list = []
    monkeypatch.setattr(moment, "press", pressed_now.append)
    moment._on_change({BELL.entity_id: {"state": "unknown"}})  # noqa: SLF001
    moment._on_change({BELL.entity_id: {"state": "2026-12-04T10:05:00"}})  # noqa: SLF001
    moment._on_change({"light.hall": {"state": "on"}})  # noqa: SLF001
    assert pressed_now == [BELL]


def test_a_ring_has_the_door_cameras_stream_warmed_unless_that_is_off(monkeypatch) -> None:
    from homeframe.frigate.config import Camera, CameraStream
    from homeframe.moments import settings as moment_settings

    class Warm:
        def __init__(self) -> None:
            self.warmed: list[str] = []

        def cached_cameras(self):
            return [Camera("front_door", True, [CameraStream("Sub", "front_door_sub")])]

        def warm(self, stream):
            self.warmed.append(stream)
            return True

    frigate = Warm()
    moment, _ctx = moment_with(monkeypatch, frigate=frigate)
    moment.ring(BELL)
    assert frigate.warmed == ["front_door_sub"]

    off = Warm()
    moment, _ctx = moment_with(monkeypatch, frigate=off,
                               settings=moment_settings.MomentSettings(doorbell_warm=False))
    moment.ring(BELL)
    assert off.warmed == []

    # Nobody rang (a quiet house): nothing is warmed for nobody.
    quiet = Warm()
    moment, _ctx = moment_with(monkeypatch, frigate=quiet, calls=Calls(rung=()))
    moment.ring(BELL)
    assert quiet.warmed == []


# --- a doorbell with no camera (#240, from #155) -------------------------------------------------

NO_CAMERA = Doorbell("event.front_door_doorbell", "Front Door Doorbell", "hall", "")


def no_camera_house(monkeypatch):
    moment, ctx = moment_with(monkeypatch)
    ctx.house.camera_shown_words = ""
    # Two cameras: the porch's is in the doorbell's area (but it found no
    # camera: say there were two there, or the admin chose "the words alone").
    ctx.registry = SimpleNamespace(snapshot=SimpleNamespace(entities={
        "camera.porch": entity("camera.porch", area="hall"),
        "camera.driveway": entity("camera.driveway", area="drive"),
    }))
    return moment, ctx


def test_late_a_doorbell_with_no_camera_knows_its_show_by_the_area_or_the_words(
        monkeypatch) -> None:
    moment, ctx = no_camera_house(monkeypatch)
    said = lambda: moment._house_said(1000.0, bell=NO_CAMERA, late=True)  # noqa: E731, SLF001
    ctx.house.camera_shown_at = 1030.0
    # The driveway's camera as the visitor walks away, saying nothing of a doorbell.
    ctx.house.camera_shown, ctx.house.camera_shown_words = "driveway", "Motion on the driveway"
    assert said() is None
    # The camera at the doorbell's own door, however the automation names it.
    ctx.house.camera_shown = "Porch"
    assert said() == "a camera shown"
    # Any camera, shown with words that say the doorbell.
    ctx.house.camera_shown = "driveway"
    for words in ("Someone is at the front door", "Doorbell", "Visitor — driveway"):
        ctx.house.camera_shown_words = words
        assert said() == "a camera shown", words
    # "door" alone is not the doorbell (the garage door opened).
    ctx.house.camera_shown_words = "Garage door opened"
    assert said() is None
    # A doorbell WITH a camera is still known only by its own.
    ctx.house.camera_shown_words = "Someone is at the front door"
    assert moment._house_said(1000.0, bell=BELL, late=True) is None  # noqa: SLF001


def test_a_doorbell_with_no_camera_and_a_slow_automation_rings_once(monkeypatch) -> None:
    from homeframe.alerts.house import HouseContracts

    moment, ctx = no_camera_house(monkeypatch)
    # The house's real contracts: what `homeframe.show_camera` (display_request) records.
    ctx.house = HouseContracts(SimpleNamespace(panels=SimpleNamespace(list=list)),
                               clock=lambda: 1030.0)
    moment.house_soon_within = 0.0  # everything below is "late" (past twenty seconds)
    moment.house_late_within = 3.0

    async def run() -> None:
        task = asyncio.create_task(moment._ring_unless_said(NO_CAMERA, 1000.0))  # noqa: SLF001
        await asyncio.sleep(0.1)
        # Ours rang at once, the words alone. Half a minute on, the house's
        # automation (a snapshot, an AI line first) shows the porch's camera.
        assert len(ctx.calls.doors) == 1 and ctx.calls.doors[0]["camera"] == ""
        ctx.house.display({"what": "camera", "camera": "camera.porch", "title": "Front door"})
        await task

    asyncio.run(run())
    # Ours is taken back, and from now on the doorbell is the house's: one card a press.
    assert ctx.calls.cancelled == ["call-1"]
    assert ctx.learned == [1000.0]
    assert not moment.press(NO_CAMERA)
