"""A message to a person, at once, on their Homeframe app for iPhone or iPad
(docs/IPAD-APP.md, "Notifications"; docs/MESSAGES.md).

The app checks for messages on its own (panels/personal.py `inbox`), but iOS
lets a closed app ask only now and then. This is the instant path, through
Apple Push Notification service (APNs), and it is **off unless the server is
given an APNs key**: `HOMEFRAME_APNS_KEY_FILE` (the `.p8` from the Apple
Developer account the app was signed with), `HOMEFRAME_APNS_KEY_ID`,
`HOMEFRAME_APNS_TEAM_ID`, and `HOMEFRAME_APNS_TOPIC` when the app's bundle id
is not `app.homeframe.ios`. Without them nothing here runs and the app's own
check is the only way, exactly as before.

It sits beside push.py (the Home Assistant app, ntfy) and works the same way:
an observer of the message tick. A message routed to a person's phones
(route.py, a `phone` delivery) goes to each of those that is a Homeframe app
which gave the server an APNs device token (`POST /api/agent/personal/push`),
once: what was sent is kept, so a restart never notifies twice, and the app's
own check leaves out what its phone was already sent (`sent_to`). Seen
anywhere, a background push takes the notification off the phone.

The message's words are in the notification, as in push.py: the phone is
theirs. They pass through Apple's servers on the way.

Not proven against Apple's servers: there is no APNs key to try it with yet.
Apple takes HTTP/2 only, which needs the `h2` package beside httpx
(`pip install 'httpx[http2]'`); it is not in the image yet.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from homeframe.core.logging import get_logger
from homeframe.messages.push import TAG_PREFIX, title_of

if TYPE_CHECKING:
    from homeframe.messages import route as router
    from homeframe.messages.model import Message

log = get_logger(__name__)

COLLECTION = "apns"
SCHEMA_VERSION = 1
DEVICES_ID = "devices"
SENT_ID = "sent"
DEFAULT_TOPIC = "app.homeframe.ios"
HOSTS = {
    "production": "https://api.push.apple.com",
    "development": "https://api.sandbox.push.apple.com",
}
TIMEOUT = 10.0
#: Apple refuses a provider token older than an hour, and one renewed more
#: often than every 20 minutes.
TOKEN_SECONDS = 45 * 60
#: The app's names for a message's notification (ios-app Personal/Notifier.swift).
CATEGORY = "HOMEFRAME_MESSAGE"
THREAD = "homeframe-messages"
MESSAGE_KEY = "homeframe_message"
SEEN_KEY = "homeframe_seen"
#: Apple's reasons that mean the token is no good any more.
GONE = frozenset({"BadDeviceToken", "Unregistered", "DeviceTokenNotForTopic"})

# (url, json body, headers) -> (HTTP status, Apple's reason or ""); tests swap in a fake APNs.
ApnsPost = Callable[[str, dict[str, Any], dict[str, str]], Awaitable[tuple[int, str]]]


@dataclass(frozen=True)
class ApnsConfig:
    key_file: Path
    key_id: str
    team_id: str
    topic: str = DEFAULT_TOPIC


def config_of(ctx: Any) -> ApnsConfig | None:
    """The server's APNs key, or None: not set up, so nothing is sent."""
    settings = getattr(ctx, "settings", None)
    key_file = getattr(settings, "apns_key_file", None)
    key_id = str(getattr(settings, "apns_key_id", "") or "")
    team_id = str(getattr(settings, "apns_team_id", "") or "")
    if not key_file or not key_id or not team_id:
        return None
    topic = str(getattr(settings, "apns_topic", "") or DEFAULT_TOPIC)
    return ApnsConfig(Path(key_file), key_id, team_id, topic)


async def _post(url: str, body: dict[str, Any], headers: dict[str, str]) -> tuple[int, str]:
    import httpx

    async with httpx.AsyncClient(http2=True, timeout=TIMEOUT, follow_redirects=False) as client:
        response = await client.post(url, json=body, headers=headers)
        reason = ""
        if response.status_code != 200:
            try:
                reason = str(response.json().get("reason") or "")
            except ValueError:
                reason = ""
        return response.status_code, reason


