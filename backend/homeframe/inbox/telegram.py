"""Send to the house on Telegram: a bot the household makes itself (off by default).

The household makes a bot with Telegram's @BotFather and pastes its token under
Inbox settings (kept in the encrypted secret store, never shown again). The
server asks Telegram for the bot's messages by **long polling** (`getUpdates`),
so nothing of Homeframe is reachable from the internet and no webhook is set.

**Who may send.** Nobody, until linked. An admin (or someone's own Homeframe
app, for themselves) makes a one-time code for one person; that person sends
`/start CODE` (or opens the bot's link with the code in it) in a private chat
with the bot, and that Telegram account is theirs from then on. A code works
once, for `CODE_TTL` seconds, and is kept only as its hash. A chat that guesses
wrong `TRIES_PER_HOUR` times is not listened to for the rest of the hour.
Groups and channels are ignored. `/stop` unlinks; an admin can unlink anyone.

**What lands.** From a linked person, as them (`by` = their account, `via`
telegram), each as a waiting item with the same approval rules as a share from
their phone (inbox/decide.py): a photo, a photo or PDF sent as a file, a
message's words, and a message that is only a link to a photo, kept as the
link (inbox/links.py). The bot replies to confirm, or says why not. At most
`ITEMS_PER_HOUR` items per person per hour.

Nothing else is sent to Telegram: replies say "in the inbox", never what was
proposed. The token is in every request's URL, so no URL is ever logged
(core/logging.py keeps httpx's request lines out of the log).
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import secrets
import time
from collections import defaultdict, deque
from typing import Any

import httpx

from homeframe.core.errors import Invalid
from homeframe.core.logging import get_logger
from homeframe.inbox.settings import TOKEN_PATTERN, settings_of
from homeframe.panels.inbox import MAX_BYTES, inbox_of
from homeframe.storage.json_store import RecordNotFound

log = get_logger(__name__)

API = "https://api.telegram.org"
COLLECTION = "inbox_telegram"
CODE_TTL = 15 * 60
CODE_LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 8
CODES_MAX = 50
TRIES_PER_HOUR = 5
ITEMS_PER_HOUR = 30
#: Telegram holds a getUpdates request open this long when nothing comes.
POLL_SECONDS = 25
#: What a bot may download through the Bot API.
DOWNLOAD_MAX = min(MAX_BYTES, 20 * 1024 * 1024)
_FILE_PATH = re.compile(r"^[A-Za-z0-9_./-]{1,256}$")
_PHOTO_TYPES = ("image/jpeg", "image/png", "image/webp", "image/gif", "image/heic",
                "image/heif", "image/avif", "application/pdf")

WELCOME = ("This is a household's own Homeframe bot. To send things to it, ask for a "
           "link code in Homeframe, then send /start and the code here.")
LINKED = ("Linked as {name}. Photos, PDFs, links and messages you send here go to the "
          "household inbox. Send /stop to unlink.")
WRONG_CODE = "That code didn't work. Codes work once, for 15 minutes. Ask for a new one."
TOO_MANY_TRIES = "Too many tries. Wait an hour, then ask for a new code."
UNLINKED = "Unlinked. This chat no longer sends to the household inbox."
ADDED = "Got it. It's in the household inbox."
ADDED_READING = ("Got it. It's in the household inbox and being read. Nothing is added "
                 "until someone approves it.")
SLOW_DOWN = "That's a lot at once. Try again in a while."
WHAT = "Send a photo, a PDF, a link or a message."


class TelegramError(Exception):
    """Telegram said no, or did not answer. `code` is its error code (0: none)."""

    def __init__(self, message: str, code: int = 0) -> None:
        super().__init__(message)
        self.code = code


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def _clean_code(text: str) -> str:
    return "".join(ch for ch in text.upper() if ch.isalnum())[:32]


class TelegramApi:
    """The few Bot API methods used, over one client. The token is in the URL."""

    def __init__(self, token: str, transport: httpx.AsyncBaseTransport | None = None) -> None:
        if not re.fullmatch(TOKEN_PATTERN, token):
            raise TelegramError("The bot token is not one BotFather hands out.")
        self._token = token
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(15.0, read=POLL_SECONDS + 15.0), follow_redirects=False,
            trust_env=False, transport=transport,
            headers={"User-Agent": "Homeframe household inbox"})

    async def close(self) -> None:
        await self._client.aclose()

    async def call(self, method: str, **params: Any) -> Any:
        try:
            response = await self._client.post(f"{API}/bot{self._token}/{method}", json=params)
            said = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            # Never the exception's own words: they can carry the URL, and so the token.
            raise TelegramError(f"Telegram did not answer ({type(exc).__name__}).") from None
        if not isinstance(said, dict) or not said.get("ok"):
            code = said.get("error_code", response.status_code) if isinstance(said, dict) else 0
            words = str(said.get("description") or "") if isinstance(said, dict) else ""
            raise TelegramError(words[:200] or f"Telegram answered {response.status_code}.",
                                int(code or 0))
        return said.get("result")

    async def download(self, file_id: str) -> bytes:
        found = await self.call("getFile", file_id=file_id)
        path = str((found or {}).get("file_path") or "")
        size = int((found or {}).get("file_size") or 0)
        if not _FILE_PATH.match(path) or ".." in path:
            raise TelegramError("Telegram gave a file that cannot be fetched.")
        if size > DOWNLOAD_MAX:
            raise Invalid("That file is larger than 20 MB.")
        try:
            async with self._client.stream("GET", f"{API}/file/bot{self._token}/{path}") as got:
                if got.status_code != 200:
                    raise TelegramError(f"Telegram answered {got.status_code}.")
                chunks: list[bytes] = []
                total = 0
                async for chunk in got.aiter_bytes():
                    total += len(chunk)
                    if total > DOWNLOAD_MAX:
                        raise Invalid("That file is larger than 20 MB.")
                    chunks.append(chunk)
        except httpx.HTTPError as exc:
            raise TelegramError(f"Telegram did not answer ({type(exc).__name__}).") from None
        return b"".join(chunks)

    async def reply(self, chat_id: int, text: str) -> None:
        try:
            await self.call("sendMessage", chat_id=chat_id, text=text)
        except TelegramError as exc:
            log.info("inbox_telegram_reply_failed", code=exc.code)


class TelegramBot:
    def __init__(self, ctx: Any) -> None:
        self._ctx = ctx
        self._col = ctx.store.collection(COLLECTION, revisions=False)
        self._lock = asyncio.Lock()
        self._wake = asyncio.Event()
        self._task: asyncio.Task | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._tries: dict[int, deque[float]] = defaultdict(deque)
        self._items: dict[int, deque[float]] = defaultdict(deque)
        self._told: dict[int, float] = {}

    # --- what is stored ---------------------------------------------------------

    def _get(self, key: str) -> dict[str, Any]:
        try:
            record = self._col.get(key)
        except RecordNotFound:
            return {}
        return record if isinstance(record, dict) else {}

    def _put(self, key: str, record: dict[str, Any]) -> None:
        self._col.put(key, record)

    def state(self) -> dict[str, Any]:
        return self._get("state")

    def _set_state(self, **change: Any) -> None:
        self._put("state", {**self.state(), **change})

    def _chats(self) -> dict[str, dict[str, Any]]:
        return dict(self._get("links").get("chats") or {})

    def linked(self) -> list[dict[str, Any]]:
        """Who is linked: their account and name, and since when (never a chat id)."""
        out = []
        for entry in self._chats().values():
            user = self._ctx.users.get(str(entry.get("user") or ""))
            if user is not None:
                out.append({"user": user.id, "name": user.name or user.id,
                            "at": entry.get("at")})
        return sorted(out, key=lambda e: e["name"].casefold())

    def _user_of(self, chat_id: int) -> Any:
        entry = self._chats().get(str(chat_id))
        if not entry:
            return None
        user = self._ctx.users.get(str(entry.get("user") or ""))
        if user is None:  # the account was deleted: so is the link
            self._unlink_chat(chat_id)
        return user

    def _unlink_chat(self, chat_id: int) -> None:
        chats = self._chats()
        if chats.pop(str(chat_id), None) is not None:
            self._put("links", {"chats": chats})

    def unlink(self, user_id: str) -> bool:
        chats = self._chats()
        kept = {k: v for k, v in chats.items() if v.get("user") != user_id}
        if len(kept) == len(chats):
            return False
        self._put("links", {"chats": kept})
        return True

    def make_code(self, user_id: str) -> dict[str, Any]:
        """A one-time code that links one Telegram account to `user_id`."""
        if self._ctx.users.get(user_id) is None:
            raise Invalid("Choose someone who has an account.")
        settings = settings_of(self._ctx)
        if not (settings.get().telegram.enabled and settings.telegram_token()):
            raise Invalid("Turn on Telegram and save its bot token first.")
        now = time.time()
        code = "".join(secrets.choice(CODE_LETTERS) for _ in range(CODE_LENGTH))
        codes = {h: c for h, c in (self._get("codes").get("codes") or {}).items()
                 if float(c.get("expires") or 0) > now and c.get("user") != user_id}
        codes[_hash(code)] = {"user": user_id, "expires": now + CODE_TTL}
        if len(codes) > CODES_MAX:
            codes = dict(sorted(codes.items(), key=lambda kv: kv[1]["expires"])[-CODES_MAX:])
        self._put("codes", {"codes": codes})
        bot = str(self.state().get("bot") or "")
        return {"code": code, "expires": now + CODE_TTL, "bot": bot,
                "link": f"https://t.me/{bot}?start={code}" if bot else ""}

    def _take_code(self, code: str) -> str | None:
        """The account a code links to, once; None for a wrong or old one."""
        codes = dict(self._get("codes").get("codes") or {})
        entry = codes.pop(_hash(code), None) if code else None
        if entry is None:
            return None
        self._put("codes", {"codes": codes})
        if float(entry.get("expires") or 0) <= time.time():
            return None
        return str(entry.get("user") or "") or None

    # --- the loop ---------------------------------------------------------------

    def settings_changed(self, *, token_changed: bool) -> None:
        """From the settings' route (a worker thread): look again now."""
        if token_changed:
            self._set_state(offset=0, bot="", error="")
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._wake.set)

    async def start(self) -> None:
        if self._task is None:
            self._loop = asyncio.get_running_loop()
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _sleep(self, seconds: float) -> None:
        self._wake.clear()
        try:
            await asyncio.wait_for(self._wake.wait(), seconds)
        except TimeoutError:
            pass

    def _api(self) -> TelegramApi | None:
        store = settings_of(self._ctx)
        token = store.telegram_token()
        if not (store.get().telegram.enabled and token):
            return None
        return TelegramApi(token, getattr(self._ctx, "telegram_transport", None))

    async def _run(self) -> None:
        backoff = 0.0
        while True:
            try:
                api = self._api()
            except TelegramError:
                api = None
            if api is None:
                await self._sleep(300)
                continue
            try:
                await self.poll_once(api)
                backoff = 0.0
            except asyncio.CancelledError:
                raise
            except TelegramError as exc:
                refused = exc.code in (401, 404)
                self._set_state(error=_status_words(exc))
                log.warning("inbox_telegram_failed", code=exc.code)
                backoff = 600.0 if refused else min(max(backoff * 2, 5.0), 300.0)
                await self._sleep(backoff)
            except Exception:  # noqa: BLE001 - the loop goes on
                log.exception("inbox_telegram_loop_failed")
                await self._sleep(30)
            finally:
                await api.close()

    async def poll_once(self, api: TelegramApi, *, wait: int = POLL_SECONDS) -> int:
        """Ask for new messages once and handle each; how many updates came."""
        offset = int(self.state().get("offset") or 0)
        updates = await api.call("getUpdates", offset=offset, timeout=wait,
                                 allowed_updates=["message"])
        if not self.state().get("bot"):
            me = await api.call("getMe")
            self._set_state(bot=str((me or {}).get("username") or ""))
        if self.state().get("error"):
            self._set_state(error="")
        for update in updates or []:
            if not isinstance(update, dict) or not isinstance(update.get("update_id"), int):
                continue
            # Moved past first: a message that fails is not taken again and again.
            self._set_state(offset=update["update_id"] + 1)
            try:
                async with self._lock:
                    await self.handle(api, update)
            except Exception:  # noqa: BLE001 - one bad message does not stop the rest
                log.exception("inbox_telegram_message_failed")
        return len(updates or [])

    # --- one message ------------------------------------------------------------

    def _within(self, seen: dict[int, deque[float]], chat_id: int, limit: int) -> bool:
        now = time.monotonic()
        times = seen[chat_id]
        while times and now - times[0] > 3600:
            times.popleft()
        if len(times) >= limit:
            return False
        times.append(now)
        return True

    async def handle(self, api: TelegramApi, update: dict[str, Any]) -> None:
        message = update.get("message")
        if not isinstance(message, dict):
            return
        chat = message.get("chat") or {}
        sender = message.get("from") or {}
        chat_id = chat.get("id")
        # A private chat only: a group's or a channel's messages are not anyone's.
        if (chat.get("type") != "private" or not isinstance(chat_id, int)
                or sender.get("id") != chat_id or sender.get("is_bot")):
            return
        text = str(message.get("text") or "").strip()
        command, _, rest = text.partition(" ")
        command = command.split("@", 1)[0].lower() if command.startswith("/") else ""
        user = self._user_of(chat_id)

        if command in ("/start", "/link") and rest.strip():
            await self._link(api, chat_id, rest)
            return
        if user is None:
            # A stranger: told once an hour what this is, and nothing goes in.
            if time.monotonic() - self._told.get(chat_id, -7200.0) > 3600:
                self._told[chat_id] = time.monotonic()
                await api.reply(chat_id, WELCOME)
            return
        if command in ("/stop", "/unlink"):
            self._unlink_chat(chat_id)
            self._ctx.audit.record(actor=f"user:{user.id}", action="inbox.telegram_unlink",
                                   detail={"by": "telegram"})
            await api.reply(chat_id, UNLINKED)
            return
        if command:
            await api.reply(chat_id, WHAT)
            return
        if not self._within(self._items, chat_id, ITEMS_PER_HOUR):
            await api.reply(chat_id, SLOW_DOWN)
            return
        try:
            record = await self._take(api, message, text, user)
        except Invalid as exc:
            await api.reply(chat_id, str(exc))
            return
        if record is None:
            await api.reply(chat_id, WHAT)
            return
        self._ctx.audit.record(actor=f"user:{user.id}", action="inbox.add",
                               target=record["id"],
                               detail={"kind": record["kind"], "via": "telegram",
                                       "link": bool(record.get("link"))})
        from homeframe.inbox.service import reader_for, service_of

        service_of(self._ctx).added(record)
        reading = settings_of(self._ctx).get().auto_read and reader_for(self._ctx) is not None
        await api.reply(chat_id, ADDED_READING if reading else ADDED)

    async def _link(self, api: TelegramApi, chat_id: int, said: str) -> None:
        if not self._within(self._tries, chat_id, TRIES_PER_HOUR):
            await api.reply(chat_id, TOO_MANY_TRIES)
            return
        user_id = self._take_code(_clean_code(said))
        user = self._ctx.users.get(user_id) if user_id else None
        if user is None:
            log.info("inbox_telegram_code_refused")
            await api.reply(chat_id, WRONG_CODE)
            return
        chats = {k: v for k, v in self._chats().items() if v.get("user") != user.id}
        chats[str(chat_id)] = {"user": user.id, "at": time.time()}
        self._put("links", {"chats": chats})
        self._tries.pop(chat_id, None)
        self._ctx.audit.record(actor=f"user:{user.id}", action="inbox.telegram_link",
                               detail={"by": "telegram"})
        log.info("inbox_telegram_linked", user=user.id)
        await api.reply(chat_id, LINKED.format(name=user.name or user.id))

    async def _take(self, api: TelegramApi, message: dict[str, Any], text: str,
                    user: Any) -> dict[str, Any] | None:
        store = inbox_of(self._ctx)
        who = {"by": f"user:{user.id}", "by_name": user.name or user.id, "via": "telegram"}
        caption = str(message.get("caption") or "").strip()
        photos = [p for p in message.get("photo") or [] if isinstance(p, dict)]
        document = message.get("document") if isinstance(message.get("document"), dict) else None
        file_id, name = "", ""
        if photos:
            fitting = [p for p in photos if int(p.get("file_size") or 0) <= DOWNLOAD_MAX]
            if not fitting:
                raise Invalid("That photo is larger than 20 MB.")
            file_id = str(max(fitting, key=lambda p: int(p.get("width") or 0)).get("file_id"))
        elif document is not None:
            if str(document.get("mime_type") or "") not in _PHOTO_TYPES:
                raise Invalid("Only a photo or a PDF can go to the household inbox.")
            if int(document.get("file_size") or 0) > DOWNLOAD_MAX:
                raise Invalid("That file is larger than 20 MB.")
            file_id, name = str(document.get("file_id") or ""), str(document.get("file_name")
                                                                    or "")
        if file_id:
            try:
                data = await api.download(file_id)
            except TelegramError:
                raise Invalid("Telegram didn't hand over that file. Try sending it again."
                              ) from None
            return await asyncio.to_thread(store.add, data, name=name, note=caption, **who)
        if not text:
            return None
        from homeframe.inbox import links

        found = await links.photo_in(self._ctx, text)
        if found is not None:
            url, photo = found
            return store.add_link(url, photo.content_type, name="", note="", **who)
        return store.add_text(text, name="", note="", **who)


