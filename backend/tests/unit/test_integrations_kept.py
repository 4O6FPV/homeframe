"""What the Integrations page keeps and asks (#239, from #156).

- "Since" and the last version heard outlive a restart of Homeframe.
- Test asks the MQTT broker and the shared albums themselves, on a connection
  of its own. The broker here is a few lines of asyncio on loopback.
- ntfy: when a notification last went out and when one last did not, for the
  house and for each person, with nothing kept that could address or read one.
"""

from __future__ import annotations

import asyncio
import json
import socket
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from homeframe.integrations import BY_ID
from homeframe.integrations import services as services_module
from homeframe.integrations.model import (
    MEMORY_COLLECTION,
    MEMORY_RECORD,
    IntegrationStatus,
    Memory,
    Problem,
)
from homeframe.integrations.services import Integration, mqtt_handshake
from homeframe.messages.delivery import DeliveryHealth, failure_code
from homeframe.models.person import Person, PersonPush
from homeframe.pictures import remote
from homeframe.storage.json_store import JsonStore
from tests.unit.test_messages_push import make, run

# --- since and versions across a restart ---------------------------------------------


class Clock:
    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def kept(tmp_path: Path, clock: Clock) -> Memory:
    """The page's memory as a server start makes it, over the same disk."""
    return Memory(clock, JsonStore(tmp_path / "store").collection(MEMORY_COLLECTION))


def test_since_outlives_a_restart_when_the_service_comes_back_as_it_was(tmp_path) -> None:
    clock = Clock()
    first = kept(tmp_path, clock)
    assert first.since("immich", "ok") is None  # already so when first seen
    clock.now = 2000.0
    assert first.since("immich", "problem") == 2000.0

    clock.now = 9000.0
    second = kept(tmp_path, clock)
    # Still starting: nothing has said yet. That is not a change of state.
    assert second.since("immich", "unknown") is None
    assert second.since("immich", "problem") == 2000.0
    assert second.since("immich", "problem") == 2000.0
    clock.now = 9500.0
    assert second.since("immich", "ok") == 9500.0

    assert kept(tmp_path, clock).since("immich", "ok") == 9500.0


def test_a_service_that_changed_while_nobody_watched_says_no_time(tmp_path) -> None:
    clock = Clock()
    first = kept(tmp_path, clock)
    first.since("plex", "ok")
    clock.now = 2000.0
    first.since("plex", "problem")

    clock.now = 9000.0
    second = kept(tmp_path, clock)
    # It was broken before the restart and works after: when it mended is not known.
    assert second.since("plex", "ok") is None
    assert kept(tmp_path, clock).since("plex", "ok") is None


def test_the_last_version_heard_outlives_a_restart(tmp_path) -> None:
    class Quiet(Integration):
        id, name = "mealie", "Mealie"
        says = "3.2.1"

        def set_up(self, ctx: Any) -> bool:
            return True

        def kept(self, ctx: Any, memory: Memory) -> IntegrationStatus:
            return IntegrationStatus("ok", version=self.says)

    service = Quiet()
    assert service.integration_status(None, kept(tmp_path, Clock())).version == "3.2.1"
    service.says = ""  # after the restart it has not been asked yet
    after = service.integration_status(None, kept(tmp_path, Clock()))
    assert after.version == "3.2.1"


def test_nothing_is_written_while_nothing_changes(tmp_path) -> None:
    collection = JsonStore(tmp_path / "store").collection(MEMORY_COLLECTION)
    writes: list[str] = []
    put = collection.put

    def counting(record_id: str, record: dict[str, Any], **kwargs: Any) -> Any:
        writes.append(record_id)
        return put(record_id, record, **kwargs)

    collection.put = counting  # type: ignore[method-assign]
    memory = Memory(Clock(), collection)
    for _ in range(5):
        memory.since("immich", "ok")
        memory.since("mealie", "unknown")
        memory.heard("immich", "2.4.1")
    assert len(writes) == 2  # the first sight of a state, and the version
    record = collection.get(MEMORY_RECORD)
    assert record["seen"] == {"immich": {"state": "ok", "since": None}}
    assert record["versions"] == {"immich": "2.4.1"}


def test_without_a_disk_it_behaves_as_it_always_did() -> None:
    clock = Clock()
    memory = Memory(clock)
    assert memory.since("x", "unknown") is None
    clock.now = 2000.0
    assert memory.since("x", "ok") == 2000.0


