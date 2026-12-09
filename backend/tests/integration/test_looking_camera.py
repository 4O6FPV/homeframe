"""Who's looking from a wall screen's own camera (panels/looking_camera.py,
api/agent.py `/looking/still`, models/panel.py `LookingPolicy.own_camera`).

Pinned:

- off by default: the agent is served `own_camera: false`, and a still that
  arrives anyway is not looked at;
- the setting reaches the agent in its config, in every report's reply and as
  a directive on a change;
- a still is handed to Frigate's recognizer and to the same rule a Frigate
  camera's faces go through, and nothing of it is kept;
- the still of a camera mounted upside down is turned first;
- the reply tells the agent how long to wait; Frigate being away is a long wait;
- the admin is told whether the screen has a camera, what its watch says, and
  how the last still went (why nobody was greeted), without a picture and
  without a household member's name;
- only a wall's own agent may send one.

Frigate is a stub here: no picture in this file is of anybody.
"""

from __future__ import annotations

import json

import pytest

from homeframe.frigate.client import FrigateClient, FrigateError
from homeframe.panels import looking_camera
from tests.conftest import AdminClient, without_session

CAMERA = {"id": "usb-Acme_Webcam-video-index0", "name": "Acme Webcam", "bus": "usb"}
AV = {
    "audio": {"ok": False, "why": "no_service", "inputs": [], "outputs": []},
    "cameras": [CAMERA],
    "picked": {"camera": CAMERA["id"], "camera_auto": True},
}
JPEG = b"\xff\xd8\xff\xdb" + b"\x00" * 32 + b"\xff\xd9"
ON = {"looking": {"enabled": True, "own_camera": True}}


def _wall(admin: AdminClient, panel_id: str = "kitchen") -> str:
    assert admin.post("/api/panels", json={"id": panel_id, "name": "Kitchen"}).status_code == 201
    return admin.post(f"/api/panels/{panel_id}/token").json()["token"]


def _report(admin: AdminClient, token: str, **body) -> dict:
    body = {"screen_state": "on", "agent_version": "0.7.0", **body}
    with without_session(admin) as anon:
        response = anon.post("/api/agent/report", json=body, headers={"X-Panel-Token": token})
    assert response.status_code == 200, response.text
    return response.json()


def _still(admin: AdminClient, token: str, image: bytes = JPEG, content_type: str = "image/jpeg"):
    with without_session(admin) as anon:
        return anon.post("/api/agent/looking/still", content=image,
                         headers={"X-Panel-Token": token, "Content-Type": content_type})


class Recognizer:
    """Frigate's recognizer and the looking rule, both stubbed: what was asked."""

    def __init__(self, app, monkeypatch, found=("alex", 0.93), household=True) -> None:
        # `found`: a (name, score), None for no face, a dict for Frigate's
        # own three parts, an exception for a Frigate that cannot be asked.
        self.found, self.household = found, household
        # How the rule says it went for a household member.
        self.outcome = "greeted"
        self.pictures: list[bytes] = []
        self.handled: list[tuple[str, str, float]] = []
        ctx = app.state.ctx
        monkeypatch.setattr(ctx.frigate, "read_face", self.recognize)
        monkeypatch.setattr(ctx.looking, "look_own", self.handle)
        # Two stills in one test are not "too soon".
        monkeypatch.setattr(looking_camera, "MIN_GAP_S", 0.0)

    async def recognize(self, image: bytes):
        self.pictures.append(image)
        if isinstance(self.found, Exception):
            raise self.found
        if isinstance(self.found, dict):
            return self.found
        if self.found is None:
            return {"face": False, "name": None, "score": None}
        return {"face": True, "name": self.found[0], "score": self.found[1]}

    async def handle(self, panel, name, score) -> str:
        self.handled.append((panel.id, name, score))
        return self.outcome if self.household else "not_household"


def test_off_by_default_and_a_still_is_not_looked_at(app, admin_client, monkeypatch) -> None:
    token = _wall(admin_client)
    stub = Recognizer(app, monkeypatch)
    assert _report(admin_client, token)["looking"] == {"own_camera": False, "interval": 3}
    answer = _still(admin_client, token)
    assert answer.status_code == 200
    assert answer.json() == {"ok": False, "seen": False,
                             "wait": looking_camera.WAIT_UNAVAILABLE_S}
    assert stub.pictures == []
    # The camera alone is not enough either: Who's looking must be on.
    admin_client.patch("/api/panels/kitchen", json={"looking": {"enabled": False,
                                                                "own_camera": True}})
    assert _report(admin_client, token)["looking"]["own_camera"] is False
    assert _still(admin_client, token).json()["ok"] is False and stub.pictures == []


