"""Voice search's listen (voice/listen.py) against a pretend Home Assistant:
which satellite a room uses, the call it makes (the chime, no spoken question,
no answers so the words come back as said), the house's speech-to-text told
first that this is a search listen, and every way it ends: words, nothing
heard, busy, cancelled, the watchdog, Home Assistant or the STT away."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from homeframe.ha.errors import HACommandError, HANotConnected
from homeframe.voice.listen import CHIME_URL, SEARCH_WINDOW, VoiceError, VoiceListen


def entity(entity_id, area, *, device="Voice speaker", disabled=False, name=None):
    return SimpleNamespace(
        entity_id=entity_id, domain=entity_id.split(".")[0], area_id=area,
        device_name=device, name=name or entity_id, disabled=disabled,
    )


class Registry:
    def __init__(self, *entities, areas=None) -> None:
        self.snapshot = SimpleNamespace(entities={e.entity_id: e for e in entities})
        self._areas = areas or {}

    def get_area(self, area_id):
        name = self._areas.get(area_id)
        return SimpleNamespace(name=name) if name else None


class States:
    def __init__(self, **states) -> None:
        self._states = {k.replace("__", "."): {"state": v} for k, v in states.items()}

    def get(self, entity_id):
        return self._states.get(entity_id)


class FakeHA:
    """`send_command` answering as Home Assistant does for ask_question."""

    def __init__(self, answer=None, *, error=None, wait=0.0) -> None:
        self.answer = answer
        self.error = error
        self.wait = wait
        self.sent: list[dict] = []
        self.stopped = None

    async def send_command(self, command, **payload):
        self.sent.append({"command": command, **payload})
        if payload.get("service") == "reload_config_entry":
            self.stopped = payload["target"]["entity_id"]
            return {}
        if self.wait:
            await asyncio.sleep(self.wait)
        if self.error is not None:
            raise self.error
        return {"context": {}, "response": self.answer}


def make(ha, *entities, states=None, **kw):
    ctx = SimpleNamespace(
        ha=ha,
        registry=Registry(*entities, areas={"den": "Den", "study": "Study"}),
        states=states or States(),
        panels=None,
    )
    return VoiceListen(ctx, **kw)


PUCK = entity("assist_satellite.puck_den", "den")


@pytest.mark.asyncio
async def test_the_rooms_satellite_chimes_listens_and_the_words_come_back() -> None:
    ha = FakeHA({"id": None, "sentence": "  play  something by   the beatles "})
    voice = make(ha, PUCK)
    assert await voice.listen("den") == {"text": "play something by the beatles", "room": "den"}
    sent = ha.sent[0]
    assert sent["command"] == "call_service" and sent["return_response"] is True
    assert (sent["domain"], sent["service"]) == ("assist_satellite", "ask_question")
    # one ding, no spoken question, and no answers: Home Assistant hands back the raw words
    assert sent["service_data"] == {
        "entity_id": "assist_satellite.puck_den",
        "question_media_id": CHIME_URL,
        "preannounce": False,
    }
    assert "answers" not in sent["service_data"]
    assert sent["reply_timeout"] > 20


@pytest.mark.asyncio
async def test_the_words_come_back_without_the_sentences_full_stop() -> None:
    voice = make(FakeHA({"sentence": "Nori Jones."}), PUCK)
    assert (await voice.listen("den"))["text"] == "Nori Jones"
    voice = make(FakeHA({"sentence": "AC/DC!"}), PUCK)
    assert (await voice.listen("den"))["text"] == "AC/DC"


def test_a_dedicated_speaker_is_used_before_a_tablets_own_satellite() -> None:
    tablet = entity("assist_satellite.a_tablet", "den", device="Homeframe tablet")
    off = entity("assist_satellite.old_puck", "den", disabled=True)
    voice = make(FakeHA(), tablet, off, PUCK, entity("assist_satellite.other", "study"))
    assert voice.satellite_for("den").entity_id == "assist_satellite.puck_den"
    # a tablet's own satellite is still used when it is the room's only one
    only = make(FakeHA(), tablet)
    assert only.satellite_for("den").entity_id == "assist_satellite.a_tablet"
    assert voice.satellite_for("garage") is None and voice.satellite_for(None) is None
    assert voice.rooms() == [{"id": "den", "name": "Den"}, {"id": "study", "name": "Study"}]
    assert voice.status("den")["available"] is True
    assert voice.status("garage")["available"] is False


@pytest.mark.asyncio
async def test_no_room_or_no_satellite_never_calls_home_assistant() -> None:
    ha = FakeHA({"sentence": "x"})
    voice = make(ha, PUCK)
    with pytest.raises(VoiceError) as no_room:
        await voice.listen(None)
    with pytest.raises(VoiceError) as none_here:
        await voice.listen("garage")
    assert (no_room.value.code, none_here.value.code) == ("no_room", "no_satellite")
    assert none_here.value.status == 404 and ha.sent == []


@pytest.mark.asyncio
async def test_nothing_heard_is_said_not_guessed() -> None:
    for ha in (
        FakeHA({"id": None, "sentence": ""}),
        FakeHA(error=HACommandError("home_assistant_error", "No answer from satellite")),
    ):
        with pytest.raises(VoiceError) as caught:
            await make(ha, PUCK).listen("den")
        assert caught.value.code == "nothing_heard" and caught.value.status == 422


@pytest.mark.asyncio
async def test_a_silence_line_from_the_stt_is_nothing_heard() -> None:
    # Whisper on a quiet room: "We'll be right back" is not a search
    for said in ("We'll be right back.", "Thanks for watching!", " you ", "Thank you."):
        with pytest.raises(VoiceError) as caught:
            await make(FakeHA({"id": None, "sentence": said}), PUCK).listen("den")
        assert caught.value.code == "nothing_heard"
    found = await make(FakeHA({"id": None, "sentence": "Back to the Future"}), PUCK).listen("den")
    assert found["text"] == "Back to the Future"


def test_silence_phrase_is_the_whole_text_not_a_part() -> None:
    from homeframe.voice.listen import silence_phrase
    assert silence_phrase("We’ll be right back")
    assert not silence_phrase("thank you for being a friend")
    assert not silence_phrase("you've got mail")
    # A TV-room listen on silence came back with this (2026-11-27).
    assert silence_phrase("True, I understand, we don't know.")


def test_a_credit_or_web_address_is_whispers_silence_too() -> None:
    """The office, nobody at the microphone, came back with an address
    (2026-11-27): Whisper writes the credits and links of the subtitled video it
    learned from. No search is for a web address or a subtitle credit."""
    from homeframe.voice.listen import silence_phrase
    assert silence_phrase("For more information, visit www.council.com.au")
    assert silence_phrase("Subtitles by the Amara.org community")
    assert silence_phrase("Transcription by CastingWords")
    assert silence_phrase("Captions by GetTranscribed.com")
    assert silence_phrase("Visit our website at example.org")
    assert not silence_phrase("will.i.am")
    assert not silence_phrase("Information Society")
    assert not silence_phrase("Visiting Hours")
    assert not silence_phrase("Dot Com Blues")


class FakeSTT:
    """A Wyoming STT taking the search-listen event, as voice-brain does."""

    def __init__(self) -> None:
        self.got: list[dict] = []
        self.server = None

    async def __aenter__(self):
        async def handle(reader, writer):
            event = json.loads(await reader.readline())
            self.got.append(event["data"])
            armed = 0 if event["data"].get("off") else event["data"]["seconds"]
            data = json.dumps({"armed": armed}).encode()
            writer.write(json.dumps({"type": event["type"], "data_length": len(data)}).encode()
                         + b"\n" + data)
            await writer.drain()
            writer.close()

        self.server = await asyncio.start_server(handle, "127.0.0.1", 0)
        return self

    @property
    def address(self) -> str:
        return f"127.0.0.1:{self.server.sockets[0].getsockname()[1]}"

    async def __aexit__(self, *exc):
        self.server.close()


@pytest.mark.asyncio
async def test_the_stt_is_told_before_the_satellite_listens_and_released_after() -> None:
    async with FakeSTT() as stt:
        ha = FakeHA({"sentence": "jazz"})
        voice = make(ha, PUCK, stt=stt.address)
        assert (await voice.listen("den"))["text"] == "jazz"
    assert stt.got == [{"seconds": SEARCH_WINDOW}, {"off": True}]
    assert [m.get("service") for m in ha.sent] == ["ask_question"]  # and no reload


@pytest.mark.asyncio
async def test_an_stt_that_cannot_be_told_means_no_listen() -> None:
    """Untold, the house's STT would keep the search like a command (a recording)."""
    ha = FakeHA({"sentence": "x"})
    voice = make(ha, PUCK, stt="127.0.0.1:9")  # nothing there
    with pytest.raises(VoiceError) as caught:
        await voice.listen("den")
    assert (caught.value.code, caught.value.status) == ("stt_unavailable", 503)
    assert ha.sent == [] and voice.status("den")["listening"] is False


