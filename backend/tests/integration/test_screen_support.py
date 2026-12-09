"""Look inside a screen: its device report and remote access (SSH)
(#235; panels/support.py, api/screen_support.py, auth/sha512crypt.py).

Pinned:

- the report is asked for with a directive, written to the audit trail and
  the screen's history, kept in memory only for the request that is waiting,
  bounded, and redacted again with the house's own words;
- remote access goes to the screen as a grant signed with the server's
  update key (what the screen's root helper checks); a one-time password is
  in the answer once and nowhere else, and only its hash travels;
- "until I turn it off" needs a key; a time limit is 1 to 24 hours;
- the state shown is the screen's own, "installing" while a request made
  here is unanswered; an end the screen made itself reaches Activity;
- Device health says remote access is on, and never as a fault;
- every route is an admin's (a signed-in viewer is refused too).
"""

from __future__ import annotations

import base64
import json
import struct

from cryptography.hazmat.primitives import serialization

from homeframe.auth.sha512crypt import sha512_crypt
from homeframe.core import device_checks
from homeframe.panels import support
from homeframe.provision.updatekey import public_pem
from tests.conftest import AdminClient, without_session

VIEWER = "sam"
VIEWER_PASSWORD = "a-viewer-password-long-enough"


def _key_line(kind: str = "ssh-ed25519", comment: str = "") -> str:
    blob = struct.pack(">I", len(kind)) + kind.encode() + struct.pack(">I", 32) + b"\x07" * 32
    return f"{kind} {base64.b64encode(blob).decode()}" + (f" {comment}" if comment else "")


KEY = _key_line()


def _wall(admin: AdminClient, panel_id: str = "kitchen") -> str:
    assert admin.post("/api/panels", json={"id": panel_id, "name": "Kitchen"}).status_code == 201
    return admin.post(f"/api/panels/{panel_id}/token").json()["token"]


def _report(admin: AdminClient, token: str, **body) -> dict:
    body = {"screen_state": "on", "agent_version": "0.7.1", **body}
    with without_session(admin) as anon:
        response = anon.post("/api/agent/report", json=body, headers={"X-Panel-Token": token})
    assert response.status_code == 200, response.text
    return response.json()


def _agent_post(admin: AdminClient, token: str, path: str, **kwargs):
    with without_session(admin) as anon:
        return anon.post(path, headers={"X-Panel-Token": token}, **kwargs)


def _attach(app, panel_id: str = "kitchen") -> list[dict]:
    sent: list[dict] = []
    app.state.ctx.directives.subscribe(panel_id, sent.append, kind="agent")
    return sent


def _actions(app) -> list[str]:
    return [row.get("action") for row in app.state.ctx.audit.tail()]


def _ready(app, admin: AdminClient) -> tuple[str, list[dict]]:
    token = _wall(admin)
    _report(admin, token)
    return token, _attach(app)


# --- the device report -----------------------------------------------------------------


def test_a_report_is_asked_for_logged_and_shown(app, admin_client: AdminClient) -> None:
    token = _wall(admin_client)
    _report(admin_client, token)
    # No agent connected: said, and nothing is logged as asked.
    assert admin_client.post("/api/panels/kitchen/support/report").status_code == 409
    assert "panel.support.report" not in _actions(app)
    sent = _attach(app)
    started = admin_client.post("/api/panels/kitchen/support/report")
    assert started.status_code == 200, started.text
    directive = sent[-1]
    assert directive["type"] == "device_report" and started.json()["state"] == "running"
    # One at a time.
    assert admin_client.post("/api/panels/kitchen/support/report").status_code == 409
    answer = _agent_post(admin_client, token, "/api/agent/support/report", json={
        "id": directive["id"], "ok": True, "agent_version": "0.7.1",
        "sections": [{"id": "usb", "text": "Bus 001 Device 003: ID 046d:0825 Acme Webcam"},
                     {"id": "device", "text": "Model: Acme Mini 5"},
                     {"id": "surprise", "text": "not a part the admin knows"}]})
    assert answer.json() == {"ok": True}
    report = admin_client.get("/api/panels/kitchen/support/report").json()["report"]
    assert (report["state"], report["ok"]) == ("done", True)
    # The admin's order, and only the parts it knows.
    assert [s["id"] for s in report["sections"]] == ["device", "usb"]
    assert "046d:0825 Acme Webcam" in report["sections"][1]["text"]
    assert "started" not in report
    assert admin_client.get("/api/panels/kitchen/support").json()["report"]["state"] == "done"
    assert "panel.support.report" in _actions(app)
    kinds = [event["kind"] for event in admin_client.get(
        "/api/panels/kitchen/events").json()["events"]]
    assert "device_report" in kinds and "device_report_result" in kinds
    said = [item["sentence"] for item in admin_client.get("/api/activity").json()["items"]]
    assert any("asked the screen “Kitchen” for a device report" in line for line in said)


