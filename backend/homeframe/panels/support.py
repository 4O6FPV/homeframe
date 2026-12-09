"""Look inside a screen (#235): its device report, and remote access (SSH).

A screen from a Homeframe image has no login. Its owner looks inside it from
the screen's Device page, two ways, both for a Pi or PC screen with
Homeframe's own agent (agent support.py):

- **The device report.** The admin asks; the agent gathers a plain-text
  description of the machine (USB devices, sound, cameras, input, displays,
  network interfaces, recent system messages), redacts and bounds it on the
  screen, and posts it back. The server redacts it once more with the house's
  own words (system/redact.py) and keeps the latest one per screen in memory
  only (`ctx.support`): it is a view of the device, not a record.

- **Remote access.** The admin gives a public key, or asks for a one-time
  password; the server signs a grant with its update key
  (provision/updatekey.py) and sends it to the screen's agent, which passes
  it to the screen's root helper. Root turns SSH on only for a grant that
  key signed (the key every over-the-air update is checked against), so
  neither the screen's device token nor anything on the path can ask for it.

  **The password is never stored.** It is made here, returned to the admin's
  browser once in the answer to the request, and only its SHA-512 crypt hash
  is put in the grant. This module keeps the screen's reported state (off,
  installing, on until when, failed and why) and who asked; no key, no hash.

Admins only (api/screen_support.py), every request written to the audit
trail and the screen's history. docs/SCREEN-SUPPORT.md is the security review.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
import secrets
import time
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, Field, ValidationError

from homeframe.auth.sha512crypt import sha512_crypt
from homeframe.core.errors import Conflict, Invalid, NotFound
from homeframe.models.panel import Panel, utcnow_iso
from homeframe.panels.av import is_wall
from homeframe.panels.remote import NOT_CONNECTED
from homeframe.provision.updatekey import sign

if TYPE_CHECKING:  # pragma: no cover
    from homeframe.core.context import AppContext

#: The agent that knows both (agent/hadash_agent/support.py).
SINCE = (0, 7, 1)
#: The report's parts, in the order the admin shows them.
SECTIONS = ("device", "usb", "sound", "cameras", "input", "displays", "network", "messages")
#: The whole report's text, and one part's (the agent keeps to less).
MAX_REPORT_BYTES = 256 * 1024
MAX_SECTION_BYTES = 160 * 1024
#: A report older than this with no answer did not get one.
REPORT_TIMEOUT_S = 40
#: A remote access request the screen has not answered after this did not arrive.
ASK_TIMEOUT_S = 45

SSH_USER = "homeframe-support"
#: How long remote access may stay on: an hour unless chosen, a day at most.
DEFAULT_HOURS = 1
MAX_HOURS = 24
#: What root checks the signature over (agent/systemd/hadash-helper `_SSH_GRANT`):
#: never a bundle, never an identity proof.
GRANT_PREFIX = b"homeframe-ssh-grant-v1\0"
_KEY = re.compile(
    r"^(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(?:256|384|521)|sk-ssh-ed25519@openssh\.com|"
    r"sk-ecdsa-sha2-nistp256@openssh\.com) ([A-Za-z0-9+/]{40,1500}={0,2})(?: [^\r\n]{0,200})?$"
)
#: A one-time password's letters: no 0/O, 1/l/I to misread off a screen.
_LETTERS = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_LETTER_COUNT = 20

NOT_A_WALL = (
    "Only a screen with the Homeframe agent (a Raspberry Pi or a PC) has a device report "
    "and remote access."
)
TOO_OLD = "This screen needs screen software 0.7.1 or newer. Update it first."


class Section(BaseModel):
    id: str = Field(max_length=16)
    text: str = Field(max_length=MAX_SECTION_BYTES)


class ReportResult(BaseModel):
    """The agent's answer (POST /api/agent/support/report)."""

    id: str = Field(min_length=1, max_length=64)
    ok: bool = False
    result: str | None = Field(default=None, max_length=32)
    sections: list[Section] = Field(default_factory=list, max_length=16)
    agent_version: str | None = Field(default=None, max_length=32)


class RemoteAccess(BaseModel):
    """`remote_access` in the agent's report: root's state file, as read."""

    state: Literal["off", "installing", "on", "failed"] = "off"
    method: Literal["key", "password"] | None = None
    until: int | None = Field(default=None, ge=0, le=4_102_444_800)
    reason: str | None = Field(default=None, max_length=32)
    refused: str | None = Field(default=None, max_length=32)
    # The request this state answers (the server's own id, sent with it).
    ask: str | None = Field(default=None, max_length=32)
    # Where to connect, said only while it is on.
    address: str | None = Field(default=None, max_length=64)
    host: str | None = Field(default=None, max_length=64)