def test_the_setting_reaches_the_agent_now_and_in_every_reply(app, admin_client) -> None:
    token = _wall(admin_client)
    sent: list[dict] = []
    app.state.ctx.directives.subscribe("kitchen", sent.append, kind="agent")
    saved = admin_client.patch("/api/panels/kitchen", json=ON)
    assert saved.status_code == 200, saved.text
    assert saved.json()["looking"] == {"enabled": True, "face_camera": None, "min_score": 0.85,
                                       "cooldown_minutes": 10, "own_camera": True}
    assert {"type": "looking", "settings": {"own_camera": True, "interval": 3}} in sent
    assert _report(admin_client, token)["looking"]["own_camera"] is True
    with without_session(admin_client) as anon:
        config = anon.get("/api/agent/config", headers={"X-Panel-Token": token}).json()
    assert config["looking"] == {"own_camera": True, "interval": 3}
    admin_client.patch("/api/panels/kitchen", json={"looking": {"enabled": False}})
    assert sent[-1] == {"type": "looking", "settings": {"own_camera": False, "interval": 3}}


def test_a_still_is_asked_of_frigate_and_goes_through_the_same_rule(
    app, admin_client, monkeypatch, tmp_path
) -> None:
    token = _wall(admin_client)
    admin_client.patch("/api/panels/kitchen", json=ON)
    stub = Recognizer(app, monkeypatch)
    answer = _still(admin_client, token)
    assert answer.json() == {"ok": True, "seen": True, "wait": looking_camera.WAIT_SEEN_S}
    assert stub.pictures == [JPEG] and stub.handled == [("kitchen", "alex", 0.93)]
    # Nothing of the picture is kept: not in the server's memory of the screen,
    # not in its history, and there is no route that gives it back.
    kept = app.state.ctx.av.get("kitchen", {})
    assert not any(isinstance(value, (bytes, tuple)) for value in kept.values())
    assert JPEG.hex() not in json.dumps(app.state.ctx.events.recent("kitchen"))
    assert admin_client.get("/api/panels/kitchen/av/still").status_code == 404
    # A face that is nobody's here, and no face at all: a short wait.
    stub.household = False
    assert _still(admin_client, token).json() == {
        "ok": True, "seen": False, "wait": looking_camera.WAIT_NOBODY_S}
    stub.found = None
    assert _still(admin_client, token).json()["seen"] is False
    assert len(stub.handled) == 2


def test_a_camera_mounted_upside_down_is_looked_at_the_right_way_up(
    app, admin_client, monkeypatch
) -> None:
    """#232: a face on its head is nobody. The still is turned before Frigate
    is asked; the right way up it goes on as it came."""
    from tests.integration.test_screen_av import _picture, _top_is_red

    token = _wall(admin_client)
    admin_client.patch("/api/panels/kitchen", json=ON)
    stub = Recognizer(app, monkeypatch, found=None)
    picture = _picture()
    assert _still(admin_client, token, image=picture).json()["ok"] is True
    assert stub.pictures == [picture]
    assert admin_client.put("/api/panels/kitchen/camera", json={"upside_down": True}
                            ).status_code == 200
    assert _still(admin_client, token, image=picture).json()["ok"] is True
    assert _top_is_red(stub.pictures[0]) and not _top_is_red(stub.pictures[1])


def test_frigate_away_is_a_long_wait_and_stills_cannot_flood_it(
    app, admin_client, monkeypatch
) -> None:
    token = _wall(admin_client)
    admin_client.patch("/api/panels/kitchen", json=ON)
    stub = Recognizer(app, monkeypatch, found=FrigateError("Frigate is not configured"))
    assert _still(admin_client, token).json() == {
        "ok": False, "seen": False, "wait": looking_camera.WAIT_UNAVAILABLE_S}
    stub.found = ("alex", 0.93)
    monkeypatch.setattr(looking_camera, "MIN_GAP_S", 3600.0)
    assert _still(admin_client, token).json()["ok"] is False
    assert len(stub.pictures) == 1


def test_only_a_small_jpeg_from_the_screens_own_agent(app, admin_client, monkeypatch) -> None:
    token = _wall(admin_client)
    admin_client.patch("/api/panels/kitchen", json=ON)
    stub = Recognizer(app, monkeypatch)
    assert _still(admin_client, token, content_type="image/png").status_code == 415
    assert _still(admin_client, token, image=b"not a picture").status_code == 400
    big = JPEG + b"\x00" * looking_camera.MAX_STILL_BYTES
    assert _still(admin_client, token, image=big).status_code == 400
    assert _still(admin_client, "not-a-token").status_code in (401, 403)
    assert stub.pictures == []


def test_the_admin_is_told_about_the_camera_and_the_watch(admin_client: AdminClient) -> None:
    token = _wall(admin_client)
    panel = admin_client.get("/api/panels/kitchen").json()
    assert panel["has_camera"] is False and panel["looking_state"] is None
    _report(admin_client, token, av=AV, looking={"state": "watching"})
    panel = admin_client.get("/api/panels/kitchen").json()
    assert panel["has_camera"] is True and panel["looking_state"] == "watching"
    listed = next(p for p in admin_client.get("/api/panels").json()["panels"]
                  if p["id"] == "kitchen")
    assert listed["has_camera"] is True
    # A state this server does not know is not kept, and never refuses the heartbeat.
    _report(admin_client, token, looking={"state": "dancing"})
    assert admin_client.get("/api/panels/kitchen").json()["looking_state"] == "watching"