def test_an_unreadable_record_starts_empty(tmp_path) -> None:
    collection = JsonStore(tmp_path / "store").collection(MEMORY_COLLECTION)
    collection.put(MEMORY_RECORD, {"id": MEMORY_RECORD, "seen": {"immich": "ok"}, "versions": 7})
    memory = Memory(Clock(), collection)
    assert memory.since("immich", "ok") is None and memory.versions == {}


# --- the MQTT broker, asked itself ------------------------------------------------------


class Broker:
    """A stand-in for a broker's first answer, on loopback."""

    def __init__(self, answer: bytes | None) -> None:
        self.answer = answer
        self.received = b""
        self.port = 0
        self._server: asyncio.AbstractServer | None = None

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.received += await reader.read(1024)
        if self.answer == b"":
            pass  # hangs up without a word
        elif self.answer is not None:
            writer.write(self.answer)
            await writer.drain()
            self.received += await reader.read(16)  # the DISCONNECT, or the close
        else:
            await asyncio.sleep(5)
        writer.close()

    async def __aenter__(self) -> Broker:
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *_exc: object) -> None:
        assert self._server is not None
        self._server.close()


def mqtt_house(port: int, **connection: Any) -> SimpleNamespace:
    broker = SimpleNamespace(host="127.0.0.1", port=port, tls=False,
                             username=connection.get("username"))
    return SimpleNamespace(
        mqtt_config=SimpleNamespace(
            is_configured=True, get=lambda: broker,
            get_password=lambda: connection.get("password"),
        ),
        mqtt=SimpleNamespace(connected=True, since=50.0, connect_error=None),
    )


async def test_the_handshake_signs_in_with_the_saved_login_and_leaves() -> None:
    async with Broker(b"\x20\x02\x00\x00") as broker:
        code = await mqtt_handshake("127.0.0.1", broker.port, username="homeframe",
                                    password="broker-pass", timeout=5)
        await asyncio.sleep(0.05)
    assert code == 0
    packet = broker.received
    assert packet[0] == 0x10 and b"\x00\x04MQTT\x04" in packet
    assert packet[2 + 7] == 0xC2  # user name, password, clean session
    assert b"homeframe-test-" in packet  # an ID of its own, never the bridge's
    assert b"\x00\x09homeframe\x00\x0bbroker-pass" in packet
    assert packet.endswith(b"\xe0\x00")  # DISCONNECT


async def test_test_says_working_when_the_broker_welcomes_it() -> None:
    async with Broker(b"\x20\x02\x00\x00") as broker:
        status = await BY_ID["mqtt"].check(mqtt_house(broker.port), Memory())
    assert (status.state, status.host) == ("ok", f"127.0.0.1:{broker.port}")
    assert status.checked_at is not None


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        pytest.param(b"\x20\x02\x00\x05", "refused", id="not-authorized"),
        pytest.param(b"\x20\x02\x00\x04", "refused", id="bad-user-name-or-password"),
        pytest.param(b"\x20\x02\x00\x03", "error", id="broker-unavailable"),
        pytest.param(b"HTTP/1.1 400 Bad Request\r\n\r\n", "not_found", id="not-a-broker"),
        pytest.param(b"", "not_found", id="hangs-up"),
    ],
)
async def test_test_says_what_the_broker_said(answer: bytes, code: str) -> None:
    async with Broker(answer) as broker:
        ctx = mqtt_house(broker.port, username="homeframe", password="wrong")
        memory = Memory()
        status = await BY_ID["mqtt"].check(ctx, memory)
    # The bridge's own socket still says connected: the Test's answer is newer.
    assert (status.state, status.problem.code) == ("problem", code)
    assert BY_ID["mqtt"].integration_status(ctx, memory).state == "problem"
    # A reconnect after the Test is newer again.
    ctx.mqtt.since = (status.checked_at or 0) + 10
    assert BY_ID["mqtt"].integration_status(ctx, memory).state == "ok"


async def test_nothing_listening_is_no_answer() -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    status = await BY_ID["mqtt"].check(mqtt_house(port), Memory())
    assert (status.state, status.problem.code) == ("problem", "no_answer")


async def test_a_broker_that_says_nothing_is_a_timeout(monkeypatch) -> None:
    monkeypatch.setattr(services_module, "CHECK_TIMEOUT", 0.2)
    async with Broker(None) as broker:
        status = await BY_ID["mqtt"].check(mqtt_house(broker.port), Memory())
    assert (status.state, status.problem.code) == ("problem", "timeout")