def _wall(ctx: AppContext, panel_id: str) -> Panel:
    panel = ctx.panels.get(panel_id)
    if panel is None:
        raise NotFound("Panel not found")
    if not is_wall(panel):
        raise Invalid(NOT_A_WALL)
    return panel


def _kept(ctx: AppContext, panel_id: str) -> dict[str, Any]:
    return ctx.support.setdefault(panel_id, {})


def supported(panel: Panel) -> bool | None:
    """Whether the screen's agent knows these: None when it has not said its
    version yet."""
    version = (panel.health.agent_version or "").split("+", 1)[0].split(".")
    if len(version) < 2 or not all(part.isdigit() for part in version[:3]):
        return None
    return tuple(int(part) for part in version[:3]) >= SINCE


def _ready(ctx: AppContext, panel_id: str) -> Panel:
    panel = _wall(ctx, panel_id)
    if supported(panel) is False:
        raise Conflict(TOO_OLD)
    if not ctx.directives.has_agent(panel_id):
        raise Conflict(NOT_CONNECTED)
    return panel


# --- the device report ---------------------------------------------------------------


def request_report(ctx: AppContext, panel_id: str, *, actor: str, request: Any) -> dict[str, Any]:
    """Ask the screen for its report now. The answer arrives from its agent
    (`finish_report`); the admin reads it with `report_view`."""
    _ready(ctx, panel_id)
    kept = _kept(ctx, panel_id)
    running = kept.get("report")
    if running and running.get("state") == "running" and \
            time.monotonic() - running["started"] < REPORT_TIMEOUT_S:
        raise Conflict("This screen is already putting a report together. Try again in a moment.")
    request_id = secrets.token_hex(8)
    kept["report"] = {"id": request_id, "state": "running", "started": time.monotonic(),
                      "at": utcnow_iso()}
    ctx.audit.record(actor=actor, action="panel.support.report", target=panel_id, request=request)
    ctx.events.record(panel_id, "device_report", by=actor)
    ctx.directives.send(panel_id, {"type": "device_report", "id": request_id})
    return report_view(ctx, panel_id) or {}


def redacted(ctx: AppContext, sections: list[Section]) -> list[dict[str, str]]:
    """The agent's parts, known ones only, in the admin's order, bounded, and
    through the server's redactor with the house's own words: what the screen
    could not know to leave out (a person's or a room's name in a device's
    label or a log line)."""
    from homeframe.system.redact import Redactor
    from homeframe.system.report import house_words

    try:
        redactor = Redactor(house_words(ctx))
    except Exception:  # noqa: BLE001 - the fixed patterns still apply
        redactor = Redactor()
    by_id = {section.id: section.text for section in sections}
    out: list[dict[str, str]] = []
    left = MAX_REPORT_BYTES
    for name in SECTIONS:
        text = by_id.get(name)
        if text is None:
            continue
        text = redactor.text(text)
        raw = text.encode("utf-8")
        if len(raw) > left:
            text = raw[:left].decode("utf-8", "ignore") + "\n[cut here: too long]"
        left = max(0, left - len(raw))
        out.append({"id": name, "text": text})
    return out


def finish_report(ctx: AppContext, panel: Panel, body: ReportResult,
                  sections: list[dict[str, str]]) -> bool:
    """The agent's answer; False when it is not for the report now asked for
    (a report nobody asked for is not kept)."""
    running = ctx.support.get(panel.id, {}).get("report")
    if not running or running.get("id") != body.id or running.get("state") != "running":
        return False
    ok = bool(body.ok) and bool(sections)
    running.update(
        state="done", ok=ok,
        result=None if ok else (body.result if body.result in ("busy", "failed") else "failed"),
        sections=sections if ok else [],
        agent_version=body.agent_version, at=utcnow_iso(),
    )
    ctx.events.record(panel.id, "device_report_result", ok=ok)
    return True


def waiting_for_report(ctx: AppContext, panel: Panel, request_id: str) -> bool:
    running = ctx.support.get(panel.id, {}).get("report")
    return bool(running and running.get("id") == request_id and running.get("state") == "running")