@pytest.mark.asyncio
async def test_a_listen_that_never_ends_is_stopped_by_the_watchdog(caplog) -> None:
    ha = FakeHA({"sentence": "late"}, wait=5)
    voice = make(ha, PUCK, watchdog_seconds=0.05)
    with pytest.raises(VoiceError) as caught:
        await voice.listen("den")
    assert caught.value.code == "nothing_heard"
    assert voice.status("den")["listening"] is False
    await asyncio.sleep(0)
    assert ha.stopped == "assist_satellite.puck_den"
    assert ha.sent[-1]["domain"] == "homeassistant"


@pytest.mark.asyncio
async def test_a_bounded_listen_that_ends_in_time_is_never_reloaded() -> None:
    ha = FakeHA({"sentence": ""}, wait=0.05)
    voice = make(ha, PUCK, watchdog_seconds=0.5)
    with pytest.raises(VoiceError) as caught:
        await voice.listen("den")
    assert caught.value.code == "nothing_heard"
    await asyncio.sleep(0.6)
    assert ha.stopped is None


@pytest.mark.asyncio
async def test_a_busy_satellite_or_a_second_press_is_busy() -> None:
    timer = make(FakeHA({"sentence": "x"}), PUCK,
                 states=States(assist_satellite__puck_den="responding"))
    with pytest.raises(VoiceError) as caught:
        await timer.listen("den")
    assert caught.value.code == "busy" and caught.value.status == 409

    ha = FakeHA({"sentence": "hello"}, wait=0.1)
    voice = make(ha, PUCK)
    first = asyncio.create_task(voice.listen("den"))
    await asyncio.sleep(0.01)
    with pytest.raises(VoiceError) as second:
        await voice.listen("den")
    assert second.value.code == "busy"
    assert (await first)["text"] == "hello" and len(ha.sent) == 1

    refused = make(FakeHA(error=HACommandError("home_assistant_error", "Satellite is busy")), PUCK)
    with pytest.raises(VoiceError) as by_ha:
        await refused.listen("den")
    assert by_ha.value.code == "busy"