def test_the_password_never_reaches_the_status() -> None:
    async def refusing(*_args: Any, **_kwargs: Any) -> int:
        raise OSError("connect to mqtt://homeframe:broker-pass@127.0.0.1 failed")

    mqtt = BY_ID["mqtt"]
    ctx = mqtt_house(1883, username="homeframe", password="broker-pass")
    original = type(mqtt).handshake
    type(mqtt).handshake = staticmethod(refusing)  # type: ignore[method-assign]
    try:
        status = asyncio.run(mqtt.check(ctx, Memory()))
    finally:
        type(mqtt).handshake = original  # type: ignore[method-assign]
    assert status.problem == Problem("no_answer")
    assert "broker-pass" not in repr(status)


# --- shared albums, read again now -------------------------------------------------------


@pytest.fixture
def _cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(remote, "cache_dir", lambda: str(tmp_path))
    remote._index.clear()
    remote._albums.clear()
    return tmp_path


async def test_an_icloud_album_is_read_again_however_fresh_the_last_read(_cache: Path) -> None:
    album = {"id": "ic", "kind": "icloud", "source": "B0abc"}
    reads: list[str] = []

    async def reader(source: str) -> dict[str, Any]:
        reads.append(source)
        if len(reads) > 1:
            raise RuntimeError("Apple changed something")
        return {"photos": [{"guid": "g1", "checksum": "c1", "url": "https://cvws.example/1.jpg"}]}

    first = await remote.album_keys(album, reader=reader)
    assert await remote.album_keys(album, reader=reader) == first and len(reads) == 1  # fresh
    assert await remote.read_now(album, reader=reader) == "Apple changed something"
    assert len(reads) == 2
    assert remote.cached_keys("ic") == first  # the pictures it had are kept


async def test_a_picture_link_is_asked_for_its_status_only() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/gone.jpg":
            return httpx.Response(404)
        if request.url.path == "/down.jpg":
            raise httpx.ConnectError("nobody home", request=request)
        return httpx.Response(200, content=b"\xff\xd8")

    transport = httpx.MockTransport(handle)
    assert await remote.link_answers("https://pics.example/one.jpg", transport=transport) == ""
    assert await remote.link_answers("https://pics.example/gone.jpg", transport=transport) == (
        "answered 404"
    )
    assert "could not reach" in await remote.link_answers(
        "https://pics.example/down.jpg", transport=transport
    )


async def test_test_reads_every_shared_album_and_counts_the_ones_that_fail(monkeypatch) -> None:
    albums = [
        {"id": "ic", "kind": "icloud", "source": "B0abc"},
        {"id": "l1", "kind": "links", "source": "https://pics.example/one.jpg"},
        {"id": "l2", "kind": "links", "source": "https://pics.example/gone.jpg"},
    ]
    shared = BY_ID["shared_albums"]
    monkeypatch.setattr(type(shared), "_albums", lambda self: albums)
    asked: list[str] = []

    async def read_now(album: dict[str, Any]) -> str:
        asked.append(album["id"])
        return ""

    async def link_answers(url: str) -> str:
        asked.append(url)
        return "answered 404" if url.endswith("gone.jpg") else ""

    monkeypatch.setattr(remote, "read_now", read_now)
    monkeypatch.setattr(remote, "link_answers", link_answers)
    monkeypatch.setattr(remote, "album_error", lambda _id: "")
    monkeypatch.setattr(remote, "_albums", {"ic": (0.0, [], ""), "l1": (0.0, [], "")})

    memory = Memory()
    status = await shared.check(None, memory)

    assert asked == ["ic", "l1", "https://pics.example/one.jpg", "l2",
                     "https://pics.example/gone.jpg"]
    assert (status.state, status.problem.code, status.failing, status.total) == (
        "problem", "not_found", 1, 3)
    # And once the link is fixed, the next Test says so.
    monkeypatch.setattr(remote, "link_answers", lambda url: read_now({"id": url}))
    assert (await shared.check(None, memory)).state == "ok"
    assert shared.live is True and BY_ID["mqtt"].live is True


# --- ntfy: did the last notification go out ---------------------------------------------


def health(tmp_path: Path, clock: Clock) -> DeliveryHealth:
    return DeliveryHealth(JsonStore(tmp_path / "store").collection(MEMORY_COLLECTION), clock)