def test_a_report_nobody_asked_for_is_not_kept(app, admin_client: AdminClient) -> None:
    token, sent = _ready(app, admin_client)
    body = {"id": "nobody", "ok": True, "sections": [{"id": "usb", "text": "x"}]}
    assert _agent_post(admin_client, token, "/api/agent/support/report", json=body
                       ).status_code == 409
    admin_client.post("/api/panels/kitchen/support/report")
    body["id"] = sent[-1]["id"]
    assert _agent_post(admin_client, token, "/api/agent/support/report", json=body
                       ).json() == {"ok": True}
    # Answered once: a second answer to the same request is nobody's.
    assert _agent_post(admin_client, token, "/api/agent/support/report", json=body
                       ).status_code == 409
    assert _agent_post(admin_client, token, "/api/agent/support/report", content=b"{"
                       ).status_code == 400


def test_the_report_is_redacted_again_with_the_houses_words(app, admin_client: AdminClient) -> None:
    token, sent = _ready(app, admin_client)
    admin_client.post("/api/panels/kitchen/support/report")
    text = ("usb 1-2: Product: Kitchen speaker\n"
            "agent: token=" + "abcdef0123" * 2 + " reached https://house.example.org/api")
    _agent_post(admin_client, token, "/api/agent/support/report", json={
        "id": sent[-1]["id"], "ok": True, "sections": [{"id": "messages", "text": text}]})
    report = admin_client.get("/api/panels/kitchen/support/report").json()["report"]
    shown = report["sections"][0]["text"]
    assert "abcdef0123" not in shown and "house.example.org" not in shown
    # The screen's own name is the house's word.
    assert "Kitchen" not in shown and "usb 1-2: Product:" in shown


def test_a_report_is_bounded_and_a_failed_one_says_so(app, admin_client: AdminClient) -> None:
    token, sent = _ready(app, admin_client)
    admin_client.post("/api/panels/kitchen/support/report")
    huge = {"id": sent[-1]["id"], "ok": True,
            "sections": [{"id": "messages", "text": "k" * (support.MAX_SECTION_BYTES + 1)}]}
    assert _agent_post(admin_client, token, "/api/agent/support/report", json=huge
                       ).status_code == 400
    big = "line of a kernel message\n" * 6000
    parts = [{"id": name, "text": big} for name in ("device", "usb", "messages")]
    _agent_post(admin_client, token, "/api/agent/support/report",
                json={"id": sent[-1]["id"], "ok": True, "sections": parts})
    report = admin_client.get("/api/panels/kitchen/support/report").json()["report"]
    total = sum(len(s["text"].encode()) for s in report["sections"])
    assert total <= support.MAX_REPORT_BYTES + 128
    admin_client.post("/api/panels/kitchen/support/report")
    _agent_post(admin_client, token, "/api/agent/support/report",
                json={"id": sent[-1]["id"], "ok": False, "result": "busy"})
    report = admin_client.get("/api/panels/kitchen/support/report").json()["report"]
    assert (report["ok"], report["result"], report["sections"]) == (False, "busy", [])


def test_a_report_the_screen_never_answers_ends(
    app, admin_client: AdminClient, monkeypatch,
) -> None:
    _token, _sent = _ready(app, admin_client)
    admin_client.post("/api/panels/kitchen/support/report")
    monkeypatch.setattr(support, "REPORT_TIMEOUT_S", 0)
    report = admin_client.get("/api/panels/kitchen/support/report").json()["report"]
    assert (report["state"], report["ok"], report["result"]) == ("done", False, "no_answer")


# --- remote access -----------------------------------------------------------------------


def _verify(app, directive: dict) -> dict:
    """What the screen's root helper does: the pinned key over the grant."""
    key = serialization.load_pem_public_key(public_pem(app.state.ctx.secrets))
    key.verify(bytes.fromhex(directive["signature"]),
               b"homeframe-ssh-grant-v1\0" + directive["grant"].encode())
    return json.loads(directive["grant"])


