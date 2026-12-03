"""The "Add a wall screen" guide's own endpoints: find the Pi, sign in once.

The rest of the guide is the provisioning API it always was (api/provision.py:
probe, install, progress). These two are the steps a person used to do in a
terminal before any of that could start:

  - `POST /api/provision/find` — is a Pi called `kitchen-screen` on the
    network yet, and is it taking SSH? Polled while somebody waits for a
    fresh card to boot, so it is cheap, read-only and never an error: "not
    yet" is an answer.
  - `POST /api/provision/sign-in` — the password (or a pasted key) is used
    once, to leave this server's own key on the Pi; every later step signs in
    with that key. The credential is not stored, logged or echoed, here or in
    an error (provision/signin.py).

`GET /api/provision/found` lists the screens, TVs and displays on the
network — those announcing themselves (provision/scan.py) and those answering
a knock on a screen's ports, across networks announcements do not reach
(provision/sweep.py) — each with the guide that sets it up and whether this
server already has it (provision/found.py). Kept for a minute; `?fresh=1`
("Scan again") looks now, a few times a minute at most. A device the admin
hid (`POST /found/hide`, storage/found_hidden.py) comes back under `hidden`
rather than in the list — unless it has since become one of this server's
screens, which is always shown as such. `POST /found/unhide` puts it back.

`GET /api/provision/server-key` shows the public half, for the manual path in
docs/PI-SETUP.md: somebody who would rather paste it into authorized_keys
themselves can, and the guide then signs in with it the same way.
"""

from __future__ import annotations

from anyio import to_thread
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from homeframe.api.provision import _STATUS, _pins
from homeframe.api.provision_requests import FindRequest, SignInRequest, pasted_key
from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.provision.find import find_host
from homeframe.provision.found import FoundOnNetwork, TooSoon, note
from homeframe.provision.probe import ProbeError
from homeframe.provision.scan import mark_known
from homeframe.provision.serverkey import public_line, server_key
from homeframe.provision.signin import sign_in
from homeframe.provision.sweep import extra_networks
from homeframe.storage.found_hidden import MAX_HIDDEN

log = get_logger(__name__)

router = APIRouter(prefix="/api/provision", tags=["provision"])


@router.post("/find")
async def find(
    body: FindRequest,
    _ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """Where a Pi is, by name or address, and whether it answers SSH."""
    return (await find_host(body.host)).to_public()


def found_on_network(request: Request) -> FoundOnNetwork:
    """This app's one finder: its cache and its one-look-at-a-time lock."""
    finder = getattr(request.app.state, "found_on_network", None)
    if finder is None:
        finder = request.app.state.found_on_network = FoundOnNetwork()
    return finder


@router.get("/found")
async def found(
    request: Request,
    fresh: bool = False,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """What is on the network now, and which of it is already ours."""
    known = known_addresses(ctx)
    extra = extra_networks(ctx.settings.scan_cidrs)
    finder = found_on_network(request)
    try:
        result = await to_thread.run_sync(
            lambda: finder.look(known=list(known), extra=extra, fresh=fresh)
        )
    except TooSoon as exc:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Scanned just now; try again in a minute."
        ) from exc
    devices = mark_known(result.devices, known)
    hidden_keys = ctx.found_hidden.keys()
    # Only an unmatched row hides: one that is ours already says so.
    hidden = [d for d in devices if d.known is None and d.key() in hidden_keys]
    return {
        "devices": [device.to_public() for device in devices if device not in hidden],
        "hidden": [device.to_public() for device in hidden],
        "network_mode": result.network_mode,
        "subnets": result.subnets,
        "note": note(result),
    }


class HiddenKey(BaseModel):
    #: `Device.key()`: "cast:<id>", "mac:<mac>" or "<kind>@<address>".
    key: str = Field(min_length=3, max_length=160, pattern=r"^[A-Za-z0-9:@._-]+$")


@router.post("/found/hide")
def hide_found(
    body: HiddenKey,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """Stop offering a device that will never be a screen."""
    keys = ctx.found_hidden.keys()
    if body.key not in keys and len(keys) >= MAX_HIDDEN:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"{MAX_HIDDEN} devices are hidden already; unhide one first."
        )
    return {"hidden": sorted(ctx.found_hidden.hide(body.key))}


@router.post("/found/unhide")
def unhide_found(
    body: HiddenKey,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    return {"hidden": sorted(ctx.found_hidden.unhide(body.key))}


def known_addresses(ctx: AppContext) -> dict[str, dict[str, str]]:
    """Every address a screen or TV of this server was last seen at."""
    known: dict[str, dict[str, str]] = {}
    for panel in ctx.panels.list():
        for where in (panel.fully_host, panel.adb_address):
            if where:
                host = where.rsplit(":", 1)[0] if where.count(":") == 1 else where
                known[host] = {"type": "screen", "id": panel.id, "name": panel.name}
    try:
        from homeframe.tv import store as tv_db

        for row in tv_db.q("select id, name, last_ip from tvs where last_ip != ''"):
            known[row["last_ip"]] = {"type": "tv", "id": row["id"], "name": row["name"]}
    except Exception as exc:  # noqa: BLE001 - no TV store is no TVs
        log.debug("known_tvs_unavailable", error=str(exc))
    return known


@router.get("/server-key")
def get_server_key(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """The public half of this server's key: safe to show, it is meant to be copied."""
    return {"public_key": public_line(ctx.secrets)}


@router.post("/sign-in")
async def post_sign_in(
    body: SignInRequest,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """Sign in once with what Imager set, and leave this server's key behind."""
    if not body.password and not body.private_key:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Give the password (or paste a key) to sign in with.",
        )
    client_key = pasted_key(body.private_key) if body.private_key else None
    try:
        done = await sign_in(
            body.host,
            body.user,
            public_line=public_line(ctx.secrets),
            server_key=server_key(ctx.secrets),
            password=body.password or None,
            client_key=client_key,
            port=body.port,
            pins=_pins(ctx),
        )
    except ProbeError as exc:
        # Never the credential, not even in an error: an error is what gets
        # pasted into a chat window when somebody asks for help.
        log.warning("sign_in_failed", host=body.host, code=exc.code)
        raise HTTPException(
            _STATUS.get(exc.code, status.HTTP_502_BAD_GATEWAY),
            {"error": str(exc), "code": exc.code},
        ) from exc
    ctx.audit.record(
        actor=admin.id, action="provision.sign_in", target=body.host, request=request
    )
    return done.to_public()
