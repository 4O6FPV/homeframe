"""The basic view's Home Screen link (#148, docs/BASIC-FACE.md).

An old iPad's Home Screen icon opens the address the page had when the icon
was made, in a browser of its own: the cookies Safari holds (the pairing's)
are not there, and iOS has been known to empty a Home Screen page's own
storage. So the basic view's address carries a pass of its own, and the icon
keeps working whatever became of the cookies.

The pass is not the screen's key. It is the screen's id and a fingerprint of
its key's hash, signed with a key of the server's (itsdangerous, its own
entry in the secret store). It opens the basic view's four routes
(api/basic.py) and nothing else: not the boards' socket, not the agent's
routes. It stops working when the screen gets a new key (paired again,
replaced) or is deleted, and it has no date: a wall iPad is restarted months
apart.
"""

from __future__ import annotations

import hashlib
import secrets
from typing import TYPE_CHECKING

from itsdangerous import BadSignature, URLSafeSerializer

from homeframe.models.panel import Panel

if TYPE_CHECKING:  # pragma: no cover
    from homeframe.core.context import AppContext

SIGNING_KEY = "basic.home_link_key"  # noqa: S105 - the entry's name, not a credential
_SALT = "homeframe.basic.home.v1"
#: The address's query name, and the cookie the page's own requests carry.
QUERY = "home"
COOKIE = "hadash_basic_home"
MAX_LENGTH = 400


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
    """This screen's pass, or None for a screen with no key."""
    mark = _fingerprint(panel)
    if mark is None:
        return None
    return _serializer(ctx).dumps([panel.id, mark])


def panel_for(ctx: AppContext, presented: str | None) -> Panel | None:
    """The screen a pass opens, or None: unsigned, for a screen that is gone,
    or made before the screen's key changed."""
    if not presented or len(presented) > MAX_LENGTH:
        return None
    try:
        data = _serializer(ctx).loads(presented)
    except BadSignature:
        return None
    if not (isinstance(data, list) and len(data) == 2 and all(isinstance(v, str) for v in data)):
        return None
    panel = ctx.panels.get(data[0])
    if panel is None:
        return None
    mark = _fingerprint(panel)
    if mark is None or not secrets.compare_digest(mark, data[1]):
        return None
    return panel