def test_a_key_goes_to_the_screen_in_a_grant_the_update_key_signed(
    app, admin_client: AdminClient,
) -> None:
    _token, sent = _ready(app, admin_client)
    asked = admin_client.post("/api/panels/kitchen/support/ssh", json={
        "public_key": _key_line(comment="sam@laptop"), "hours": 4})
    assert asked.status_code == 200, asked.text
    assert "no-store" in asked.headers["cache-control"]
    assert "password" not in asked.json() and asked.json()["delivered"] is True
    assert asked.json()["ssh"]["state"] == "installing"
    directive = sent[-1]
    assert directive["type"] == "support_ssh" and directive["action"] == "on"
    grant = _verify(app, directive)
    # The comment (a name, a machine) does not travel.
    assert grant["key"] == KEY and "hash" not in grant
    assert grant["seconds"] == 4 * 3600 and grant["v"] == 1 and grant["action"] == "on"
    assert len(grant["nonce"]) == 32 and isinstance(grant["issued_ms"], int)
    row = next(r for r in app.state.ctx.audit.tail() if r["action"] == "panel.support.ssh.on.key")
    assert row["detail"]["key"].startswith("SHA256:") and row["detail"]["hours"] == 4
    assert KEY.split()[1] not in json.dumps(row)


def test_each_grant_is_newer_than_the_last(app, admin_client: AdminClient) -> None:
    _token, sent = _ready(app, admin_client)
    for _ in range(3):
        admin_client.post("/api/panels/kitchen/support/ssh", json={"public_key": KEY})
    issued = [json.loads(d["grant"])["issued_ms"] for d in sent if d.get("type") == "support_ssh"]
    assert issued == sorted(set(issued)) and len(issued) == 3


def test_a_one_time_password_is_shown_once_and_only_its_hash_travels(
    app, admin_client: AdminClient,
) -> None:
    _token, sent = _ready(app, admin_client)
    asked = admin_client.post("/api/panels/kitchen/support/ssh", json={})
    assert asked.status_code == 200, asked.text
    password = asked.json()["password"]
    assert len(password) == 20 and password.isalnum()
    grant = _verify(app, sent[-1])
    assert "key" not in grant and grant["seconds"] == 3600
    salt = grant["hash"].split("$")[2]
    assert grant["hash"] == sha512_crypt(password, salt)
    # Not in the directive, not in the trail, not kept by the server.
    assert password not in json.dumps(sent[-1])
    assert password not in json.dumps(app.state.ctx.audit.tail())
    assert password not in json.dumps(app.state.ctx.support, default=str)
    assert grant["hash"] not in json.dumps(app.state.ctx.support, default=str)
    assert password not in admin_client.get("/api/panels/kitchen/support").text
    assert "panel.support.ssh.on.password" in _actions(app)
    # Another one is another password.
    again = admin_client.post("/api/panels/kitchen/support/ssh", json={}).json()["password"]
    assert again != password


def test_the_reference_hashes() -> None:
    assert sha512_crypt("Hello world!", "saltstring") == (
        "$6$saltstring$svn8UoSVapNtMuq1ukKS4tPQd8iKwSMHWjl/O817G3uBnIFNjnQJuesI68u4OTLiBFdcbYEdFCoEO"
        "faS35inz1")
    # From `openssl passwd -6`: a password of exactly one SHA-512 block, one
    # longer than a block with a letter outside ASCII, and the shortest salt.
    assert sha512_crypt("p" * 64, "ab./CD01efGH23ij") == (
        "$6$ab./CD01efGH23ij$MCTORb6Sdsh46zVR3rkDP6hyKwVjM0MtTOXHisDjTtEFoEf4xNzWZP3TLi8c/krghI"
        "D/ehVZUAu7mvgIp3oYG.")
    assert sha512_crypt("long pass \u00e9 " * 12, "Zz9.") == (
        "$6$Zz9.$UApM1fjB4h3WvpM3bF/bS.UodU/PC/nQfRrBJCJ0JxO6/dLLFU2yijEyCRM8p9KrGKZPOKmniP60Jv"
        "GRARIkL0")
    assert sha512_crypt("abcdefghjkmnpqrstuvw", "q") == (
        "$6$q$bxLd6R1bl9ZnxYJEQ7uBXms1mCcgE8EQOCmCueHVm2/IqMu0lZusvDx8zLCGvYkzx8oekpRvCYhIPeNvKu"
        "Dbp/")
    made = sha512_crypt("x")
    assert made.startswith("$6$") and len(made.split("$")[2]) == 16
    assert len(made.split("$")[3]) == 86
    assert sha512_crypt("x") != made