@pytest.mark.asyncio
async def test_cancel_drops_the_listen_at_once() -> None:
    async with FakeSTT() as stt:
        ha = FakeHA({"sentence": "too late"}, wait=0.2)
        voice = make(ha, PUCK, stt=stt.address, watchdog_seconds=1.0)
        listening = asyncio.create_task(voice.listen("den"))
        await asyncio.sleep(0.05)
        assert voice.status("den")["listening"] is True
        assert voice.cancel("den") is True
        with pytest.raises(VoiceError) as caught:
            await asyncio.wait_for(listening, 0.1)
        assert caught.value.code == "cancelled"
        assert voice.cancel("den") is False and voice.status("den")["listening"] is False
        await asyncio.sleep(0.3)  # the satellite finished by itself: no reload
        assert ha.stopped is None
        # the search window is left to expire: the listen may not have started yet
        assert stt.got == [{"seconds": SEARCH_WINDOW}]


@pytest.mark.asyncio
async def test_a_stopped_listen_that_ends_in_an_error_is_not_left_unread() -> None:
    """Stop, then Home Assistant's "No answer received": read, not a stray traceback."""
    from homeframe.ha.errors import HACommandError

    unread: list[dict] = []
    loop = asyncio.get_running_loop()
    loop.set_exception_handler(lambda _loop, c: unread.append(c))
    try:
        async with FakeSTT() as stt:
            late = HACommandError("home_assistant_error", "No answer received from the satellite")
            ha = FakeHA(error=late, wait=0.1)
            voice = make(ha, PUCK, stt=stt.address, watchdog_seconds=1.0)
            listening = asyncio.create_task(voice.listen("den"))
            await asyncio.sleep(0.03)
            voice.cancel("den")
            with pytest.raises(VoiceError):
                await listening
            await asyncio.sleep(0.2)
            import gc
            gc.collect()
            await asyncio.sleep(0)
        assert [c for c in unread if "never retrieved" in str(c.get("message"))] == []
    finally:
        loop.set_exception_handler(None)


@pytest.mark.asyncio
async def test_after_a_cancel_the_watchdog_still_ends_a_listen_that_runs_on() -> None:
    ha = FakeHA({"sentence": "x"}, wait=5)
    voice = make(ha, PUCK, watchdog_seconds=0.1)
    listening = asyncio.create_task(voice.listen("den"))
    await asyncio.sleep(0.02)
    voice.cancel("den")
    with pytest.raises(VoiceError):
        await listening
    await asyncio.sleep(0.15)
    assert ha.stopped == "assist_satellite.puck_den"


@pytest.mark.asyncio
async def test_home_assistant_away_or_refusing() -> None:
    with pytest.raises(VoiceError) as away:
        await make(FakeHA(error=HANotConnected("down")), PUCK).listen("den")
    with pytest.raises(VoiceError) as refused:
        refusing = FakeHA(error=HACommandError("not_found", "Service not found"))
        await make(refusing, PUCK).listen("den")
    assert (away.value.code, away.value.status) == ("not_connected", 503)
    assert (refused.value.code, refused.value.status) == ("failed", 502)


def test_the_ding_is_short_and_served_from_this_server_when_speakers_can_reach_it() -> None:
    import io
    import wave

    from homeframe.voice.listen import CHIME_PATH, chime_wav

    with wave.open(io.BytesIO(chime_wav())) as w:
        assert w.getnchannels() == 1 and w.getnframes() / w.getframerate() <= 0.35
    settings = SimpleNamespace(allowed_hosts_list=["box.local", "192.0.2.7:8080"],
                               voice_search_stt="")
    ctx = SimpleNamespace(ha=FakeHA(), registry=Registry(PUCK), states=States(), panels=None,
                          settings=settings)
    assert VoiceListen(ctx)._chime == f"http://192.0.2.7:8080{CHIME_PATH}"  # noqa: SLF001
    ctx.settings.allowed_hosts_list = ["box.local"]
    assert VoiceListen(ctx)._chime == CHIME_URL  # noqa: SLF001
