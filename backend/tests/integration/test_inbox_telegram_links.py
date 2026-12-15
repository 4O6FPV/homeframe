"""The inbox's Telegram bot and photos by link (#136; inbox/telegram.py, inbox/links.py).

Against a fake Telegram Bot API and fake photo servers only (httpx mock
transports); names never resolve for real.

Pinned down here:

- nobody can send until linked: a stranger is told what the bot is, once, and
  nothing lands; a code links one person, works once, and only for a while;
  wrong guesses are cut off; groups are ignored; /stop unlinks;
- a linked person's photo, PDF, words and photo link land as waiting items
  as that person (via telegram), and the bot replies to confirm;
- the token is a secret: never returned, never in a log line, checked for shape;
- a photo by link is kept as the link, fetched only through the SSRF guard: a
  private address is refused unless it is the connected Immich, whose key goes
  to Immich only; what comes back must be a photo; the retention setting
  forgets the link.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import re
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from PIL import Image

from homeframe.inbox import telegram
from homeframe.inbox.service import service_of
from homeframe.inbox.settings import settings_of
from homeframe.inbox.telegram import TelegramApi, bot_of
from homeframe.standalone import ics
from tests.conftest import AdminClient, without_session

TOKEN = "123456789:AAH" + "x" * 32
PUBLIC = "93.184.216.34"
LAN = "192.168.50.20"


def _jpeg() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (32, 24), "white").save(out, "JPEG")
    return out.getvalue()


JPEG = _jpeg()
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


class FakeTelegram:
    """The Bot API methods the bot uses, in memory."""

    def __init__(self) -> None:
        self.updates: list[dict[str, Any]] = []
        self.sent: list[tuple[int, str]] = []
        self.files: dict[str, bytes] = {}
        self.calls: list[str] = []
        self.next_id = 100

    def message(self, chat: int, **fields: Any) -> None:
        self.next_id += 1
        kind = fields.pop("chat_type", "private")
        self.updates.append({"update_id": self.next_id, "message": {
            "message_id": self.next_id, "chat": {"id": chat, "type": kind},
            "from": {"id": fields.pop("sender", chat), "is_bot": False}, **fields}})

    def replies(self, chat: int) -> list[str]:
        return [text for to, text in self.sent if to == chat]

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.telegram.org"
        path = request.url.path
        if path.startswith("/file/"):
            _, _, token, name = path.split("/", 3)
            assert token == f"bot{TOKEN}"
            return httpx.Response(200, content=self.files[name])
        found = re.fullmatch(r"/bot([^/]+)/(\w+)", path)
        assert found, path
        if found.group(1) != TOKEN:
            return httpx.Response(401, json={"ok": False, "error_code": 401,
                                             "description": "Unauthorized"})
        method = found.group(2)
        self.calls.append(method)
        body = json.loads(request.content or b"{}")
        if method == "getMe":
            return httpx.Response(200, json={"ok": True, "result": {"username": "house_bot"}})
        if method == "getUpdates":
            waiting = [u for u in self.updates if u["update_id"] >= body.get("offset", 0)]
            return httpx.Response(200, json={"ok": True, "result": waiting})
        if method == "sendMessage":
            self.sent.append((body["chat_id"], body["text"]))
            return httpx.Response(200, json={"ok": True, "result": {}})
        if method == "getFile":
            name = f"photos/{body['file_id']}.bin"
            return httpx.Response(200, json={"ok": True, "result": {
                "file_id": body["file_id"], "file_path": name,
                "file_size": len(self.files.get(name, b""))}})
        return httpx.Response(404, json={"ok": False, "error_code": 404})


@pytest.fixture(autouse=True)
def _no_background_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    """The tests poll by hand; the app's own loop stays asleep."""
    async def asleep(self: Any) -> None:
        return None

    monkeypatch.setattr(telegram.TelegramBot, "start", asleep)


