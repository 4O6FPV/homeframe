"""The inbox on Signal, through signal-cli-rest-api (#136; inbox/signal_bot.py).

Against a fake signal-cli-rest-api only (an httpx mock transport, and a fake
websocket for json-rpc mode). The fake answers in the shapes a real container
gave (bbernhard/signal-cli-rest-api 0.102, normal and json-rpc modes, with an
unregistered number): `/v1/about`, `/v1/accounts`, the 400 for a number that is
not registered, the 404 for an attachment that is not there. A message's
envelope is signal-cli's JSON as the container passes it on.

Pinned down here: off and asleep until turned on; nobody sends until linked
with a one-time code; groups, receipts and the number's own messages are
ignored; a linked person's photo, PDF, words and links land as theirs (via
signal) and are confirmed; json-rpc mode reads the websocket; the Test button
says plainly when the number is not registered.
"""

from __future__ import annotations

import asyncio
import io
import json
from typing import Any

import httpx
import pytest
from PIL import Image

from homeframe.inbox import signal_bot, telegram
from homeframe.inbox.signal_bot import SignalApi, bot_of
from tests.conftest import AdminClient, without_session

URL = "http://signal.example.test:8080"
NUMBER = "+15550100"
SAM = "+15550111"
SAM_ID = "0b6f9a1e-1111-4c8e-9a51-2f6a8f1b0001"


def _jpeg() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (32, 24), "white").save(out, "JPEG")
    return out.getvalue()


JPEG = _jpeg()
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


class FakeSignal:
    """signal-cli-rest-api's few routes, in memory."""

    def __init__(self, mode: str = "normal") -> None:
        self.mode = mode
        self.registered = [NUMBER]
        self.waiting: list[dict[str, Any]] = []
        self.sent: list[tuple[str, str]] = []
        self.files: dict[str, bytes] = {}
        self.deleted: list[str] = []
        self.ts = 1766000000000

    def message(self, source: str = SAM, uuid: str | None = SAM_ID, **data: Any) -> None:
        self.ts += 1
        envelope: dict[str, Any] = {"source": source, "sourceNumber": source,
                                    "sourceUuid": uuid, "sourceName": "Sam",
                                    "sourceDevice": 1, "timestamp": self.ts}
        if data.pop("receipt", False):
            envelope["receiptMessage"] = {"when": self.ts, "isDelivery": True}
        else:
            envelope["dataMessage"] = {"timestamp": self.ts, "message": data.pop("text", None),
                                       "expiresInSeconds": 0, "viewOnce": False, **data}
        self.waiting.append({"envelope": envelope, "account": NUMBER})

    def replies(self, to: str = SAM) -> list[str]:
        return [text for who, text in self.sent if who == to]

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.url.host == "signal.example.test"
        path = request.url.path
        if path == "/v1/about":
            return httpx.Response(200, json={"versions": ["v1", "v2"], "build": 2,
                                             "mode": self.mode, "version": "0.102"})
        if path == "/v1/accounts":
            return httpx.Response(200, json=self.registered)
        if path.startswith("/v1/receive/"):
            if path.removeprefix("/v1/receive/") not in self.registered:
                return httpx.Response(400, json={"error": f"User {NUMBER} is not registered.\n"})
            out, self.waiting = self.waiting, []
            return httpx.Response(200, json=out)
        if path == "/v2/send":
            body = json.loads(request.content)
            assert body["number"] == NUMBER
            self.sent.append((body["recipients"][0], body["message"]))
            return httpx.Response(201, json={"timestamp": "1"})
        if path.startswith("/v1/attachments/"):
            name = path.removeprefix("/v1/attachments/")
            if name not in self.files:
                return httpx.Response(404, json={"error": "No attachment with that name found"})
            if request.method == "DELETE":
                self.deleted.append(name)
                return httpx.Response(204)
            return httpx.Response(200, content=self.files[name])
        return httpx.Response(404)


@pytest.fixture(autouse=True)
def _no_background_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    async def asleep(self: Any) -> None:
        return None

    monkeypatch.setattr(telegram.TelegramBot, "start", asleep)


@pytest.fixture
def fake(app) -> FakeSignal:
    sig = FakeSignal()
    app.state.ctx.signal_transport = httpx.MockTransport(sig.handler)
    return sig


def _turn_on(admin: AdminClient, number: str = NUMBER) -> None:
    said = admin.get("/api/inbox-settings").json()
    body = {k: v for k, v in said.items() if not k.startswith("has_")}
    saved = admin.put("/api/inbox-settings", json={
        **body, "signal": {"enabled": True, "url": URL + "/", "number": number}})
    assert saved.status_code == 200, saved.text


