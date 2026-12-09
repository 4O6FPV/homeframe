"""Setting up and updating wall screens (Raspberry Pi, mini PC) from the admin (§16.3).

Served to a Pi on the house's network, with no sign-in (it has nothing yet):

  GET  /agent/install.sh         the bootstrap: fetches the bundle, checks its pinned
                                 SHA-256, runs agent/install.sh (provision/bundle.py)
  GET  /agent/bundle.tar.gz      the agent, the same bytes an update installs
  GET  /agent/bundle.tar.gz.sig  its ed25519 signature (provision/updatekey.py)
  GET  /agent/code               the page a Pi's kiosk opens to show its pairing
                                 code (the code is in the #fragment, never sent)
  GET  /agent/identity-proof     ?nonce=: the nonce and the Host it was asked on,
                                 signed with the update key, so a screen's root
                                 helper can follow this server to a new address
  GET  /agent/test/{version}/bundle.tar.gz(.sig)   a test build sent, by its
                                 version, while test builds are allowed
                                 (provision/testbuild.py)

The admin:

  GET  /api/provision/one-line   the line to paste on a Pi, the first-boot lines for
                                 a fresh card, and the hashes they pin
  GET  /api/pair/waiting         devices showing a pairing code (a Pi's code never)
  GET  /api/screen-software     every Pi: version, hardware sentence, update state,
                                 OS updates waiting; the version the server ships
  POST /api/screen-software/{id}/update   update one screen now
  POST /api/screen-software/update-all    staged: one screen first, then the rest
  PUT  /api/screen-software/os  {enabled, at}: OS updates on a schedule
  PUT  /api/screen-software/relay  {enabled}: adopted screens announce this server
                                 on their own networks (on by default)
  PUT  /api/screen-software/test-builds   {enabled}: allow test builds for an hour
  POST /api/screen-software/{id}/test-build   send one screen a test build
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, PlainTextResponse, Response
from pydantic import BaseModel

from homeframe.auth.deps import _client_ip, get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.safepath import PathEscape, inside
from homeframe.core.screen_url import screen_base
from homeframe.provision.bundle import bootstrap, bundle, one_line
from homeframe.provision.testbuild import TEST_VERSION, TestBuildError, read_stamp, stamp
from homeframe.provision.updatekey import public_pem, sign
from homeframe.provision.updates import (
    REINSTALL,
    Hardware,
    OsPolicy,
    RelayPolicy,
    software_of,
    support,
)
from homeframe.rules.presence import classify_network

router = APIRouter(tags=["screens"])

_NO_STORE = {"Cache-Control": "no-store"}


def _house_only(request: Request, ctx: AppContext) -> None:
    """The house's trusted networks when set; otherwise, private addresses only."""
    ip = _client_ip(request)
    side = classify_network(ip, ctx.settings.trusted_local_networks)
    if side == "remote" or (side is None and _public(ip)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Set a screen up from the home network.")


def _public(ip: str | None) -> bool:
    try:
        address = ipaddress.ip_address(ip or "")
    except ValueError:
        return False  # not an address at all (a test client): nothing to say
    return address.is_global


def _base(request: Request) -> str:
    return screen_base(request, request.app.state.ctx).rstrip("/")


@router.get("/agent/install.sh", include_in_schema=False)
def install_script(request: Request, ctx: AppContext = Depends(get_context)) -> Response:
    _house_only(request, ctx)
    return PlainTextResponse(
        bootstrap(_base(request), ctx.secrets), media_type="text/x-shellscript", headers=_NO_STORE
    )


@router.get("/agent/bundle.tar.gz", include_in_schema=False)
def agent_bundle(request: Request, ctx: AppContext = Depends(get_context)) -> Response:
    _house_only(request, ctx)
    found = bundle(ctx.secrets)
    return Response(
        found.data,
        media_type="application/gzip",
        headers={**_NO_STORE, "X-Content-SHA256": found.sha256},
    )


@router.get("/agent/bundle.tar.gz.sig", include_in_schema=False)
def agent_bundle_signature(request: Request, ctx: AppContext = Depends(get_context)) -> Response:
    _house_only(request, ctx)
    return Response(
        bundle(ctx.secrets).signature, media_type="application/octet-stream", headers=_NO_STORE
    )


#: What a screen's root helper asks to have signed: `os.urandom(16).hex()`.
_NONCE = re.compile(r"^[0-9a-f]{32}$")
#: What it signs: never a tarball (gzip's magic), so a proof is never a
#: bundle's signature. In step with agent/systemd/hadash-helper `prove`.
IDENTITY = b"homeframe-identity-v1\0"


def identity_message(nonce: str, host: str) -> bytes:
    return IDENTITY + nonce.encode() + b"\0" + host.encode()


@router.get("/agent/identity-proof", include_in_schema=False)
def identity_proof(
    nonce: str, request: Request, ctx: AppContext = Depends(get_context)
) -> Response:
    """This server's update key signs the screen's nonce and the Host the
    request came in on. A screen pins the key, not the address: when the
    address it knew stops answering for the key, it follows the server to
    one that does (hadash-helper `reach`). A rogue can answer mDNS but cannot
    sign; a relay gets a signature over the address it was asked on only by
    saying so, and is then a proxy for downloads that are signed anyway."""
    _house_only(request, ctx)
    if not _NONCE.fullmatch(nonce):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "nonce must be 32 lowercase hex characters"
        )
    host = request.headers.get("host", "")
    if len(host) > 255:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Host is too long")
    signature = sign(ctx.secrets, identity_message(nonce, host))
    return Response(
        json.dumps({"signature": signature.hex()}), media_type="application/json", headers=_NO_STORE
    )