def _status_words(exc: TelegramError) -> str:
    if exc.code == 401 or exc.code == 404:
        return "Telegram refused the bot token. Paste it again from BotFather."
    if exc.code == 409:
        return ("Another program reads this bot's messages (a webhook or a second "
                "server). Give Homeframe a bot of its own.")
    return "Telegram did not answer. Homeframe tries again by itself."


async def check(ctx: Any) -> str:
    """Ask Telegram who the bot is, for the settings' Test button."""
    token = settings_of(ctx).telegram_token()
    if not token:
        raise Invalid("Paste the bot token from BotFather, and save, first.")
    try:
        api = TelegramApi(token, getattr(ctx, "telegram_transport", None))
    except TelegramError as exc:
        raise Invalid(str(exc)) from None
    try:
        me = await api.call("getMe")
    except TelegramError as exc:
        raise Invalid(_status_words(exc)) from None
    finally:
        await api.close()
    name = str((me or {}).get("username") or "")
    bot_of(ctx)._set_state(bot=name)  # noqa: SLF001
    return f"Connected to @{name}." if name else "Connected."


def bot_of(ctx: Any) -> TelegramBot:
    held = getattr(ctx, "_inbox_telegram", None)
    if held is None:
        held = TelegramBot(ctx)
        ctx._inbox_telegram = held  # noqa: SLF001
    return held