def ntfy_house(found: DeliveryHealth | None, *, topic: str | None = "sam-home") -> SimpleNamespace:
    push = PersonPush(ntfy_url="https://ntfy.example.test", ntfy_topic=topic) if topic else (
        PersonPush())
    person = Person(id="person_sam", entity_id="person.sam", push=push)
    return SimpleNamespace(people=SimpleNamespace(list=lambda: [person]), ntfy_health=found)


def test_ntfy_is_not_set_up_until_somebody_has_a_topic(tmp_path) -> None:
    ntfy = BY_ID["ntfy"]
    assert ntfy.integration_status(ntfy_house(None, topic=None), Memory()).state == "off"
    assert ntfy.integration_status(SimpleNamespace(), Memory()).state == "off"
    waiting = ntfy.integration_status(ntfy_house(health(tmp_path, Clock())), Memory())
    assert waiting.state == "unknown"
    assert ntfy.live is False  # a Test never buzzes a phone


def test_ntfy_says_working_or_not_from_the_last_notification(tmp_path) -> None:
    clock = Clock(100.0)
    found = health(tmp_path, clock)
    ntfy, ctx = BY_ID["ntfy"], ntfy_house(found)

    found.delivered("https://ntfy.example.test/")
    clock.now = 200.0
    found.delivered("https://ntfy.example.test/")
    working = ntfy.integration_status(ctx, Memory())
    assert (working.state, working.since, working.host) == ("ok", 100.0, "ntfy.example.test")
    assert working.extra["delivery"]["last_ok"] == 200.0
    assert working.extra["delivery"]["last_failed"] is None

    clock.now = 300.0
    found.failed("https://ntfy.example.test/", status=403)
    clock.now = 400.0
    found.failed("https://ntfy.example.test/", error=httpx.ConnectTimeout("slow"))
    broken = ntfy.integration_status(ctx, Memory())
    assert (broken.state, broken.problem.code, broken.since) == ("problem", "timeout", 300.0)
    assert (broken.extra["delivery"]["last_ok"], broken.extra["delivery"]["last_failed"]) == (
        200.0, 400.0)

    # A restart remembers a failure nobody has looked at yet.
    again = BY_ID["ntfy"].integration_status(ntfy_house(health(tmp_path, clock)), Memory())
    assert (again.state, again.problem.code, again.since) == ("problem", "timeout", 300.0)

    clock.now = 500.0
    found.delivered("https://ntfy.example.test/")
    mended = ntfy.integration_status(ctx, Memory())
    assert (mended.state, mended.since) == ("ok", 500.0)


def test_each_kind_of_failure_has_its_code() -> None:
    assert failure_code(401) == failure_code(403) == "refused"
    assert failure_code(404) == "not_found"
    assert failure_code(500) == failure_code(429) == "error"
    assert failure_code(None, httpx.ConnectError("x")) == "no_answer"
    assert failure_code(None, httpx.ReadTimeout("x")) == "timeout"


def test_a_real_send_is_what_fills_it_in_and_nothing_private_is_kept(tmp_path) -> None:
    house = make(
        tmp_path,
        push_to=PersonPush(ntfy_url="https://ntfy.example.test/", ntfy_topic="sam-private-topic"),
    )
    store = JsonStore(tmp_path / "kept")
    house.ctx.ntfy_health = DeliveryHealth(store.collection(MEMORY_COLLECTION))
    house.secrets.set("people.person_sam.ntfy_token", "tk_secret_value")

    run(house, lambda: house.service.send(person="Sam", text="Dinner is ready"))
    assert house.ctx.ntfy_health.last_ok is not None
    assert house.ctx.ntfy_health.last_failed is None

    house.ntfy.status = 403
    run(house, lambda: house.service.send(person="Sam", text="Second call"))
    found = house.ctx.ntfy_health
    assert found.last_failed is not None and found.failure == "refused"
    assert BY_ID["ntfy"].integration_status(house.ctx, Memory()).state == "problem"

    on_disk = json.dumps(store.collection(MEMORY_COLLECTION).get("ntfy"))
    for private in ("sam-private-topic", "tk_secret_value", "Dinner", "Second call"):
        assert private not in on_disk
    assert "ntfy.example.test" in on_disk
    # Whose it was is kept by their record id, never their topic (#239).
    assert found.person("person_sam")["failure"] == "refused"


