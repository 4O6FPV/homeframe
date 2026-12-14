"""A message to a person, as a notification on their phone (docs/MESSAGES.md,
"Notifications on their phone").

Homeframe's own app checks for messages on its own (panels/personal.py); this
is the instant path, through a notification service the person picked under
People → the person (models/person.py `PersonPush`), one or both of:

- **the Home Assistant app**: its `notify.mobile_app_<device>` service, over
  Home Assistant's own push (no Firebase of ours). The notification has a
  **Got it** button (Home Assistant fires `mobile_app_notification_action`,
  heard here) and taps through to Homeframe;
- **ntfy**: a topic on the house's ntfy server or ntfy.sh, with an optional
  access token kept in the secret store. Its **Got it** is an HTTP action
  straight to Homeframe.

A message goes out when route.py first sends it to their phone (a `push`
delivery), once: `Message.pushed` survives a restart. Whether it may is their
"Send to the phone" choice (`PersonPush.when`, route.py `push_allowed`):
always, only while they are away, or only an urgent one; one sent to their
phone on purpose always may. Its words are always
in it: the phone is theirs (the privacy setting is for shared screens). An
urgent one is sent at high priority. Seen anywhere, the Home Assistant
notification is taken off the phone (`clear_notification`).

Tapping it opens their Homeframe app when one is paired to them (a
`homeframe://message/<id>` link the app marks seen), else the house's public
address through a signed link that marks it seen and goes on to their board.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import secrets
from collections.abc import Awaitable, Callable, Coroutine
from typing import TYPE_CHECKING, Any

from homeframe.core.logging import get_logger
from homeframe.messages import world

if TYPE_CHECKING:
    from homeframe.messages import route as router
    from homeframe.messages.model import Message

log = get_logger(__name__)

ACTION_EVENT = "mobile_app_notification_action"
ACTION_PREFIX = "HOMEFRAME_SEEN_"
TAG_PREFIX = "homeframe-msg-"
LINK_KEY = "messages.link_key"
APP_PACKAGE = "app.homeframe.tablet"
NTFY_TOKEN_KEY = "people.{person_id}.ntfy_token"  # noqa: S105 - a key name, not a secret
NTFY_TIMEOUT = 10.0

# (url, json body, headers) -> HTTP status; tests swap in a fake ntfy.
NtfyPost = Callable[[str, dict[str, Any], dict[str, str]], Awaitable[int]]


def ntfy_token_key(person_id: str) -> str:
    return NTFY_TOKEN_KEY.format(person_id=person_id)


async def _post(url: str, body: dict[str, Any], headers: dict[str, str]) -> int:
    import httpx

    async with httpx.AsyncClient(timeout=NTFY_TIMEOUT, follow_redirects=False) as client:
        response = await client.post(url, json=body, headers=headers)
        return response.status_code


def link_key(ctx: Any) -> str:
    """The key that signs the "opened" links (made on first use)."""
    store = ctx.secrets
    key = store.get(LINK_KEY)
    if not key:
        key = secrets.token_urlsafe(32)
        store.set(LINK_KEY, key)
    return key


def sign(ctx: Any, message_id: str) -> str:
    return hmac.new(link_key(ctx).encode(), message_id.encode(), hashlib.sha256).hexdigest()[:32]


def signed(ctx: Any, message_id: str, given: str) -> bool:
    return bool(given) and hmac.compare_digest(sign(ctx, message_id), given)


def public_base(ctx: Any) -> str | None:
    """The house's public address (core/public_url.py), else None."""
    from homeframe.core.public_url import public_url

    settings = getattr(ctx, "settings", None)
    return public_url(settings) if settings is not None else None


def has_app(ctx: Any, entity_id: str) -> bool:
    """A Homeframe app is paired as theirs (#90)."""
    from homeframe.rules.presence import VIEWER_KEY_PREFIX

    keys = world.phones_of(ctx).get(entity_id, [])
    return any(not key.startswith(VIEWER_KEY_PREFIX) for key in keys)


def opened_link(ctx: Any, message_id: str) -> str | None:
    base = public_base(ctx)
    if base is None:
        return None
    return f"{base}/api/messages/{message_id}/opened?k={sign(ctx, message_id)}"