def test_what_is_refused_before_anything_is_sent(app, admin_client: AdminClient) -> None:
    _token, sent = _ready(app, admin_client)
    post = lambda body: admin_client.post("/api/panels/kitchen/support/ssh", json=body)  # noqa: E731
    # "Until I turn it off" only with a key.
    assert post({"until_off": True}).status_code == 422
    assert post({"hours": 25, "public_key": KEY}).status_code == 422
    assert post({"hours": 0}).status_code == 422
    # Put together here so no scanner reads this file as holding a key.
    kind = "OPENSSH " + "PRIVATE KEY"
    private = f"-----BEGIN {kind}-----\nabc\n-----END {kind}-----"
    for bad in ("not a key", private,
                KEY + "\n" + KEY, 'command="sh" ' + KEY, "ssh-rsa " + KEY.split()[1],
                "ssh-ed25519 AAAA"):
        refused = post({"public_key": bad})
        assert refused.status_code == 422, bad
    assert "private key" in post({"public_key": "-----BEGIN OPENSSH PRIVATE KEY-----"}).text
    assert not [d for d in sent if d.get("type") == "support_ssh"]
    assert not [a for a in _actions(app) if a.startswith("panel.support.ssh")]
    assert post({"public_key": KEY, "until_off": True}).status_code == 200
    assert _verify(app, sent[-1])["seconds"] == 0


def test_the_state_shown_is_the_screens_own(app, admin_client: AdminClient) -> None:
    token, sent = _ready(app, admin_client)
    assert admin_client.get("/api/panels/kitchen/support").json()["ssh"] == {
        "state": "off", "until": None, "user": "homeframe-support"}
    admin_client.post("/api/panels/kitchen/support/ssh", json={"public_key": KEY})
    ask = sent[-1]["ask"]
    # A heartbeat that left before the request arrived says nothing about it.
    _report(admin_client, token, remote_access={"state": "failed", "reason": "sshd_config"})
    assert admin_client.get("/api/panels/kitchen/support").json()["ssh"]["state"] == "installing"
    _report(admin_client, token, remote_access={
        "state": "on", "method": "key", "until": 1_900_000_000, "ask": ask,
        "address": "192.0.2.10", "host": "homeframe-1a2b"})
    ssh = admin_client.get("/api/panels/kitchen/support").json()["ssh"]
    assert ssh == {"state": "on", "method": "key", "reason": None, "refused": None,
                   "address": "192.0.2.10", "host": "homeframe-1a2b",
                   "until": "2030-03-17T17:46:40+00:00", "user": "homeframe-support"}
    kinds = [event["kind"] for event in admin_client.get(
        "/api/panels/kitchen/events").json()["events"]]
    assert "remote_access" in kinds and "remote_access_asked" in kinds
    # A shape this server does not know never refuses the heartbeat.
    _report(admin_client, token, remote_access={"state": "sideways"})
    assert admin_client.get("/api/panels/kitchen/support").json()["ssh"]["state"] == "on"


def test_off_needs_no_grant_and_the_screens_own_end_reaches_activity(
    app, admin_client: AdminClient,
) -> None:
    token, sent = _ready(app, admin_client)
    _report(admin_client, token, remote_access={"state": "on", "method": "password",
                                                "until": 1_900_000_000})
    off = admin_client.delete("/api/panels/kitchen/support/ssh")
    assert off.status_code == 200 and off.json()["ssh"]["pending"] == "off"
    assert sent[-1]["type"] == "support_ssh" and sent[-1]["action"] == "off"
    assert "grant" not in sent[-1]
    _report(admin_client, token, remote_access={"state": "off", "reason": "asked",
                                                "ask": sent[-1]["ask"]})
    assert admin_client.get("/api/panels/kitchen/support").json()["ssh"]["state"] == "off"
    assert "panel.support.ssh.off" in _actions(app)
    assert "panel.support.ssh.ended" not in _actions(app)
    # Its time ran out on the screen: nobody's request, so the house says it.
    _report(admin_client, token, remote_access={"state": "on", "method": "key",
                                                "until": 1_900_000_000})
    _report(admin_client, token, remote_access={"state": "off", "reason": "expired"})
    assert "panel.support.ssh.ended" in _actions(app)
    said = [item["sentence"] for item in admin_client.get("/api/activity").json()["items"]]
    assert "Remote access (SSH) to the screen “Kitchen” ended at its time limit." in said
    assert any("turned off remote access (SSH) to the screen “Kitchen”" in line for line in said)