def _api(app) -> SignalApi:
    return SignalApi(URL, NUMBER, app.state.ctx.signal_transport)


def _poll(app) -> None:
    async def once() -> None:
        api = _api(app)
        try:
            await bot_of(app.state.ctx).poll_once(api, wait=0)
        finally:
            await api.close()

    asyncio.run(once())


def _person(admin: AdminClient) -> None:
    made = admin.post("/api/users", json={"id": "sam", "name": "Sam",
                                          "password": "a long enough password 1"})
    assert made.status_code == 201, made.text


def _code(admin: AdminClient) -> str:
    made = admin.post("/api/inbox-settings/signal/code", json={"user": "sam"})
    assert made.status_code == 200, made.text
    assert made.json()["link"] == f"https://signal.me/#p/{NUMBER}"
    return made.json()["code"]


def test_off_by_default_and_the_settings_are_checked(admin_client: AdminClient) -> None:
    said = admin_client.get("/api/inbox-settings").json()
    assert said["signal"] == {"enabled": False, "url": "", "number": ""}
    body = {k: v for k, v in said.items() if not k.startswith("has_")}
    for bad in ({"url": "signal.local"}, {"number": "5550100"}, {"url": "http://x@y"}):
        got = admin_client.put("/api/inbox-settings", json={
            **body, "signal": {"enabled": True, "url": URL, "number": NUMBER, **bad}})
        assert got.status_code == 422, bad
    ok = admin_client.put("/api/inbox-settings", json={
        **body, "signal": {"enabled": True, "url": URL, "number": "+1 (555) 010-0"}})
    assert ok.json()["signal"]["number"] == "+15550100"


def test_nobody_sends_until_linked_and_a_code_works_once(
    admin_client: AdminClient, app, fake: FakeSignal
) -> None:
    _person(admin_client)
    early = admin_client.post("/api/inbox-settings/signal/code", json={"user": "sam"})
    assert early.status_code == 422, "no code while Signal is off"
    _turn_on(admin_client)

    fake.message(text="hello")
    fake.message(text="hello again")
    _poll(app)
    assert fake.replies() == [signal_bot.WELCOME], "a stranger is told once"
    assert admin_client.get("/api/inbox").json()["items"] == []

    code = _code(admin_client)
    fake.message(text=code.lower(), groupInfo={"groupId": "g1", "type": "DELIVER"})
    fake.message(text=code.lower())
    fake.message(source="+15550122", uuid=None, text=f"link {code}")  # too late
    _poll(app)
    assert fake.replies() == [signal_bot.WELCOME, "Linked as Sam. Photos, PDFs, links and "
                              "messages you send here go to the household inbox. Send /stop "
                              "to unlink."]
    assert fake.replies("+15550122") == [signal_bot.WRONG_CODE]
    state = admin_client.get("/api/inbox-settings/signal").json()
    assert state["bot"] == NUMBER and [p["user"] for p in state["linked"]] == ["sam"]
    assert SAM not in json.dumps(state) and SAM_ID not in json.dumps(state)


def test_a_linked_person_sends_photos_pdfs_words_and_stops(
    admin_client: AdminClient, app, fake: FakeSignal
) -> None:
    _person(admin_client)
    _turn_on(admin_client)
    fake.message(text=f"/start {_code(admin_client)}")
    _poll(app)

    fake.files["a1.jpg"] = JPEG
    fake.files["a2.pdf"] = PDF
    fake.message(text="school flyer", attachments=[
        {"contentType": "image/jpeg", "filename": None, "id": "a1.jpg", "size": len(JPEG)}])
    fake.message(attachments=[{"contentType": "application/pdf", "filename": "menu.pdf",
                               "id": "a2.pdf", "size": len(PDF)}])
    fake.message(attachments=[{"contentType": "application/zip", "id": "a3.zip", "size": 9}])
    fake.message(attachments=[{"contentType": "image/jpeg", "id": "big.jpg",
                               "size": telegram.DOWNLOAD_MAX + 1}])
    fake.message(text="Soccer on Tuesday at 5")
    fake.message(receipt=True)
    fake.message(source=NUMBER, uuid="own", text="from the number itself")
    fake.message(text=None)
    _poll(app)

    assert fake.replies()[1:] == [
        telegram.ADDED, telegram.ADDED, "Only a photo or a PDF can go to the household inbox.",
        "That file is larger than 20 MB.", telegram.ADDED, telegram.WHAT]
    items = list(reversed(admin_client.get("/api/inbox").json()["items"]))
    assert [(i["kind"], i["via"], i["by_name"], i["status"]) for i in items] == [
        ("photo", "signal", "Sam", "pending"), ("pdf", "signal", "Sam", "pending"),
        ("text", "signal", "Sam", "pending")]
    assert items[0]["note"] == "school flyer" and items[1]["name"] == "menu.pdf"
    assert fake.deleted == ["a1.jpg", "a2.pdf"], "taken attachments are not left behind"

    fake.message(text="/stop")
    fake.message(text="still there?")
    _poll(app)
    assert fake.replies()[-2:] == [telegram.UNLINKED, signal_bot.WELCOME]
    assert admin_client.get("/api/inbox-settings/signal").json()["linked"] == []


