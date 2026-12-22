"""Send to the house on Signal, through the household's own signal-cli-rest-api (off by default).

Signal has no bot API of its own. Many households already run
[signal-cli-rest-api](https://github.com/bbernhard/signal-cli-rest-api) (Home
Assistant's Signal Messenger integration talks to it), with a number of their
own registered in it. The household gives its address and that number under
Inbox settings; Homeframe reads the number's messages from it on the home
network, so nothing of Homeframe is reachable from the internet.

How messages are read depends on the container's `MODE` (`GET /v1/about`):

- `normal` and `native`: `GET /v1/receive/{number}?timeout=N`, asked again and
  again (a long poll: signal-cli waits up to N seconds for something to come);
- `json-rpc`: one websocket on `/v1/receive/{number}`, a message per frame.

Replies go out with `POST /v2/send`; attachments come from
`GET /v1/attachments/{id}` and are deleted there once taken.

**Who may send, and what lands**: the same as the Telegram bot
(inbox/telegram.py), which this reuses: nobody until linked with a one-time
code (sent to the number as `/start CODE`, `link CODE` or the code alone), a
private chat only (a group's messages are ignored), `/stop` unlinks, the same
tries and items per hour, the same 20 MB cap, and the same waiting items
(`via` signal). Senders are kept by their Signal account id (or number when
there is none) and never shown.
"""

from __future__ import annotations

import asyncio
import json
import re
import secrets
import time
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from homeframe.core.errors import Invalid
from homeframe.core.logging import get_logger
from homeframe.inbox import telegram as tg
from homeframe.inbox.settings import settings_of
from homeframe.panels.inbox import inbox_of

log = get_logger(__name__)

COLLECTION = "inbox_signal"
#: How long signal-cli waits for a message in one `receive` (normal and native modes).
POLL_SECONDS = 20
_ATTACHMENT_ID = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")
_CODE = re.compile(rf"^[{tg.CODE_LETTERS}]{{{tg.CODE_LENGTH}}}$")

WELCOME = ("This is a household's own Homeframe number. To send things to it, ask for a "
           "link code in Homeframe, then send the code here.")
WRONG_CODE = "That code didn't work. Codes work once, for 15 minutes. Ask for a new one."


class SignalError(Exception):
    """signal-cli-rest-api said no, or did not answer. `code` is its HTTP status (0: none)."""

    def __init__(self, message: str, code: int = 0) -> None:
        super().__init__(message)
        self.code = code


def _words(response: httpx.Response) -> str:
    try:
        said = response.json()
    except ValueError:
        return response.text[:200]
    return str(said.get("error") or "").strip()[:200] if isinstance(said, dict) else ""