def test_a_request_the_screen_never_answers_fails(
    app, admin_client: AdminClient, monkeypatch,
) -> None:
    _token, _sent = _ready(app, admin_client)
    admin_client.post("/api/panels/kitchen/support/ssh", json={"public_key": KEY})
    monkeypatch.setattr(support, "ASK_TIMEOUT_S", 0)
    ssh = admin_client.get("/api/panels/kitchen/support").json()["ssh"]
    assert (ssh["state"], ssh["reason"]) == ("failed", "no_answer")


def test_an_older_agent_a_tablet_and_a_silent_screen_are_told_why(
    app, admin_client: AdminClient,
) -> None:
    token = _wall(admin_client)
    _report(admin_client, token, agent_version="0.7.0")
    _attach(app)
    assert admin_client.get("/api/panels/kitchen/support").json()["supported"] is False
    refused = admin_client.post("/api/panels/kitchen/support/ssh", json={"public_key": KEY})
    assert refused.status_code == 409 and "0.7.1" in refused.text
    assert admin_client.post("/api/panels/kitchen/support/report").status_code == 409
    tablet = _wall(admin_client, "hall")
    _report(admin_client, tablet, platform="android", plugged=True)
    assert admin_client.get("/api/panels/hall/support").status_code == 422
    assert admin_client.post("/api/panels/hall/support/ssh", json={}).status_code == 422
    assert admin_client.get("/api/panels/nobody/support").status_code == 404


def test_device_health_says_remote_access_is_on_and_never_as_a_fault(
    app, admin_client: AdminClient,
) -> None:
    token, _sent = _ready(app, admin_client)
    assert support.health(app.state.ctx, "kitchen") is None
    assert device_checks.remote_access({"remote_access": None}) is None
    _report(admin_client, token, remote_access={"state": "on", "method": "key"})
    assert support.health(app.state.ctx, "kitchen") == {"on": True, "minutes": None}
    assert device_checks.remote_access({"remote_access": {"on": True, "minutes": None}}) == {
        "id": "remote_access", "result": "ok", "reason": "on", "params": {}}
    assert device_checks.remote_access({"remote_access": {"on": True, "minutes": 42}}) == {
        "id": "remote_access", "result": "ok", "reason": "on_timed", "params": {"minutes": 42}}
    found = admin_client.post("/api/device-health/panel/kitchen/diagnose").json()
    assert any(c["id"] == "remote_access" and c["result"] == "ok" for c in found["checks"])
    assert (found["verdict"] or {}).get("id") != "remote_access"


def test_every_route_is_an_admins(app, admin_client: AdminClient) -> None:
    _ready(app, admin_client)
    routes = (("get", "/api/panels/kitchen/support", None),
              ("post", "/api/panels/kitchen/support/report", None),
              ("get", "/api/panels/kitchen/support/report", None),
              ("post", "/api/panels/kitchen/support/ssh", {"public_key": KEY}),
              ("delete", "/api/panels/kitchen/support/ssh", None))
    with without_session(admin_client) as anon:
        for method, path, body in routes:
            kwargs = {"json": body} if body is not None else {}
            assert getattr(anon, method)(path, **kwargs).status_code in (401, 403), path
        # The agent's own route needs the screen's key.
        assert anon.post("/api/agent/support/report", json={}).status_code in (401, 403)
    # A signed-in family member is not an admin either.
    app.state.ctx.users.create(VIEWER, "Sam", VIEWER_PASSWORD, role="viewer")
    login = admin_client.raw.post(
        "/api/auth/login", json={"username": VIEWER, "password": VIEWER_PASSWORD})
    assert login.status_code == 200, login.text
    admin_client.csrf_token = login.json()["csrf_token"]
    for method, path, body in routes:
        kwargs = {"json": body} if body is not None else {}
        assert getattr(admin_client, method)(path, **kwargs).status_code == 403, path
    assert not [a for a in _actions(app) if a.startswith("panel.support")]