def test_json_rpc_mode_reads_the_websocket(admin_client: AdminClient, app,
                                           fake: FakeSignal) -> None:
    _person(admin_client)
    _turn_on(admin_client)
    fake.mode = "json-rpc"
    opened: list[str] = []

    class Socket:
        def __init__(self, frames: list[str]) -> None:
            self.frames = frames

        async def __aenter__(self) -> Socket:
            return self

        async def __aexit__(self, *_: Any) -> None:
            return None

        def __aiter__(self) -> Any:
            async def gen() -> Any:
                for frame in self.frames:
                    yield frame
            return gen()

    def connect(url: str, **_: Any) -> Socket:
        opened.append(url)
        frames = [json.dumps(m) for m in fake.waiting] + ["not json"]
        fake.waiting = []
        return Socket(frames)

    app.state.ctx.signal_ws_connect = connect
    fake.message(text=_code(admin_client))
    fake.message(text="Dentist Friday at 3")

    async def once() -> None:
        api = _api(app)
        try:
            assert await api.mode() == "json-rpc"
            await bot_of(app.state.ctx).listen(api)
        finally:
            await api.close()

    asyncio.run(once())
    assert opened == [f"ws://signal.example.test:8080/v1/receive/{NUMBER}"]
    assert fake.replies()[-1] == telegram.ADDED
    assert [i["via"] for i in admin_client.get("/api/inbox").json()["items"]] == ["signal"]


def test_the_test_button_says_whether_the_number_is_registered(
    admin_client: AdminClient, app, fake: FakeSignal
) -> None:
    _turn_on(admin_client)
    ok = admin_client.post("/api/inbox-settings/test-signal")
    assert ok.status_code == 200 and "normal mode" in ok.json()["message"]
    fake.registered = []
    no = admin_client.post("/api/inbox-settings/test-signal")
    assert no.status_code == 422 and "isn't registered" in no.text

    async def poll() -> str:
        api = _api(app)
        try:
            await bot_of(app.state.ctx).poll_once(api, wait=0)
        except signal_bot.SignalError as exc:
            return signal_bot.status_words(exc)
        finally:
            await api.close()
        return ""

    assert "isn't registered" in asyncio.run(poll())


def test_someone_signed_in_links_themselves_only(admin_client: AdminClient,
                                                 fake: FakeSignal) -> None:
    mine = admin_client.get("/api/inbox-settings/signal/me").json()
    assert mine == {"enabled": False, "bot": "", "linked": False}
    _turn_on(admin_client)
    mine = admin_client.get("/api/inbox-settings/signal/me").json()
    assert mine == {"enabled": True, "bot": NUMBER, "linked": False}
    made = admin_client.post("/api/inbox-settings/signal/me/code")
    assert made.status_code == 200 and len(made.json()["code"]) == telegram.CODE_LENGTH


def test_a_phone_links_its_own_person_and_nobody_else(admin_client: AdminClient, app,
                                                      fake: FakeSignal) -> None:
    from tests.integration.test_household_inbox import _phone

    headers = _phone(admin_client)  # Sam's own app
    with without_session(admin_client) as raw:
        early = raw.post("/api/agent/personal/inbox/signal-code", headers=headers)
        assert early.status_code == 422, "no code while Signal is off"
    _turn_on(admin_client)
    with without_session(admin_client) as raw:
        made = raw.post("/api/agent/personal/inbox/signal-code", headers=headers)
        assert made.status_code == 200, made.text
        assert made.json()["link"] == f"https://signal.me/#p/{NUMBER}"
        assert made.json()["bot"] == NUMBER
        refused = raw.post("/api/agent/personal/inbox/signal-code")
        assert refused.status_code in (401, 403)
    fake.message(text=made.json()["code"].lower())
    _poll(app)
    assert fake.replies()[-1].startswith("Linked as Sam.")
