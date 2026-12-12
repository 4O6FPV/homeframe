"""The basic view's Home Screen icon (#148, #271, docs/BASIC-FACE.md).

An old iPad's Home Screen icon opens the address the page had when the icon
was made, in a browser of its own: the cookies Safari holds (the pairing's)
are not there. So the icon is paired the way every other screen keeps its
pairing, with two pieces:

- the **pass**, in the basic view's address while Safari shows it (the page
  writes it there, so "Add to Home Screen" makes the icon for it). It is the
  screen's id, a fingerprint of its key's hash and a count, signed with a key
  of the server's (itsdangerous, its own entry in the secret store). It is not
  a key: it is spent the first time a browser without the screen's key opens
  it (the icon, the first time it is opened), and the count moves on, so the
  same pass from the icon's address, Safari's history or a screenshot opens
  nothing after that.
- the **icon's key**, which that first opening hands out as a cookie: 32
  random bytes, of which the screen keeps only the digest (as it keeps its own
  key's). Like the screen's key it has no date. It opens the basic view's
  routes and nothing else, and it ends when the admin forgets the icon, when
  the screen gets a new key or loses it (paired again, a new token, revoked),
  when the screen is deleted, or when another icon is made from a fresh pass:
  one icon per screen, as one key per screen.

An icon whose cookie is gone (iOS emptied it, the admin forgot the icon) is
sent to the pairing page, which pairs it again, as any screen that lost its key.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from typing import TYPE_CHECKING

from itsdangerous import BadSignature, URLSafeSerializer

from homeframe.auth.tokens import hash_token
from homeframe.core.logging import get_logger
from homeframe.models.panel import Panel, issue_token, utcnow_iso
from homeframe.storage.json_store import RecordNotFound

if TYPE_CHECKING:  # pragma: no cover
    from homeframe.core.context import AppContext

log = get_logger(__name__)

SIGNING_KEY = "basic.home_link_key"  # noqa: S105 - the entry's name, not a credential
_SALT = "homeframe.basic.home.v1"
#: The address's query name, and the cookie that carries the icon's key.
QUERY = "home"
COOKIE = "hadash_basic_home"
MAX_LENGTH = 400
#: How often the icon's "last opened" stamp is written at most.
SEEN_EVERY_S = 60.0

_seen: dict[str, float] = {}


def _serializer(ctx: AppContext) -> URLSafeSerializer:
    key = ctx.secrets.get(SIGNING_KEY)
    if key is None:
        key = secrets.token_urlsafe(48)
        ctx.secrets.set(SIGNING_KEY, key)
    return URLSafeSerializer(key, salt=_SALT)


def _fingerprint(panel: Panel) -> str | None:
    if not panel.token_hash:
        return None
    return hashlib.sha256(panel.token_hash.encode("utf-8")).hexdigest()[:24]


def make(ctx: AppContext, panel: Panel) -> str | None:
    """This screen's current pass, or None for a screen with no key."""
    mark = _fingerprint(panel)
    if mark is None:
        return None
    return _serializer(ctx).dumps([panel.id, mark, panel.home_pass_n])


def _read(ctx: AppContext, presented: str | None) -> tuple[Panel, int] | None:
    """The screen a pass names and the count it carries, while that is still the
    screen's current pass: signed, for a screen that is there, made since its
    key last changed, and not spent. A pass made before #271 carries no count:
    it counts as the first (0), so an icon made then is let in once more."""
    if not presented or len(presented) > MAX_LENGTH:
        return None
    try:
        data = _serializer(ctx).loads(presented)
    except BadSignature:
        return None
    if not isinstance(data, list) or len(data) not in (2, 3):
        return None
    if not (isinstance(data[0], str) and isinstance(data[1], str)):
        return None
    count = data[2] if len(data) == 3 else 0
    if not isinstance(count, int) or isinstance(count, bool):
        return None
    panel = ctx.panels.get(data[0])
    if panel is None:
        return None
    mark = _fingerprint(panel)
    if mark is None or not secrets.compare_digest(mark, data[1]):
        return None
    if count != panel.home_pass_n:
        return None
    return panel, count


def panel_for_pass(ctx: AppContext, presented: str | None) -> Panel | None:
    """The screen a pass would open now, without spending it."""
    found = _read(ctx, presented)
    return found[0] if found else None


def redeem(ctx: AppContext, presented: str | None) -> tuple[Panel, str] | None:
    """Spend a pass: the screen and the icon's new key, or None (not a pass, or
    spent already). Checked again under the store's lock, so of two browsers
    opening the same pass at once only one is let in."""
    found = _read(ctx, presented)
    if found is None or found[0].token_hash is None:
        return None
    panel, count = found
    issued = issue_token()
    try:
        updated = ctx.panels.issue_home_key(
            panel.id, count=count, token_hash=panel.token_hash, key_hash=issued.hash
        )
    except RecordNotFound:
        return None
    if updated is None:
        return None
    _seen[panel.id] = time.monotonic()
    log.info("home_icon_paired", panel_id=panel.id)
    return updated, issued.token


def panel_for_key(ctx: AppContext, presented: str | None) -> Panel | None:
    """The screen an icon's key belongs to, or None. Every screen with an icon
    is compared, found or not, as the screens' own keys are."""
    if not presented or len(presented) > 512:
        return None
    digest = hash_token(presented)
    matched: Panel | None = None
    for panel in ctx.panels.list():
        if panel.home_key_hash is None:
            continue
        if hmac.compare_digest(digest, panel.home_key_hash) and matched is None:
            matched = panel
    if matched is None or matched.token_hash is None:
        # A screen without a key has no icon either (revoked before #271 cleared it).
        return None
    return matched


def seen(ctx: AppContext, panel: Panel) -> None:
    """The icon asked: its "last opened" stamp, once a minute at most."""
    last = _seen.get(panel.id)
    if last is not None and time.monotonic() - last < SEEN_EVERY_S:
        return
    _seen[panel.id] = time.monotonic()
    try:
        ctx.panels.update(panel.id, {"home_last_seen": utcnow_iso()})
    except RecordNotFound:
        pass
    except Exception:  # noqa: BLE001 - a stamp is not worth a failed request
        log.exception("home_icon_seen_failed", panel_id=panel.id)


def forget(ctx: AppContext, panel_id: str) -> Panel:
    """The admin's "Forget": the icon's key stops at once, and so does any pass
    not spent yet (Safari's page shows a fresh one at its next load)."""
    updated = ctx.panels.forget_home_key(panel_id)
    _seen.pop(panel_id, None)
    log.info("home_icon_forgotten", panel_id=panel_id)
    return updated