# --- test builds -------------------------------------------------------------------
#
# `tools/agent-test-build.py` stages a build in <data>/agent-test/ (bundle.tar.gz,
# and with --tampered a signature that does not match it); with nothing staged,
# a test build is this server's own agent, stamped. Each build sent is kept in
# <data>/agent-test-sent/<version>/ (written whole, then renamed into place) and
# served at /agent/test/<version>/ while test builds are allowed: a screen
# fetches the build it was asked for, whatever was sent to another one since.

_MAX_BUNDLE = 64 * 1024 * 1024


def _staged(ctx: AppContext) -> Path:
    return Path(ctx.settings.data_dir) / "agent-test"


def _sent(ctx: AppContext) -> Path:
    return Path(ctx.settings.data_dir) / "agent-test-sent"


def _write_atomic(path: Path, data: bytes) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _verifies(ctx: AppContext, data: bytes, signature: bytes) -> bool:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.serialization import load_pem_public_key

    try:
        load_pem_public_key(public_pem(ctx.secrets)).verify(signature, data)  # type: ignore[call-arg, union-attr]
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False


def _prepare_test_build(ctx: AppContext) -> dict[str, Any]:
    """The build to send now, written where /agent/test/ serves it."""
    now = int(time.time())
    staged = _staged(ctx) / "bundle.tar.gz"
    if staged.is_file():
        if staged.stat().st_size > _MAX_BUNDLE:
            raise HTTPException(status.HTTP_409_CONFLICT, "The staged test build is too big.")
        data = staged.read_bytes()
        try:
            version, info = read_stamp(data)
        except TestBuildError as exc:
            raise HTTPException(
                status.HTTP_409_CONFLICT, f"The staged test build cannot be sent: {exc}."
            ) from exc
        if info["expires"] <= now:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "The staged test build has expired. Make a new one, or remove it to send "
                "this server's own screen software.",
            )
        own = staged.with_name("bundle.tar.gz.sig")
        signature = own.read_bytes()[:64] if own.is_file() else sign(ctx.secrets, data)
        kind = str(info.get("kind") or "normal")
        if own.is_file() and not _verifies(ctx, data, signature):
            kind = "tampered"
    else:
        try:
            data, version = stamp(bundle(ctx.secrets).data, built=now)
        except TestBuildError as exc:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
        signature, kind = sign(ctx.secrets, data), "normal"
    _keep_sent(ctx, version, data, signature, kind)
    return {"version": version, "kind": kind}


def _keep_sent(ctx: AppContext, version: str, data: bytes, signature: bytes, kind: str) -> None:
    import shutil
    import tempfile

    sent = _sent(ctx)
    sent.mkdir(parents=True, exist_ok=True)
    # Builds past their stamp's expiry go: a screen would refuse them anyway.
    now = int(time.time())
    for old in sent.iterdir():
        try:
            expires = json.loads((old / "meta.json").read_text())["expires"]
        except (OSError, ValueError, KeyError, TypeError):
            expires = 0
        if old.name != version and expires < now:
            shutil.rmtree(old, ignore_errors=True)
    expires = read_stamp(data)[1]["expires"]  # checked before: a stamped build
    tmp = Path(tempfile.mkdtemp(prefix=".sending-", dir=sent))
    (tmp / "bundle.tar.gz").write_bytes(data)
    (tmp / "bundle.tar.gz.sig").write_bytes(signature)
    (tmp / "meta.json").write_text(
        json.dumps({"version": version, "kind": kind, "expires": expires})
    )
    target = Path(inside(sent, version))  # a stamped version: checked, never a path
    if target.exists():
        shutil.rmtree(target, ignore_errors=True)
    os.replace(tmp, target)