def report_view(ctx: AppContext, panel_id: str) -> dict[str, Any] | None:
    """The last report, as the admin polls it. One the agent never answered
    ends as `no_answer`."""
    report = ctx.support.get(panel_id, {}).get("report")
    if not report:
        return None
    if report["state"] == "running" and time.monotonic() - report["started"] >= REPORT_TIMEOUT_S:
        report.update(state="done", ok=False, result="no_answer", sections=[])
    return {key: value for key, value in report.items() if key != "started"}


# --- remote access -------------------------------------------------------------------


def public_key(text: str) -> str:
    """One OpenSSH public key line, as `type base64` (the comment is dropped:
    it often holds a person's name and address). Raises Invalid otherwise."""
    lines = [line.strip() for line in (text or "").strip().splitlines() if line.strip()]
    if len(lines) != 1:
        raise Invalid(
            "Paste one public key: a single line that starts with ssh-ed25519 or ssh-rsa.")
    match = _KEY.match(lines[0])
    if match is None:
        if "PRIVATE KEY" in text:
            raise Invalid("That is a private key. Paste the public one (the .pub file).")
        raise Invalid("That is not a public key. It is one line that starts with ssh-ed25519, "
                      "ssh-rsa or ecdsa-sha2, from a file ending in .pub.")
    kind, blob = match.group(1), match.group(2)
    try:
        raw = base64.b64decode(blob, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise Invalid("That public key is damaged. Copy the whole line again.") from exc
    # The key's own first field names its type; a pasted half-line does not match.
    length = int.from_bytes(raw[:4], "big") if len(raw) >= 4 else 0
    if raw[4:4 + length].decode("ascii", "replace") != kind:
        raise Invalid("That public key is damaged. Copy the whole line again.")
    return f"{kind} {blob}"


def fingerprint(key: str) -> str:
    """`SHA256:…` as `ssh-keygen -lf` prints it: what the audit trail keeps."""
    raw = base64.b64decode(key.split(" ", 1)[1])
    return "SHA256:" + base64.b64encode(hashlib.sha256(raw).digest()).decode().rstrip("=")


def make_password() -> str:
    """Twenty letters and digits (about 115 bits): far past guessing, so its
    hash can travel to the screen over the house network."""
    return "".join(secrets.choice(_LETTERS) for _ in range(_LETTER_COUNT))


def _issued_ms(kept: dict[str, Any]) -> int:
    """This grant's time, always later than the last one's for this screen:
    root refuses a grant that is not newer than the last it used."""
    now = max(time.time_ns() // 1_000_000, int(kept.get("issued_ms", 0)) + 1)
    kept["issued_ms"] = now
    return now


def ssh_on(
    ctx: AppContext, panel_id: str, *, key: str | None, hours: int | None, forever: bool,
    actor: str, request: Any,
) -> dict[str, Any]:
    """Turn remote access on: with the admin's public key, or (no key) with a
    one-time password made here and returned once. `forever` ("until I turn
    it off") only with a key."""
    _ready(ctx, panel_id)
    if forever and not key:
        raise Invalid("Remote access with a password always has a time limit. "
                      "Use a public key to keep it on until you turn it off.")
    hours = DEFAULT_HOURS if hours is None else hours
    if not forever and not 1 <= hours <= MAX_HOURS:
        raise Invalid(f"Choose between 1 and {MAX_HOURS} hours.")
    seconds = 0 if forever else hours * 3600
    kept = _kept(ctx, panel_id)
    grant: dict[str, Any] = {
        "v": 1, "action": "on", "nonce": secrets.token_hex(16),
        "issued_ms": _issued_ms(kept), "seconds": seconds,
    }
    password = None
    if key:
        grant["key"] = public_key(key)
        detail = {"method": "key", "key": fingerprint(grant["key"])}
    else:
        password = make_password()
        grant["hash"] = sha512_crypt(password)
        detail = {"method": "password"}
    text = json.dumps(grant, separators=(",", ":"))
    signature = sign(ctx.secrets, GRANT_PREFIX + text.encode("utf-8"))
    ask = secrets.token_hex(8)
    kept["asked"] = {"id": ask, "action": "on", "started": time.monotonic(), "by": actor}
    ctx.audit.record(
        actor=actor, action=f"panel.support.ssh.on.{detail['method']}", target=panel_id,
        detail={**detail, "hours": None if forever else hours}, request=request,
    )
    ctx.events.record(panel_id, "remote_access_asked", on=True, method=detail["method"], by=actor)
    delivered = bool(ctx.directives.send(panel_id, {
        "type": "support_ssh", "action": "on", "ask": ask, "grant": text,
        "signature": signature.hex(),
    }))
    out = {"delivered": delivered, "ssh": ssh_view(ctx, panel_id)}
    if password is not None:
        # Once, to the admin who asked. Not kept here, not logged.
        out["password"] = password
    return out


def ssh_off(ctx: AppContext, panel_id: str, *, actor: str, request: Any) -> dict[str, Any]:
    """Turn remote access off now. No grant: root closes the door for anybody."""
    _wall(ctx, panel_id)
    if not ctx.directives.has_agent(panel_id):
        raise Conflict(NOT_CONNECTED)
    ask = secrets.token_hex(8)
    _kept(ctx, panel_id)["asked"] = {"id": ask, "action": "off", "started": time.monotonic(),
                                     "by": actor}
    ctx.audit.record(actor=actor, action="panel.support.ssh.off", target=panel_id, request=request)
    ctx.events.record(panel_id, "remote_access_asked", on=False, by=actor)
    delivered = bool(ctx.directives.send(panel_id, {"type": "support_ssh", "action": "off",
                                                    "ask": ask}))
    return {"delivered": delivered, "ssh": ssh_view(ctx, panel_id)}


def heard(ctx: AppContext, panel: Panel, said: Any) -> None:
    """A report's `remote_access`. A shape this server does not know is not
    kept, and never refuses the heartbeat. A change goes to the screen's
    history; one the screen made itself (its time ran out, it failed) goes to
    Activity too, since nobody's request says it."""
    try:
        state = RemoteAccess.model_validate(said).model_dump(mode="json")
    except ValidationError:
        return
    kept = _kept(ctx, panel.id)
    before = kept.get("ssh")
    kept["ssh"] = state
    kept["ssh_at"] = utcnow_iso()
    if before is None and state["state"] == "off":
        return
    if before is not None and (before["state"], before.get("reason")) == (
            state["state"], state.get("reason")):
        return
    ctx.events.record(panel.id, "remote_access", state=state["state"], reason=state.get("reason"),
                      method=state.get("method"))
    was = before["state"] if before else "off"
    if state["state"] == "off" and was == "on" and state.get("reason") in ("expired", "clock"):
        ctx.audit.record(actor="homeframe", action="panel.support.ssh.ended", target=panel.id)
    elif state["state"] == "failed" and was != "failed":
        ctx.audit.record(actor="homeframe", action="panel.support.ssh.failed", target=panel.id,
                         detail={"reason": state.get("reason")})


def is_on(ctx: AppContext, panel_id: str) -> bool:
    return (ctx.support.get(panel_id, {}).get("ssh") or {}).get("state") == "on"


def health(ctx: AppContext, panel_id: str) -> dict[str, Any] | None:
    """For Device health: None unless remote access is on; else how long is left."""
    said = ctx.support.get(panel_id, {}).get("ssh") or {}
    if said.get("state") != "on":
        return None
    until = said.get("until")
    minutes = max(1, round((until - time.time()) / 60)) if isinstance(until, int) else None
    return {"on": True, "minutes": minutes}


def ssh_view(ctx: AppContext, panel_id: str) -> dict[str, Any]:
    """Remote access as the admin shows it: the screen's own word, or
    "installing" while a request made here has not been answered yet."""
    kept = ctx.support.get(panel_id, {})
    said = dict(kept.get("ssh") or {"state": "off"})
    asked = kept.get("asked")
    if asked and said.get("ask") != asked["id"]:
        if time.monotonic() - asked["started"] < ASK_TIMEOUT_S:
            said = ({"state": "installing"} if asked["action"] == "on"
                    else {**said, "pending": "off"})
        elif asked["action"] == "on":
            said = {"state": "failed", "reason": "no_answer"}
        else:
            said["reason"] = "no_answer"
    until = said.pop("until", None)
    said.pop("ask", None)
    return {
        **said,
        "until": datetime.fromtimestamp(until, UTC).isoformat(timespec="seconds")
        if isinstance(until, int) and said.get("state") == "on" else None,
        "user": SSH_USER,
    }


def view(ctx: AppContext, panel_id: str) -> dict[str, Any]:
    """Everything the screen's "Look inside this screen" section shows."""
    panel = _wall(ctx, panel_id)
    return {
        "connected": ctx.directives.has_agent(panel_id),
        "supported": supported(panel),
        "report": report_view(ctx, panel_id),
        "ssh": ssh_view(ctx, panel_id),
        "max_hours": MAX_HOURS,
    }