def tap_targets(ctx: Any, message: Message) -> dict[str, str | None]:
    """Where a tap goes: their app (for Home Assistant's notification as an
    Android intent, for ntfy as the link), else the signed public link."""
    if has_app(ctx, message.to):
        deep = f"homeframe://message/{message.id}"
        intent = f"intent://message/{message.id}#Intent;scheme=homeframe;package={APP_PACKAGE};end"
        return {"ha": intent, "ntfy": deep, "ios": opened_link(ctx, message.id)}
    link = opened_link(ctx, message.id)
    return {"ha": link, "ntfy": link, "ios": link}


def title_of(message: Message) -> str:
    return f"From {message.sender}" if message.sender else "A message for you"


def ha_payload(ctx: Any, message: Message) -> dict[str, Any]:
    """The `notify.mobile_app_*` call's data (Home Assistant Companion)."""
    tap = tap_targets(ctx, message)
    data: dict[str, Any] = {
        "tag": f"{TAG_PREFIX}{message.id}",
        "group": "homeframe-messages",
        "actions": [{"action": f"{ACTION_PREFIX}{message.id}", "title": "Got it"}],
    }
    if tap["ha"]:
        data["clickAction"] = tap["ha"]
    if tap["ios"]:
        data["url"] = tap["ios"]
    if message.urgent:
        data.update(
            {"priority": "high", "ttl": 0, "push": {"interruption-level": "time-sensitive"}}
        )
    return {"title": title_of(message), "message": message.text, "data": data}


def ntfy_payload(ctx: Any, message: Message, topic: str) -> dict[str, Any]:
    """ntfy's JSON publish body (https://docs.ntfy.sh/publish/#publish-as-json)."""
    tap = tap_targets(ctx, message)
    body: dict[str, Any] = {
        "topic": topic,
        "title": title_of(message),
        "message": message.text,
        "priority": 5 if message.urgent else 3,
        "tags": ["speech_balloon"],
    }
    if tap["ntfy"]:
        body["click"] = tap["ntfy"]
    seen = opened_link(ctx, message.id)
    if seen:
        body["actions"] = [
            {"action": "http", "label": "Got it", "url": seen, "method": "POST", "clear": True}
        ]
    return body