def test_the_admin_is_told_how_the_last_still_went(app, admin_client, monkeypatch) -> None:
    token = _wall(admin_client)
    admin_client.patch("/api/panels/kitchen", json=ON)
    stub = Recognizer(app, monkeypatch, found=None)

    def last():
        return admin_client.get("/api/panels/kitchen").json()["last_look"]

    assert last() is None
    _still(admin_client, token)
    first = last()
    assert first["outcome"] == "no_face" and first["score"] is None and first["name"] is None
    assert first["at"].endswith("+00:00")
    # A face Frigate has no name for.
    stub.found = {"face": True, "name": None, "score": 0.2}
    _still(admin_client, token)
    assert last()["outcome"] == "unknown_face"
    # A household member, greeted and then only seen: the score, never the name.
    stub.found = ("alex", 0.934)
    _still(admin_client, token)
    assert {k: last()[k] for k in ("outcome", "score", "name")} == {
        "outcome": "greeted", "score": 0.93, "name": None}
    stub.outcome = "seen"
    _still(admin_client, token)
    assert last()["outcome"] == "seen" and last()["name"] is None
    # Under the screen's score: both numbers, no name.
    stub.outcome = "low_score"
    stub.found = ("alex", 0.61)
    _still(admin_client, token)
    assert {k: last()[k] for k in ("outcome", "score", "needed", "name")} == {
        "outcome": "low_score", "score": 0.61, "needed": 0.85, "name": None}
    # A name that is nobody's here: said, so the admin can put it on a person.
    stub.household = False
    stub.found = ("lodger", 0.9)
    _still(admin_client, token)
    assert last()["outcome"] == "not_household" and last()["name"] == "lodger"
    # Frigate away.
    stub.found = FrigateError("Frigate is not configured")
    _still(admin_client, token)
    assert last()["outcome"] == "unavailable"
    # Nothing of any picture, and not in the screen's history.
    assert JPEG.hex() not in json.dumps(last())
    assert "last_look" not in json.dumps(app.state.ctx.events.recent("kitchen"))
    listed = next(p for p in admin_client.get("/api/panels").json()["panels"]
                  if p["id"] == "kitchen")
    assert listed["last_look"]["outcome"] == "unavailable"


@pytest.mark.parametrize(
    ("status_code", "body", "expected"),
    [
        (200, {"success": True, "score": 0.93, "face_name": "alex"},
         {"face": True, "name": "alex", "score": 0.93}),
        (200, {"success": True, "score": 0.2, "face_name": "unknown"},
         {"face": True, "name": None, "score": 0.2}),
        (400, {"success": False, "message": "No face was detected."},
         {"face": False, "name": None, "score": None}),
        (400, {"success": False, "message": "No face was recognized."},
         {"face": True, "name": None, "score": None}),
        (200, {"success": True, "score": "high", "face_name": "alex"},
         {"face": True, "name": None, "score": None}),
    ],
)
async def test_frigates_answer_in_three_parts(monkeypatch, status_code, body, expected) -> None:
    frigate = FrigateClient(None)  # type: ignore[arg-type]

    async def request(*_args, **_kwargs):
        return Answer(status_code, body)

    monkeypatch.setattr(frigate, "_request", request)
    assert await frigate.read_face(JPEG) == expected


# --- Frigate's recognizer, as this server asks it -------------------------------------


class Answer:
    def __init__(self, status_code: int, body) -> None:
        self.status_code, self._body = status_code, body

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


@pytest.mark.parametrize(
    ("status_code", "body", "expected"),
    [
        (200, {"success": True, "score": 0.93, "face_name": "alex"}, ("alex", 0.93)),
        (200, {"success": True, "score": 0.2, "face_name": "unknown"}, None),
        (400, {"success": False, "message": "No face was detected."}, None),
        (200, {"success": True, "score": "high", "face_name": "alex"}, None),
        (200, {"success": True, "score": 0.9, "face_name": None}, None),
    ],
)
async def test_frigates_answer_is_a_name_and_a_score_or_nobody(
    monkeypatch, status_code, body, expected
) -> None:
    frigate = FrigateClient(None)  # type: ignore[arg-type]
    asked: list[tuple] = []

    async def request(method, path, **kwargs):
        asked.append((method, path, kwargs))
        return Answer(status_code, body)

    monkeypatch.setattr(frigate, "_request", request)
    assert await frigate.recognize_face(JPEG) == expected
    method, path, kwargs = asked[0]
    assert (method, path) == ("POST", "/api/faces/recognize")
    assert kwargs["files"] == {"file": ("face.jpg", JPEG, "image/jpeg")}
    assert kwargs["track_error"] is False


async def test_an_answer_frigate_cannot_have_meant_is_an_error(monkeypatch) -> None:
    frigate = FrigateClient(None)  # type: ignore[arg-type]

    async def request(*_args, **_kwargs):
        return Answer(404, ValueError("not json"))

    monkeypatch.setattr(frigate, "_request", request)
    with pytest.raises(FrigateError):
        await frigate.recognize_face(JPEG)