def alert_payload(message: Message) -> dict[str, Any]:
    """What the phone shows: the same title and words as push.py's."""
    aps: dict[str, Any] = {
        "alert": {"title": title_of(message), "body": message.text},
        "sound": "default",
        "category": CATEGORY,
        "thread-id": THREAD,
    }
    if message.urgent:
        aps["interruption-level"] = "time-sensitive"
    return {"aps": aps, MESSAGE_KEY: message.id}


def seen_payload(message_id: str) -> dict[str, Any]:
    """A background push: the app takes the message's notification away."""
    return {"aps": {"content-available": 1}, SEEN_KEY: message_id}


class ApnsService:
    def __init__(
        self,
        ctx: Any,
        service: Any,
        *,
        post: ApnsPost | None = None,
        clock: Callable[[], float] = time.time,
        collection: Any = None,
    ) -> None:
        self._ctx = ctx
        self._service = service
        self._post: ApnsPost = post or _post
        self._clock = clock
        self._col = collection
        self._devices: dict[str, dict[str, Any]] | None = None
        # message id -> the panels it was sent to (kept across a restart).
        self._sent: dict[str, list[str]] | None = None
        # (message id, panel id) tried in this run, sent or not: never a retry storm.
        self._tried: set[tuple[str, str]] = set()
        self._provider_token: tuple[float, str] | None = None
        self._tasks: set[asyncio.Task] = set()

    # --- configuration -------------------------------------------------------------

    @property
    def config(self) -> ApnsConfig | None:
        return config_of(self._ctx)

    @property
    def enabled(self) -> bool:
        return self.config is not None

    # --- storage -------------------------------------------------------------------

    def _collection(self) -> Any:
        if self._col is None:
            store = getattr(self._ctx, "store", None)
            if store is not None:
                self._col = store.collection(COLLECTION, current_version=SCHEMA_VERSION)
        return self._col

    def _read(self, record_id: str) -> dict[str, Any]:
        col = self._collection()
        if col is None:
            return {}
        try:
            found = col.get(record_id)
        except Exception:  # noqa: BLE001 - no record yet, or an unreadable one: start empty
            return {}
        return found if isinstance(found, dict) else {}

    def _write(self, record_id: str, value: dict[str, Any]) -> None:
        col = self._collection()
        if col is None:
            return
        try:
            col.put(record_id, value)
        except Exception as exc:  # noqa: BLE001 - kept in memory for this run
            log.error("apns_not_saved", record=record_id, error=type(exc).__name__)

    def _device_map(self) -> dict[str, dict[str, Any]]:
        if self._devices is None:
            found = self._read(DEVICES_ID).get("devices")
            self._devices = dict(found) if isinstance(found, dict) else {}
        return self._devices

    def _sent_map(self) -> dict[str, list[str]]:
        if self._sent is None:
            found = self._read(SENT_ID).get("sent")
            self._sent = (
                {str(k): [str(p) for p in v] for k, v in found.items() if isinstance(v, list)}
                if isinstance(found, dict)
                else {}
            )
        return self._sent

    # --- the app's devices -----------------------------------------------------------

    def register(self, panel_id: str, token: str, environment: str, topic: str) -> None:
        """The app on this panel gave its APNs device token (again: it does
        so at every launch, and the token can change)."""
        devices = self._device_map()
        entry = {"token": token, "environment": environment, "topic": topic or DEFAULT_TOPIC}
        before = devices.get(panel_id) or {}
        if {k: before.get(k) for k in entry} == entry:
            return
        devices[panel_id] = {**entry, "at": self._clock()}
        self._write(DEVICES_ID, {"devices": devices})
        log.info("apns_device_registered", panel=panel_id, environment=environment)

    def forget(self, panel_id: str) -> None:
        devices = self._device_map()
        if devices.pop(panel_id, None) is not None:
            self._write(DEVICES_ID, {"devices": devices})

    def device(self, panel_id: str) -> dict[str, Any] | None:
        return self._device_map().get(panel_id)

    def sent_to(self, panel_id: str, message_id: str) -> bool:
        """Whether this app's phone was sent this message already: its own
        check (panels/personal.py `inbox`) does not notify a second time."""
        return panel_id in self._sent_map().get(message_id, ())

    # --- the tick's observer -----------------------------------------------------

    def observe(self, messages: dict[str, Message], routes: dict[str, router.Route]) -> None:
        config = self.config
        if config is None:
            return
        devices = self._device_map()
        sent = self._sent_map()
        for message_id, found in routes.items():
            message = messages.get(message_id)
            if message is None or not message.live or not devices:
                continue
            for delivery in found.deliveries:
                key = (message_id, delivery.key)
                if delivery.kind != "phone" or delivery.key not in devices or key in self._tried:
                    continue
                if delivery.key in sent.get(message_id, ()):
                    continue
                self._tried.add(key)
                self._spawn(self._send(config, message, delivery.key))
        ended = [
            message_id
            for message_id in sent
            if (message := messages.get(message_id)) is None or not message.live
        ]
        for message_id in ended:
            panels = sent.pop(message_id)
            self._tried = {key for key in self._tried if key[0] != message_id}
            if messages.get(message_id) is not None:
                for panel_id in panels:
                    self._spawn(self._clear(config, message_id, panel_id))
        if ended:
            self._write(SENT_ID, {"sent": sent})

    async def settle(self) -> None:
        """Wait for every send in flight (tests)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    def _spawn(self, coro: Coroutine[Any, Any, None]) -> None:
        try:
            task = asyncio.get_running_loop().create_task(coro)
        except RuntimeError:
            coro.close()  # no loop (a synchronous caller): nothing can be sent
            return
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # --- sending -------------------------------------------------------------------

    def provider_token(self, config: ApnsConfig) -> str:
        """The signed token Apple takes in place of a certificate (ES256, the
        key's id in its header, the team as its issuer), made at most every
        45 minutes."""
        now = self._clock()
        if self._provider_token is not None and now - self._provider_token[0] < TOKEN_SECONDS:
            return self._provider_token[1]
        import jwt

        signed = jwt.encode(
            {"iss": config.team_id, "iat": int(now)},
            config.key_file.read_text(encoding="utf-8"),
            algorithm="ES256",
            headers={"kid": config.key_id},
        )
        self._provider_token = (now, signed)
        return signed

    def _headers(self, config: ApnsConfig, *, background: bool = False) -> dict[str, str]:
        return {
            "authorization": f"bearer {self.provider_token(config)}",
            "apns-topic": config.topic,
            "apns-push-type": "background" if background else "alert",
            "apns-priority": "5" if background else "10",
        }

    async def _deliver(
        self, config: ApnsConfig, panel_id: str, body: dict[str, Any], headers: dict[str, str]
    ) -> bool:
        device = self.device(panel_id)
        if device is None or device.get("topic") != config.topic:
            # Built under another bundle id than the server's key is for.
            return False
        host = HOSTS.get(str(device.get("environment")), HOSTS["production"])
        try:
            status, reason = await self._post(f"{host}/3/device/{device['token']}", body, headers)
        except Exception as exc:  # noqa: BLE001 - the app's own check is the fallback
            log.info("apns_failed", panel=panel_id, error=type(exc).__name__)
            return False
        if status == 200:
            return True
        log.info("apns_refused", panel=panel_id, status=status, reason=reason)
        if status == 410 or reason in GONE:
            self.forget(panel_id)
        return False

    async def _send(self, config: ApnsConfig, message: Message, panel_id: str) -> None:
        try:
            headers = self._headers(config)
        except Exception as exc:  # noqa: BLE001 - a key that cannot be read or is not a key
            log.error("apns_key_unusable", error=type(exc).__name__)
            return
        headers["apns-collapse-id"] = f"{TAG_PREFIX}{message.id}"
        headers["apns-expiration"] = str(int(message.expires_at))
        if not await self._deliver(config, panel_id, alert_payload(message), headers):
            return
        sent = self._sent_map()
        sent.setdefault(message.id, [])
        if panel_id not in sent[message.id]:
            sent[message.id].append(panel_id)
        self._write(SENT_ID, {"sent": sent})
        log.info("message_pushed", id=message.id, via=["apns"], panel=panel_id)

    async def _clear(self, config: ApnsConfig, message_id: str, panel_id: str) -> None:
        try:
            headers = self._headers(config, background=True)
        except Exception as exc:  # noqa: BLE001 - it stays on the phone, that is all
            log.info("apns_clear_failed", id=message_id, error=type(exc).__name__)
            return
        await self._deliver(config, panel_id, seen_payload(message_id), headers)