class PushService:
    def __init__(self, ctx: Any, service: Any, *, post: NtfyPost | None = None) -> None:
        self._ctx = ctx
        self._service = service
        self._post: NtfyPost = post or _post
        # message id -> the services it went to (or is going to).
        self._sent: dict[str, set[str]] = {}
        self._tasks: set[asyncio.Task] = set()
        self._subscribed = False

    async def start(self) -> None:
        client = getattr(self._ctx, "ha", None)
        if client is None or self._subscribed:
            return
        try:
            await client.subscribe(self.on_action, event_type=ACTION_EVENT)
            self._subscribed = True
        except Exception as exc:  # noqa: BLE001 - notifications still go; Got it waits
            log.info("message_push_watch_failed", error=str(exc))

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

    # --- the tick's observer -----------------------------------------------------

    def observe(self, messages: dict[str, Message], routes: dict[str, router.Route]) -> None:
        for message_id, found in routes.items():
            message = messages.get(message_id)
            if message is None or not found.pushed or message_id in self._sent:
                continue
            if message.pushed:  # sent before a restart
                self._sent[message_id] = set(message.pushed)
                continue
            self._sent[message_id] = set()
            self._spawn(self._send(message))
        for message_id in list(self._sent):
            message = messages.get(message_id)
            if message is not None and message.live:
                continue
            went = self._sent.pop(message_id)
            if message is not None and "ha" in went:
                self._spawn(self._clear(message))

    # --- sending -------------------------------------------------------------------

    def _push_of(self, entity_id: str) -> tuple[Any, Any]:
        record = world.record_of(self._ctx, entity_id)
        return record, getattr(record, "push", None)

    async def _send(self, message: Message) -> None:
        record, push = self._push_of(message.to)
        if push is None:
            return
        went: list[str] = []
        if push.ha_notify and await self._send_ha(push.ha_notify, message):
            went.append("ha")
        if push.ntfy and await self._send_ntfy(record, push, message):
            went.append("ntfy")
        self._sent.setdefault(message.id, set()).update(went)
        if went:
            log.info("message_pushed", id=message.id, via=went)
            self._service.mark_pushed(message.id, went)

    async def _send_ha(self, service: str, message: Message) -> bool:
        ha = getattr(self._ctx, "ha", None)
        if ha is None or not getattr(ha, "is_connected", False):
            log.info("message_push_ha_offline", id=message.id)
            return False
        try:
            await ha.send_command(
                "call_service",
                domain="notify",
                service=service.removeprefix("notify."),
                service_data=ha_payload(self._ctx, message),
            )
        except Exception as exc:  # noqa: BLE001 - the app's own check is the fallback
            log.info("message_push_ha_failed", id=message.id, error=str(exc)[:200])
            return False
        return True

    async def _send_ntfy(self, record: Any, push: Any, message: Message) -> bool:
        headers: dict[str, str] = {}
        token = self._ctx.secrets.get(ntfy_token_key(record.id))
        if token:
            headers["Authorization"] = f"Bearer {token}"
        url = push.ntfy_url.rstrip("/")
        # What Settings -> Integrations says about ntfy (messages/delivery.py).
        health = getattr(self._ctx, "ntfy_health", None)
        try:
            body = ntfy_payload(self._ctx, message, push.ntfy_topic)
            status = await self._post(url, body, headers)
        except Exception as exc:  # noqa: BLE001 - the app's own check is the fallback
            log.info("message_push_ntfy_failed", id=message.id, error=type(exc).__name__)
            if health is not None:
                health.failed(url, error=exc, person_id=record.id)
            return False
        if status >= 300:
            log.info("message_push_ntfy_refused", id=message.id, status=status)
            if health is not None:
                health.failed(url, status=status, person_id=record.id)
            return False
        if health is not None:
            health.delivered(url, record.id)
        return True

    async def _clear(self, message: Message) -> None:
        _record, push = self._push_of(message.to)
        ha = getattr(self._ctx, "ha", None)
        connected = ha is not None and getattr(ha, "is_connected", False)
        if push is None or not push.ha_notify or not connected:
            return
        try:
            await ha.send_command(
                "call_service",
                domain="notify",
                service=push.ha_notify.removeprefix("notify."),
                service_data={
                    "message": "clear_notification",
                    "data": {"tag": f"{TAG_PREFIX}{message.id}"},
                },
            )
        except Exception as exc:  # noqa: BLE001 - it stays on the phone, that is all
            log.info("message_push_clear_failed", id=message.id, error=str(exc)[:200])

    # --- Got it from the phone ------------------------------------------------------

    def on_action(self, event: dict[str, Any]) -> None:
        action = str((event.get("data") or {}).get("action") or "")
        if not action.startswith(ACTION_PREFIX):
            return
        message_id = action.removeprefix(ACTION_PREFIX)[:32]
        self._spawn(self._acknowledge(message_id, "ha_app"))

    async def _acknowledge(self, message_id: str, via: str) -> None:
        await self._service.seen_on_phone(message_id, f"push:{via}")


def suggest_ha_notify(ctx: Any, entity_id: str) -> dict[str, Any]:
    """The Home Assistant app's notify services, and the one that is most
    likely this person's: `notify.mobile_app_<x>` for one of their
    `device_tracker.<x>` (their `person.*` lists them)."""
    services = getattr(getattr(ctx, "registry", None), "services", None)
    names = sorted(
        f"notify.{name}"
        for name in ((services or {}).get("notify") or ())
        if str(name).startswith("mobile_app_")
    )
    suggested = None
    states = getattr(ctx, "states", None)
    state = states.get(entity_id) if states is not None else None
    trackers = ((state or {}).get("attributes") or {}).get("device_trackers") or []
    for tracker in trackers if isinstance(trackers, list) else []:
        candidate = f"notify.mobile_app_{str(tracker).removeprefix('device_tracker.')}"
        if candidate in names:
            suggested = candidate
            break
    if suggested is None and len(names) == 1:
        suggested = names[0]
    return {"services": names, "suggested": suggested}