def _serve_test(ctx: AppContext, version: str, name: str, media_type: str) -> Response:
    if software_of(ctx).test_builds_until() is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Test builds are off.")
    try:
        if not TEST_VERSION.fullmatch(version):
            raise PathEscape(version)
        path = Path(inside(_sent(ctx), version, name))
    except PathEscape:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such test build.") from None
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No test build has been sent.")
    return Response(path.read_bytes(), media_type=media_type, headers=_NO_STORE)


@router.get("/agent/test/{version}/bundle.tar.gz", include_in_schema=False)
def test_bundle(version: str, request: Request, ctx: AppContext = Depends(get_context)) -> Response:
    _house_only(request, ctx)
    return _serve_test(ctx, version, "bundle.tar.gz", "application/gzip")


@router.get("/agent/test/{version}/bundle.tar.gz.sig", include_in_schema=False)
def test_bundle_signature(
    version: str, request: Request, ctx: AppContext = Depends(get_context)
) -> Response:
    _house_only(request, ctx)
    return _serve_test(ctx, version, "bundle.tar.gz.sig", "application/octet-stream")


#: Drawn by the page from its own address's #fragment, as text: the server never
#: sees the code in a request, and nothing in the fragment can become markup.
_CODE_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Set up this screen</title>
<style>html,body{margin:0;height:100%;background:#14110f;color:#f4efe8;
font-family:system-ui,sans-serif;display:grid;place-items:center;text-align:center}
h1{font-weight:500;font-size:4vh;margin:0 0 3vh}
#code{font-size:16vh;letter-spacing:.08em;margin:0;font-variant-numeric:tabular-nums}
p.how{font-size:2.6vh;opacity:.75;max-width:60ch;margin:4vh auto 0;line-height:1.5}</style>
</head><body><main><h1>Set up this screen</h1><p id="code"></p>
<p class="how">In Homeframe, open Screens, then Add a screen. This screen is under
Waiting to be set up. Choose Adopt and type the code shown here.</p></main>
<script>
function draw(){document.getElementById("code").textContent=
decodeURIComponent(location.hash.slice(1)).replace(/[^A-Za-z0-9-]/g,"").slice(0,16);}
addEventListener("hashchange",draw);draw();
</script></body></html>"""


@router.get("/agent/code", include_in_schema=False)
def code_page() -> HTMLResponse:
    return HTMLResponse(
        _CODE_PAGE,
        headers={
            **_NO_STORE,
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
            "script-src 'unsafe-inline'",
        },
    )


@router.get("/api/provision/one-line")
def provision_line(
    request: Request, ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, str]:
    return one_line(_base(request), ctx.secrets)


@router.get("/api/pair/waiting")
def waiting(ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)) -> dict:
    """What is showing a code right now, newest first (#108): the Homeframe
    app, the TV app and browsers with their code, for "Found on your network";
    Pis without it, for "Waiting to be set up": a Pi's code has to be read off
    its screen, so nobody can claim a neighbor's Pi."""
    return {"waiting": ctx.pairing.waiting()}


def _pis(ctx: AppContext) -> list[Any]:
    known = software_of(ctx).all()
    return [p for p in ctx.panels.list() if p.id in known]


def _row(ctx: AppContext, panel: Any, record: dict[str, Any], shipped: str | None) -> dict:
    hardware = Hardware.model_validate(record.get("hardware") or {})
    version = record.get("version")
    ota = record.get("ota") is True
    return {
        "id": panel.id,
        "name": panel.name,
        "version": version,
        "current": bool(shipped and version == shipped),
        "ota": ota,
        "state": record.get("state"),
        "channel": record.get("channel") or "stable",
        "message": record.get("message") or (None if ota else REINSTALL),
        "os_updates": record.get("os_updates"),
        "seen_at": record.get("seen_at"),
        "hardware": hardware.model_dump(),
        "support": support(hardware) if record.get("hardware") else None,
    }


@router.get("/api/screen-software")
def software(ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)) -> dict:
    from homeframe.api.agent import shipped_agent_version

    shipped = shipped_agent_version()
    book = software_of(ctx)
    book.sweep()
    records = book.all()
    until = book.test_builds_until()
    return {
        "shipped": shipped,
        "screens": [_row(ctx, p, records[p.id], shipped) for p in _pis(ctx)],
        "os": book.os_policy().model_dump(),
        # Whether adopted screens announce this server where they are.
        "relay": book.relay_policy().model_dump(),
        # While set, the Device tab offers "Send a test build" (about an hour).
        "test_builds_until": until.isoformat(timespec="seconds") if until else None,
    }