def ntfy_people(found: DeliveryHealth) -> SimpleNamespace:
    def person(slug: str, name: str = "", topic: str | None = "t") -> Person:
        push = PersonPush(ntfy_url="https://ntfy.example.test", ntfy_topic=topic) if topic else (
            PersonPush())
        return Person(id=f"person_{slug}", entity_id=f"person.{slug}", display_name=name, push=push)

    people = [person("sam", "Sam"), person("alex", "Alex"), person("pat", "Pat"),
              person("kim", "Kim", topic=None)]
    return SimpleNamespace(
        people=SimpleNamespace(list=lambda: people,
                               get=lambda pid: next((p for p in people if p.id == pid), None)),
        ntfy_health=found,
    )


def test_ntfy_says_whose_notifications_are_getting_through(tmp_path) -> None:
    clock = Clock(100.0)
    found = health(tmp_path, clock)
    ctx = ntfy_people(found)
    found.delivered("https://ntfy.example.test/", "person_sam")
    clock.now = 200.0
    found.failed("https://ntfy.example.test/", status=401, person_id="person_alex")
    clock.now = 300.0
    found.failed("https://ntfy.example.test/", status=401, person_id="person_alex")

    status = BY_ID["ntfy"].integration_status(ctx, Memory())
    people = status.extra["delivery"]["people"]
    # Not working first, then by name; nobody without a topic.
    assert [(p["name"], p["state"]) for p in people] == [
        ("Alex", "problem"), ("Pat", "unknown"), ("Sam", "ok")]
    alex = people[0]
    assert (alex["since"], alex["last_failed"], alex["problem"]) == (200.0, 300.0,
                                                                    {"code": "refused"})
    assert people[2]["last_ok"] == 100.0 and people[2]["problem"] is None

    # Alex's next one gets through: working again, and a restart remembers it all.
    clock.now = 400.0
    found.delivered("https://ntfy.example.test/", "person_alex")
    again = BY_ID["ntfy"].integration_status(ntfy_people(health(tmp_path, clock)), Memory())
    states = {p["name"]: p["state"] for p in again.extra["delivery"]["people"]}
    assert states == {"Alex": "ok", "Pat": "unknown", "Sam": "ok"}
    # Working again still says when the last one failed, and why.
    mended = next(p for p in again.extra["delivery"]["people"] if p["name"] == "Alex")
    assert (mended["last_ok"], mended["last_failed"], mended["problem"],
            mended["last_problem"]) == (400.0, 300.0, None, {"code": "refused"})


def test_the_row_is_not_working_while_anyone_s_are_not_arriving(tmp_path) -> None:
    clock = Clock(100.0)
    found = health(tmp_path, clock)
    found.failed("https://ntfy.example.test/", status=401, person_id="person_alex")
    clock.now = 200.0
    found.delivered("https://ntfy.example.test/", "person_sam")  # the house's last got through
    status = BY_ID["ntfy"].integration_status(ntfy_people(found), Memory())
    assert (status.state, status.problem.code, status.since) == ("problem", "refused", 100.0)
    assert (status.failing, status.total) == (1, 3)

    clock.now = 300.0
    found.delivered("https://ntfy.example.test/", "person_alex")
    mended = BY_ID["ntfy"].integration_status(ntfy_people(found), Memory())
    assert (mended.state, mended.failing, mended.total) == ("ok", 0, 3)


def test_ntfy_lists_its_people_before_anything_was_sent(tmp_path) -> None:
    status = BY_ID["ntfy"].integration_status(ntfy_people(health(tmp_path, Clock())), Memory())
    assert status.state == "unknown"
    assert [p["state"] for p in status.extra["delivery"]["people"]] == ["unknown"] * 3


def test_the_page_answer_carries_each_person_and_no_topic(tmp_path) -> None:
    from homeframe.api.integrations import entry
    from homeframe.integrations.powers import Facts

    found = health(tmp_path, Clock())
    found.failed("https://ntfy.example.test/", status=404, person_id="person_pat")
    ctx = ntfy_people(found)
    status = BY_ID["ntfy"].integration_status(ctx, Memory())
    out = entry(BY_ID["ntfy"], status, Facts(ctx, []))
    assert [p["name"] for p in out["delivery"]["people"]] == ["Pat", "Alex", "Sam"]
    assert '"t"' not in json.dumps(out["delivery"])  # the topic is never in the answer


def test_a_house_without_the_health_record_still_sends(tmp_path) -> None:
    house = make(
        tmp_path, push_to=PersonPush(ntfy_url="https://ntfy.example.test/", ntfy_topic="t1")
    )
    message = run(house, lambda: house.service.send(person="Sam", text="Hi"))
    assert house.service.message(message.id).pushed == ["ntfy"]