@pytest.fixture(autouse=True)
def resolved(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    names = {"photos.example.com": PUBLIC, "nas.example.com": LAN,
             "immich.example.com": LAN, "sneaky.example.com": "127.0.0.1"}

    async def resolve(host: str, port: int) -> list[str]:
        if host not in names:
            raise OSError("no such name")
        return [names[host]]

    monkeypatch.setattr(ics, "_resolve", resolve)
    return names


@pytest.fixture
def fake(app) -> FakeTelegram:
    tg = FakeTelegram()
    app.state.ctx.telegram_transport = httpx.MockTransport(tg.handler)
    return tg


class PhotoServers:
    def __init__(self) -> None:
        self.seen: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        host = request.headers["host"]
        if host == "photos.example.com":
            if request.url.path == "/flyer.jpg":
                return httpx.Response(200, content=JPEG)
            if request.url.path == "/page":
                return httpx.Response(200, content=b"<html>an event page</html>")
            if request.url.path == "/hop":
                return httpx.Response(302, headers={"location": "http://sneaky.example.com/x"})
        if host == "immich.example.com" and request.url.path.startswith("/api/assets/"):
            if request.headers.get("x-api-key") == "immich-key" or "key" in request.url.params:
                return httpx.Response(200, content=JPEG)
            return httpx.Response(401)
        return httpx.Response(404)


@pytest.fixture
def servers(app) -> PhotoServers:
    photos = PhotoServers()
    app.state.ctx.inbox_link_transport = httpx.MockTransport(photos.handler)
    return photos


def _turn_on(admin: AdminClient) -> None:
    said = admin.get("/api/inbox-settings").json()
    body = {k: v for k, v in said.items() if not k.startswith("has_")}
    saved = admin.put("/api/inbox-settings", json={**body, "telegram": {"enabled": True},
                                                   "telegram_token": TOKEN})
    assert saved.status_code == 200, saved.text


def _poll(app, fake: FakeTelegram) -> None:
    ctx = app.state.ctx

    async def once() -> None:
        api = TelegramApi(TOKEN, ctx.telegram_transport)
        try:
            await bot_of(ctx).poll_once(api, wait=0)
        finally:
            await api.close()

    asyncio.run(once())


def _person(admin: AdminClient, user_id: str = "sam", name: str = "Sam") -> None:
    made = admin.post("/api/users", json={"id": user_id, "name": name,
                                          "password": "a long enough password 1"})
    assert made.status_code == 201, made.text


def _code(admin: AdminClient, user_id: str = "sam") -> str:
    made = admin.post("/api/inbox-settings/telegram/code", json={"user": user_id})
    assert made.status_code == 200, made.text
    return made.json()["code"]


def test_the_token_is_a_secret_and_must_look_like_one(admin_client: AdminClient,
                                                      caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    said = admin_client.get("/api/inbox-settings").json()
    assert said["telegram"] == {"enabled": False} and said["has_telegram_token"] is False
    body = {k: v for k, v in said.items() if not k.startswith("has_")}
    bad = admin_client.put("/api/inbox-settings", json={**body, "telegram_token": "abc/../x"})
    assert bad.status_code == 422
    _turn_on(admin_client)
    said = admin_client.get("/api/inbox-settings")
    assert said.json()["has_telegram_token"] is True
    assert TOKEN not in said.text
    assert TOKEN.split(":")[1] not in caplog.text


def test_nobody_sends_until_linked_and_a_code_works_once(
    admin_client: AdminClient, app, fake: FakeTelegram
) -> None:
    _person(admin_client)
    early = admin_client.post("/api/inbox-settings/telegram/code", json={"user": "sam"})
    assert early.status_code == 422, "no code while Telegram is off"
    _turn_on(admin_client)

    fake.message(555, text="hello, let me in")
    fake.message(555, text="another try")
    _poll(app, fake)
    assert fake.replies(555) == [telegram.WELCOME], "a stranger is told once"
    assert admin_client.get("/api/inbox").json()["items"] == []

    code = _code(admin_client)
    state = admin_client.get("/api/inbox-settings/telegram").json()
    assert state["bot"] == "house_bot" and state["linked"] == []
    assert {"id": "sam", "name": "Sam"} in state["people"]
    stored = json.dumps(bot_of(app.state.ctx)._col.list_all())  # noqa: SLF001
    assert code not in stored, "a code is kept only as its hash"

    fake.message(555, text=f"/start {code.lower()}")
    fake.message(777, text=f"/start {code}")  # someone else, too late
    fake.message(888, text=f"/link {code}", chat_type="group")  # a group: ignored
    _poll(app, fake)
    assert fake.replies(555)[-1].startswith("Linked as Sam.")
    assert fake.replies(777) == [telegram.WRONG_CODE]
    assert fake.replies(888) == []
    linked = admin_client.get("/api/inbox-settings/telegram").json()["linked"]
    assert [(p["user"], p["name"]) for p in linked] == [("sam", "Sam")]
    assert "555" not in json.dumps(linked), "a chat id is never shown"


def test_wrong_guesses_are_cut_off_and_old_codes_do_not_work(
    admin_client: AdminClient, app, fake: FakeTelegram, monkeypatch: pytest.MonkeyPatch
) -> None:
    _person(admin_client)
    _turn_on(admin_client)
    for _ in range(telegram.TRIES_PER_HOUR):
        fake.message(555, text="/start WRONG123")
    code = _code(admin_client)
    fake.message(555, text=f"/start {code}")
    _poll(app, fake)
    assert fake.replies(555)[-1] == telegram.TOO_MANY_TRIES
    assert admin_client.get("/api/inbox-settings/telegram").json()["linked"] == []

    old = _code(admin_client)
    real_time = telegram.time.time
    monkeypatch.setattr(telegram.time, "time", lambda: real_time() + telegram.CODE_TTL + 1)
    fake.message(556, text=f"/start {old}")
    _poll(app, fake)
    assert fake.replies(556) == [telegram.WRONG_CODE]


def test_a_linked_person_sends_photos_pdfs_words_and_links(
    admin_client: AdminClient, app, fake: FakeTelegram, servers: PhotoServers
) -> None:
    _person(admin_client)
    _turn_on(admin_client)
    fake.message(555, text=f"/start {_code(admin_client)}")
    _poll(app, fake)

    fake.files["photos/p-big.bin"] = JPEG
    fake.files["photos/doc-1.bin"] = PDF
    fake.message(555, photo=[{"file_id": "p-small", "width": 90, "file_size": 10},
                             {"file_id": "p-big", "width": 1280, "file_size": len(JPEG)}],
                 caption="school flyer")
    fake.message(555, document={"file_id": "doc-1", "mime_type": "application/pdf",
                                "file_name": "menu.pdf", "file_size": len(PDF)})
    fake.message(555, document={"file_id": "doc-2", "mime_type": "application/zip"})
    fake.message(555, text="Soccer on Tuesday at 5")
    fake.message(555, text="https://photos.example.com/flyer.jpg")
    fake.message(555, text="https://photos.example.com/page")
    fake.message(555, sticker={"file_id": "s"})
    _poll(app, fake)

    replies = fake.replies(555)[1:]
    assert replies == [telegram.ADDED, telegram.ADDED,
                       "Only a photo or a PDF can go to the household inbox.",
                       telegram.ADDED, telegram.ADDED, telegram.ADDED, telegram.WHAT]
    items = list(reversed(admin_client.get("/api/inbox").json()["items"]))
    assert [(i["kind"], i["via"], i["by_name"], i["status"]) for i in items] == [
        ("photo", "telegram", "Sam", "pending"), ("pdf", "telegram", "Sam", "pending"),
        ("text", "telegram", "Sam", "pending"), ("photo", "telegram", "Sam", "pending"),
        ("text", "telegram", "Sam", "pending")]
    assert items[0]["note"] == "school flyer" and items[1]["name"] == "menu.pdf"
    assert items[3]["link_host"] == "photos.example.com" and items[3]["file"] is True
    assert items[4]["text"] == "https://photos.example.com/page", "a page stays words"
    stored = app.state.ctx._household_inbox.get(items[0]["id"])  # noqa: SLF001
    assert stored["by"] == "user:sam", "as that person: the phone's approval rules apply"

    fake.message(555, text="/stop")
    fake.message(555, text="still there?")
    _poll(app, fake)
    assert fake.replies(555)[-2:] == [telegram.UNLINKED, telegram.WELCOME]
    assert len(admin_client.get("/api/inbox").json()["items"]) == 5


def test_an_admin_unlinks_and_a_phone_links_its_own_person(
    admin_client: AdminClient, app, fake: FakeTelegram
) -> None:
    from tests.integration.test_household_inbox import _phone

    headers = _phone(admin_client)  # Sam's own app
    _turn_on(admin_client)
    with without_session(admin_client) as raw:
        made = raw.post("/api/agent/personal/inbox/telegram-code", headers=headers)
        assert made.status_code == 200, made.text
        refused = raw.post("/api/agent/personal/inbox/telegram-code")
        assert refused.status_code in (401, 403)
    fake.message(555, text=f"/start {made.json()['code']}")
    _poll(app, fake)
    assert fake.replies(555)[-1].startswith("Linked as Sam.")
    gone = admin_client.delete("/api/inbox-settings/telegram/links/sam")
    assert gone.json() == {"ok": True}
    fake.message(555, text="hello")
    _poll(app, fake)
    assert fake.replies(555)[-1] == telegram.WELCOME
    assert admin_client.get("/api/inbox").json()["items"] == []


def test_a_refused_token_is_said_plainly(admin_client: AdminClient, app, fake) -> None:
    _turn_on(admin_client)
    wrong = "987654321:BBH" + "y" * 32
    app.state.ctx.secrets.set("inbox.telegram_token", wrong)
    said = admin_client.post("/api/inbox-settings/test-telegram")
    assert said.status_code == 422
    assert "refused the bot token" in said.json()["detail"]
    assert wrong not in said.text


# --- photos by link ------------------------------------------------------------------


def test_a_photo_link_is_kept_as_the_link_and_read_through_the_guard(
    admin_client: AdminClient, app, servers: PhotoServers
) -> None:
    added = admin_client.post("/api/inbox/link", json={
        "url": "https://photos.example.com/flyer.jpg", "note": "the flyer"})
    assert added.status_code == 200, added.text
    item = added.json()
    assert item["kind"] == "photo" and item["file"] is True and item["note"] == "the flyer"
    kept = Path(app.state.ctx.settings.data_dir) / "inbox"
    assert not kept.exists() or not list(kept.iterdir()), "nothing is written to disk"
    shown = admin_client.get(f"/api/inbox/{item['id']}/file")
    assert shown.status_code == 200 and shown.content == JPEG
    assert shown.headers["content-type"] == "image/jpeg"
    assert "sandbox" in shown.headers["content-security-policy"]
    # Pinned to the checked address, the name kept for the Host header.
    assert all(r.url.host == PUBLIC for r in servers.seen)

    store = settings_of(app.state.ctx)
    store.save(store.get().model_copy(update={"retention_days": 1}))
    assert service_of(app.state.ctx).purge(time.time() + 2 * 86400) == 1
    record = app.state.ctx._household_inbox.get(item["id"])  # noqa: SLF001
    assert record["link"] == "", "the retention setting forgets the link too"
    assert admin_client.get(f"/api/inbox/{item['id']}/file").status_code == 404


@pytest.mark.parametrize(("url", "words"), [
    ("https://nas.example.com/photo.jpg", "private network"),
    ("http://sneaky.example.com/x.jpg", "private network"),
    ("https://photos.example.com/hop", "private network"),
    ("https://photos.example.com/page", "not a photo"),
    ("file:///etc/passwd", "not a web link"),
    ("https://user:pw@photos.example.com/flyer.jpg", "user name and password"),
    ("https://nowhere.example.com/a.jpg", "No website"),
])
def test_links_that_are_not_photos_the_house_may_fetch_are_refused(
    admin_client: AdminClient, servers: PhotoServers, url: str, words: str
) -> None:
    said = admin_client.post("/api/inbox/link", json={"url": url})
    assert said.status_code == 422, said.text
    assert words.lower() in said.json()["detail"].lower()
    assert admin_client.get("/api/inbox").json()["items"] == []
    assert all(r.url.host not in (LAN, "127.0.0.1") for r in servers.seen)


def test_the_connected_immich_is_the_one_private_host_and_gets_its_key(
    admin_client: AdminClient, app, servers: PhotoServers
) -> None:
    app.state.ctx.immich_config.save("https://immich.example.com", api_key="immich-key")
    asset = "0c8a9c84-5d7e-4f6a-9b1c-2d3e4f5a6b7c"
    added = admin_client.post("/api/inbox/link",
                              json={"url": f"https://immich.example.com/photos/{asset}"})
    assert added.status_code == 200, added.text
    (asked,) = servers.seen
    assert asked.url.host == LAN and asked.headers["host"] == "immich.example.com"
    assert asked.url.path == f"/api/assets/{asset}/thumbnail"
    assert asked.headers["x-api-key"] == "immich-key"

    shared = admin_client.post("/api/inbox/link", json={
        "url": f"https://immich.example.com/share/abcKEY123/photos/{asset}"})
    assert shared.status_code == 200, shared.text
    assert "x-api-key" not in servers.seen[-1].headers, "a shared link's own key suffices"
    assert servers.seen[-1].url.params["key"] == "abcKEY123"

    album = admin_client.post("/api/inbox/link",
                              json={"url": "https://immich.example.com/albums/abc"})
    assert album.status_code == 422 and "not one photo" in album.json()["detail"]
    other = admin_client.post("/api/inbox/link", json={"url": "https://nas.example.com/a.jpg"})
    assert other.status_code == 422, "another private host stays refused"


def test_someone_signed_in_gets_a_code_for_themselves_only(
    admin_client: AdminClient, app, fake: FakeTelegram
) -> None:
    assert admin_client.get("/api/inbox-settings/telegram/me").json() == {
        "enabled": False, "bot": "", "linked": False}
    _turn_on(admin_client)
    made = admin_client.post("/api/inbox-settings/telegram/me/code")
    assert made.status_code == 200, made.text
    fake.message(555, text=f"/start {made.json()['code']}")
    _poll(app, fake)
    mine = admin_client.get("/api/inbox-settings/telegram/me").json()
    assert mine == {"enabled": True, "bot": "house_bot", "linked": True}
    with without_session(admin_client) as raw:
        assert raw.get("/api/inbox-settings/telegram/me").status_code == 401
        assert raw.post("/api/inbox-settings/telegram/me/code").status_code in (401, 403)


def test_one_link_shared_from_a_phone_is_kept_as_a_photo_link(
    admin_client: AdminClient, servers: PhotoServers
) -> None:
    from tests.integration.test_household_inbox import _phone

    headers = _phone(admin_client)
    with without_session(admin_client) as raw:
        for text in ("https://photos.example.com/flyer.jpg", "https://photos.example.com/page",
                     "https://nas.example.com/photo.jpg"):
            shared = raw.post("/api/agent/personal/share", headers=headers,
                              data={"to": "inbox", "text": text})
            assert shared.status_code == 200, shared.text
    items = list(reversed(admin_client.get("/api/inbox").json()["items"]))
    assert [(i["kind"], i.get("link_host")) for i in items] == [
        ("photo", "photos.example.com"), ("text", None), ("text", None)]
    assert all(r.url.host != LAN for r in servers.seen), "a private host stays unfetched"