def _shipped() -> str:
    from homeframe.api.agent import shipped_agent_version

    shipped = shipped_agent_version()
    if not shipped:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "This server does not carry the screen software, so there is nothing to update to.",
        )
    return shipped


@router.post("/api/screen-software/update-all")
def update_all(
    ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin)
) -> dict:
    shipped = _shipped()
    asked = software_of(ctx).request_all([p.id for p in _pis(ctx)], shipped)
    ctx.audit.record(
        actor=admin.id, action="screens.update_all", target=shipped, detail={"screens": asked}
    )
    return {"asked": asked, "version": shipped}


@router.post("/api/screen-software/{panel_id}/update")
def update_one(
    panel_id: str, ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin)
) -> dict:
    shipped = _shipped()
    if panel_id not in {p.id for p in _pis(ctx)}:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No Raspberry Pi screen by that name.")
    book = software_of(ctx)
    if book.get(panel_id).get("ota") is not True:
        raise HTTPException(status.HTTP_409_CONFLICT, REINSTALL)
    if book.get(panel_id).get("version") == shipped:
        # Nothing to do: the Pi ignores a request for the version it runs, so
        # queueing one only left the row "Updating…" for the 15-minute timeout.
        return {"state": "current", "version": shipped}
    book.sweep()
    record = book.request(panel_id, shipped)
    ctx.audit.record(
        actor=admin.id, action="screens.update", target=panel_id, detail={"to": shipped}
    )
    return {"state": record.get("state"), "version": shipped}


@router.put("/api/screen-software/os")
def set_os(
    body: OsPolicy, ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin)
) -> dict:
    saved = software_of(ctx).set_os_policy(body)
    ctx.audit.record(actor=admin.id, action="screens.os_updates", detail=saved.model_dump())
    return saved.model_dump()


@router.put("/api/screen-software/relay")
def set_relay(
    body: RelayPolicy, ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin)
) -> dict:
    """Whether adopted screens announce this server on their own networks.
    Each screen hears it with its next report (within a minute)."""
    saved = software_of(ctx).set_relay_policy(body)
    ctx.audit.record(actor=admin.id, action="screens.relay", detail=saved.model_dump())
    return saved.model_dump()


BUSY = "This screen is updating. Wait for it to finish."


class TestBuilds(BaseModel):
    enabled: bool


@router.put("/api/screen-software/test-builds")
def set_test_builds(
    body: TestBuilds, ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin)
) -> dict:
    """Allow test builds for an hour (or stop now). Off, /agent/test/ serves
    nothing, so a screen can fetch a test build only in that hour."""
    until = software_of(ctx).set_test_builds(body.enabled)
    ctx.audit.record(
        actor=admin.id, action="screens.test_builds", detail={"enabled": body.enabled}
    )
    return {"test_builds_until": until.isoformat(timespec="seconds") if until else None}


@router.post("/api/screen-software/{panel_id}/test-build")
def send_test_build(
    panel_id: str, ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin)
) -> dict:
    book = software_of(ctx)
    if book.test_builds_until() is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Allow test builds first: Settings, System, Wall screens.",
        )
    if panel_id not in {p.id for p in _pis(ctx)}:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No Raspberry Pi screen by that name.")
    if book.get(panel_id).get("ota") is not True:
        raise HTTPException(status.HTTP_409_CONFLICT, REINSTALL)
    book.sweep()
    if book.get(panel_id).get("state") in ("updating", "queued"):
        raise HTTPException(status.HTTP_409_CONFLICT, BUSY)
    built = _prepare_test_build(ctx)
    record = book.request_if_idle(panel_id, built["version"], channel="test")
    if record is None:  # another click (or Update) got there first
        raise HTTPException(status.HTTP_409_CONFLICT, BUSY)
    ctx.audit.record(
        actor=admin.id,
        action="screens.test_build",
        target=panel_id,
        detail={"version": built["version"], "kind": built["kind"]},
    )
    return {"state": record.get("state"), **built}