class SignalApi:
    """The few signal-cli-rest-api calls used, over one client."""

    def __init__(self, url: str, number: str,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.url = url.rstrip("/")
        self.number = number
        self._client = httpx.AsyncClient(
            base_url=self.url, timeout=httpx.Timeout(15.0, read=POLL_SECONDS + 30.0),
            follow_redirects=False, trust_env=False, transport=transport,
            headers={"User-Agent": "Homeframe household inbox"})

    async def close(self) -> None:
        await self._client.aclose()

    async def _call(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            response = await self._client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise SignalError(f"signal-cli-rest-api did not answer ({type(exc).__name__})."
                              ) from None
        if response.status_code >= 400:
            raise SignalError(_words(response) or f"It answered {response.status_code}.",
                              response.status_code)
        return response

    async def mode(self) -> str:
        said = (await self._call("GET", "/v1/about")).json()
        return str(said.get("mode") or "normal") if isinstance(said, dict) else "normal"

    async def accounts(self) -> list[str]:
        said = (await self._call("GET", "/v1/accounts")).json()
        return [str(a) for a in said] if isinstance(said, list) else []

    def _path(self) -> str:
        return f"/v1/receive/{quote(self.number, safe='+')}"

    async def receive(self, wait: int = POLL_SECONDS) -> list[Any]:
        said = (await self._call("GET", self._path(), params={"timeout": wait})).json()
        return said if isinstance(said, list) else []

    def websocket_url(self) -> str:
        parts = urlsplit(self.url)
        scheme = "wss" if parts.scheme == "https" else "ws"
        return f"{scheme}://{parts.netloc}{parts.path}{self._path()}"

    async def download(self, attachment_id: str, size: int) -> bytes:
        if not _ATTACHMENT_ID.match(attachment_id) or ".." in attachment_id:
            raise SignalError("signal-cli-rest-api gave a file that cannot be fetched.")
        if size > tg.DOWNLOAD_MAX:
            raise Invalid("That file is larger than 20 MB.")
        try:
            async with self._client.stream("GET", f"/v1/attachments/{attachment_id}") as got:
                if got.status_code != 200:
                    raise SignalError(f"It answered {got.status_code}.", got.status_code)
                chunks: list[bytes] = []
                total = 0
                async for chunk in got.aiter_bytes():
                    total += len(chunk)
                    if total > tg.DOWNLOAD_MAX:
                        raise Invalid("That file is larger than 20 MB.")
                    chunks.append(chunk)
        except httpx.HTTPError as exc:
            raise SignalError(f"signal-cli-rest-api did not answer ({type(exc).__name__})."
                              ) from None
        try:  # kept on its disk otherwise
            await self._client.delete(f"/v1/attachments/{attachment_id}")
        except httpx.HTTPError:
            pass
        return b"".join(chunks)

    async def reply(self, to: str, text: str) -> None:
        try:
            await self._call("POST", "/v2/send", json={
                "message": text, "number": self.number, "recipients": [to]})
        except SignalError as exc:
            log.info("inbox_signal_reply_failed", code=exc.code)


class SignalBot(tg.TelegramBot):
    """The Telegram bot's links, codes and limits; Signal's messages and replies.

    A chat key is the sender's Signal account id (a UUID), or their number when
    signal-cli gives no id.
    """

    def __init__(self, ctx: Any) -> None:
        super().__init__(ctx)
        self._col = ctx.store.collection(COLLECTION, revisions=False)

    def make_code(self, user_id: str) -> dict[str, Any]:
        if self._ctx.users.get(user_id) is None:
            raise Invalid("Choose someone who has an account.")
        signal = settings_of(self._ctx).get().signal
        if not (signal.enabled and signal.url and signal.number):
            raise Invalid("Turn on Signal and save its address and number first.")
        now = time.time()
        code = "".join(secrets.choice(tg.CODE_LETTERS) for _ in range(tg.CODE_LENGTH))
        codes = {h: c for h, c in (self._get("codes").get("codes") or {}).items()
                 if float(c.get("expires") or 0) > now and c.get("user") != user_id}
        codes[tg._hash(code)] = {"user": user_id, "expires": now + tg.CODE_TTL}  # noqa: SLF001
        if len(codes) > tg.CODES_MAX:
            codes = dict(sorted(codes.items(), key=lambda kv: kv[1]["expires"])[-tg.CODES_MAX:])
        self._put("codes", {"codes": codes})
        return {"code": code, "expires": now + tg.CODE_TTL, "bot": signal.number,
                "link": f"https://signal.me/#p/{signal.number}"}

    def settings_changed(self, *, token_changed: bool = False) -> None:
        self._set_state(error="")
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._wake.set)

    def _api(self) -> SignalApi | None:  # type: ignore[override]
        signal = settings_of(self._ctx).get().signal
        if not (signal.enabled and signal.url and signal.number):
            return None
        return SignalApi(signal.url, signal.number, getattr(self._ctx, "signal_transport", None))

    async def _run(self) -> None:
        backoff = 0.0
        while True:
            api = self._api()
            if api is None:
                await self._sleep(300)
                continue
            try:
                if await api.mode() == "json-rpc":
                    await self.listen(api)
                else:
                    await self.poll_once(api)
                if self.state().get("error"):
                    self._set_state(error="")
                backoff = 0.0
            except asyncio.CancelledError:
                raise
            except SignalError as exc:
                self._set_state(error=status_words(exc))
                log.warning("inbox_signal_failed", code=exc.code)
                backoff = min(max(backoff * 2, 5.0), 300.0)
                await self._sleep(backoff)
            except Exception:  # noqa: BLE001 - the loop goes on
                log.exception("inbox_signal_loop_failed")
                await self._sleep(30)
            finally:
                await api.close()

    async def poll_once(self, api: SignalApi, *, wait: int = POLL_SECONDS) -> int:  # type: ignore[override]
        """Normal and native modes: one `receive`, each message handled; how many came."""
        found = await api.receive(wait)
        for one in found:
            await self._one(api, one)
        return len(found)

    async def listen(self, api: SignalApi) -> None:
        """json-rpc mode: one websocket, until it closes (the loop opens it again)."""
        connect = getattr(self._ctx, "signal_ws_connect", None)
        if connect is None:
            from websockets.asyncio.client import connect
        try:
            async with connect(api.websocket_url(), open_timeout=15,
                               max_size=1024 * 1024) as socket:
                async for frame in socket:
                    try:
                        said = json.loads(frame)
                    except ValueError:
                        continue
                    if isinstance(said, dict) and "error" in said and "envelope" not in said:
                        raise SignalError(str(said.get("error") or "")[:200])
                    await self._one(api, said)
        except (OSError, TimeoutError) as exc:
            raise SignalError(f"signal-cli-rest-api did not answer ({type(exc).__name__})."
                              ) from None
        except Exception as exc:
            if type(exc).__module__.startswith("websockets"):
                raise SignalError(f"The connection dropped ({type(exc).__name__}).") from None
            raise

    async def _one(self, api: SignalApi, said: Any) -> None:
        try:
            async with self._lock:
                await self.handle(api, said)  # type: ignore[arg-type]
        except Exception:  # noqa: BLE001 - one bad message does not stop the rest
            log.exception("inbox_signal_message_failed")

    # --- one message ------------------------------------------------------------

    async def handle(self, api: SignalApi, said: dict[str, Any]) -> None:  # type: ignore[override]
        envelope = said.get("envelope") if isinstance(said, dict) else None
        if not isinstance(envelope, dict):
            return
        data = envelope.get("dataMessage")
        if not isinstance(data, dict):
            return  # receipts, typing, and what the number itself sent elsewhere
        # A private chat only: a group's messages are not anyone's.
        if data.get("groupInfo") or data.get("groupV2"):
            return
        number = str(envelope.get("sourceNumber") or envelope.get("source") or "")
        key = str(envelope.get("sourceUuid") or number)
        if not key or number == api.number:
            return
        to = number or key
        text = str(data.get("message") or "").strip()
        words = text.split()
        command = words[0].lower() if words else ""
        user = self._user_of(key)

        code = ""
        if command in ("/start", "/link", "link") and len(words) == 2:
            code = words[1]
        elif len(words) == 1 and user is None and _CODE.match(tg._clean_code(text)):  # noqa: SLF001
            code = text
        if code:
            await self._link_key(api, key, to, code)
            return
        if user is None:
            if time.monotonic() - self._told.get(key, -7200.0) > 3600:  # type: ignore[call-overload]
                self._told[key] = time.monotonic()  # type: ignore[index]
                await api.reply(to, WELCOME)
            return
        if command in ("/stop", "/unlink") and len(words) == 1:
            self._unlink_chat(key)
            self._ctx.audit.record(actor=f"user:{user.id}", action="inbox.signal_unlink",
                                   detail={"by": "signal"})
            await api.reply(to, tg.UNLINKED)
            return
        if not self._within(self._items, key, tg.ITEMS_PER_HOUR):  # type: ignore[arg-type]
            await api.reply(to, tg.SLOW_DOWN)
            return
        try:
            record = await self._take(api, data, text, user)
        except Invalid as exc:
            await api.reply(to, str(exc))
            return
        if record is None:
            await api.reply(to, tg.WHAT)
            return
        self._ctx.audit.record(actor=f"user:{user.id}", action="inbox.add",
                               target=record["id"],
                               detail={"kind": record["kind"], "via": "signal",
                                       "link": bool(record.get("link"))})
        from homeframe.inbox.service import reader_for, service_of

        service_of(self._ctx).added(record)
        reading = settings_of(self._ctx).get().auto_read and reader_for(self._ctx) is not None
        await api.reply(to, tg.ADDED_READING if reading else tg.ADDED)

    async def _link_key(self, api: SignalApi, key: str, to: str, said: str) -> None:
        if not self._within(self._tries, key, tg.TRIES_PER_HOUR):  # type: ignore[arg-type]
            await api.reply(to, tg.TOO_MANY_TRIES)
            return
        user_id = self._take_code(tg._clean_code(said))  # noqa: SLF001
        user = self._ctx.users.get(user_id) if user_id else None
        if user is None:
            log.info("inbox_signal_code_refused")
            await api.reply(to, WRONG_CODE)
            return
        chats = {k: v for k, v in self._chats().items() if v.get("user") != user.id}
        chats[key] = {"user": user.id, "at": time.time()}
        self._put("links", {"chats": chats})
        self._tries.pop(key, None)  # type: ignore[call-overload]
        self._ctx.audit.record(actor=f"user:{user.id}", action="inbox.signal_link",
                               detail={"by": "signal"})
        log.info("inbox_signal_linked", user=user.id)
        await api.reply(to, tg.LINKED.format(name=user.name or user.id))

    async def _take(self, api: SignalApi, data: dict[str, Any], text: str,  # type: ignore[override]
                    user: Any) -> dict[str, Any] | None:
        store = inbox_of(self._ctx)
        who = {"by": f"user:{user.id}", "by_name": user.name or user.id, "via": "signal"}
        attachments = [a for a in data.get("attachments") or [] if isinstance(a, dict)]
        if attachments:
            first = attachments[0]  # one item per message, like Telegram
            if str(first.get("contentType") or "") not in tg._PHOTO_TYPES:  # noqa: SLF001
                raise Invalid("Only a photo or a PDF can go to the household inbox.")
            try:
                got = await api.download(str(first.get("id") or ""),
                                         int(first.get("size") or 0))
            except SignalError:
                raise Invalid("Signal didn't hand over that file. Try sending it again."
                              ) from None
            name = str(first.get("filename") or "")
            return await asyncio.to_thread(store.add, got, name=name, note=text, **who)
        if not text:
            return None
        from homeframe.inbox import links

        found = await links.photo_in(self._ctx, text)
        if found is not None:
            url, photo = found
            return store.add_link(url, photo.content_type, name="", note="", **who)
        return store.add_text(text, name="", note="", **who)


def status_words(exc: SignalError) -> str:
    said = str(exc).casefold()
    if "not registered" in said or "does not exist" in said:
        return ("That number isn't registered in signal-cli-rest-api. Register or link it "
                "there first.")
    if exc.code == 0:
        return ("Homeframe can't reach signal-cli-rest-api at that address. It tries again "
                "by itself.")
    return "signal-cli-rest-api said no. Homeframe tries again by itself."


async def check(ctx: Any) -> str:
    """For the settings' Test button: is it there, which mode, is the number registered."""
    signal = settings_of(ctx).get().signal
    if not (signal.url and signal.number):
        raise Invalid("Fill in the address and the number, and save, first.")
    api = SignalApi(signal.url, signal.number, getattr(ctx, "signal_transport", None))
    try:
        mode = await api.mode()
        accounts = await api.accounts()
    except SignalError as exc:
        raise Invalid(status_words(exc)) from None
    finally:
        await api.close()
    if signal.number not in accounts:
        raise Invalid(status_words(SignalError("not registered")))
    return f"Connected to signal-cli-rest-api ({mode} mode). {signal.number} is registered there."


def bot_of(ctx: Any) -> SignalBot:
    held = getattr(ctx, "_inbox_signal", None)
    if held is None:
        held = SignalBot(ctx)
        ctx._inbox_signal = held  # noqa: SLF001
    return held
