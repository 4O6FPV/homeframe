"""The update centre and Report a problem (api/updates.py,
api/problem_report.py, system/crashes.py), through the app: admin only, the
centre lists the server and every TV and tablet app, installs and rollbacks
go only through a live helper, a report hides the house's names and
addresses, and a tablet crash lands in Activity and the report. Made-up
names throughout.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from homeframe.system import recent_errors
from homeframe.system import server_update as su
from tests.conftest import without_session


@pytest.fixture(autouse=True)
def _docker_install(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    folder = tmp_path / "updates"
    folder.mkdir()
    monkeypatch.setenv("HOMEFRAME_UPDATES_DIR", str(folder))
    monkeypatch.setenv("HOMEFRAME_IMAGE", "ghcr.io/some-org/homeframe")
    monkeypatch.setenv("HOMEFRAME_REPOSITORY", "Some-Org/homeframe")
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    monkeypatch.delenv("HOMEFRAME_CRASH_REPORT_DSN", raising=False)
    monkeypatch.setattr(su, "__version__", "0.4.0")
    return folder


def _newer(monkeypatch: pytest.MonkeyPatch, version: str = "0.4.1") -> list[str]:
    calls: list[str] = []

    async def fetch(repo: str, **_: object) -> dict:
        calls.append(repo)
        return {
            "version": version,
            "notes": "### Security\n- fixed",
            "security": True,
            "url": None,
            "published_at": None,
        }

    monkeypatch.setattr(su, "fetch_latest", fetch)
    return calls


def _helper(folder: Path, **fields: object) -> None:
    (folder / "status.json").write_text(
        json.dumps({"heartbeat": time.time(), "state": "idle", **fields})
    )


def test_admin_only(admin_client) -> None:
    with without_session(admin_client) as anon:
        assert anon.get("/api/updates").status_code == 401
        assert anon.post("/api/problem-report", json={}).status_code in (401, 403)


def test_check_then_commands_without_the_helper(admin_client, monkeypatch, _docker_install) -> None:
    calls = _newer(monkeypatch)
    body = admin_client.post("/api/updates/check").json()
    assert calls == ["Some-Org/homeframe"]
    server = body["server"]
    assert server["install"] == "docker" and server["latest"]["version"] == "0.4.1"
    assert server["helper"] is None
    assert any("ghcr.io/some-org/homeframe:0.4.1" in line for line in server["commands"]["update"])
    assert any("cosign verify" in line for line in server["commands"]["verify"])
    refused = admin_client.post("/api/updates/install", json={"version": "0.4.1"})
    assert refused.status_code == 409
    assert not (_docker_install / "request.json").exists()


def test_install_and_roll_back_through_the_helper(
    admin_client, monkeypatch, _docker_install
) -> None:
    _newer(monkeypatch)
    admin_client.post("/api/updates/check")
    _helper(_docker_install)
    wrong = admin_client.post("/api/updates/install", json={"version": "0.3.0"})
    assert wrong.status_code == 409
    done = admin_client.post("/api/updates/install", json={"version": "0.4.1"})
    assert done.status_code == 200, done.text
    asked = json.loads((_docker_install / "request.json").read_text())
    assert asked == {"id": done.json()["request"], "action": "update", "version": "0.4.1"}

    assert admin_client.post("/api/updates/rollback").status_code == 409  # nothing to go back to
    _helper(_docker_install, can_roll_back=True, previous={"image": "x", "version": "0.3.9"})
    assert admin_client.post("/api/updates/rollback").status_code == 200
    assert json.loads((_docker_install / "request.json").read_text())["action"] == "rollback"
    _helper(_docker_install, state="working")
    assert admin_client.post("/api/updates/rollback").status_code == 409
    sentences = [i["sentence"] for i in admin_client.get("/api/activity").json()["items"]]
    assert "Admin asked the updater to install Homeframe 0.4.1." in sentences
    assert "Admin asked the updater to go back to the version before." in sentences


def test_off_means_no_check(admin_client, monkeypatch) -> None:
    calls = _newer(monkeypatch)
    body = admin_client.put("/api/updates/settings", json={"policy": "off"}).json()
    assert body["server"]["policy"] == "off" and body["server"]["checks"] is False
    assert admin_client.post("/api/updates/check").status_code == 409
    assert calls == []
    assert admin_client.put("/api/updates/settings", json={"policy": "always"}).status_code == 422


def test_the_centre_lists_tablets_with_their_app(admin_client) -> None:
    admin_client.post("/api/panels", json={"id": "hallway", "name": "Hallway Tablet"})
    token = admin_client.post("/api/panels/hallway/token").json()["token"]
    with without_session(admin_client) as anon:
        anon.post(
            "/api/agent/report",
            json={"platform": "android", "agent_version": "0.3.0"},
            headers={"X-Panel-Token": token},
        )
    body = admin_client.get("/api/updates").json()
    (tablet,) = body["tablets"]
    assert (
        tablet["name"] == "Hallway Tablet"
        and tablet["version"] == "0.3.0"
        and tablet["behind"] is True
    )


def test_a_tablet_crash_is_kept_and_said(admin_client) -> None:
    admin_client.post("/api/panels", json={"id": "hallway", "name": "Hallway Tablet"})
    token = admin_client.post("/api/panels/hallway/token").json()["token"]
    report = {"platform": "android", "agent_version": "0.4.0"}
    with without_session(admin_client) as anon:
        # First heard: a baseline, not a crash.
        anon.post(
            "/api/agent/report", json={**report, "crashes": 2}, headers={"X-Panel-Token": token}
        )
        anon.post(
            "/api/agent/report",
            json={
                **report,
                "crashes": 3,
                "last_crash": "java.lang.IllegalStateException: Hallway Tablet lost 192.168.4.20\n"
                + "x" * 9000,
            },
            headers={"X-Panel-Token": token},
        )
        anon.post(
            "/api/agent/report", json={**report, "crashes": 3}, headers={"X-Panel-Token": token}
        )
    sentences = [i["sentence"] for i in admin_client.get("/api/activity").json()["items"]]
    assert sentences.count("The tablet app on “Hallway Tablet” crashed.") == 1

    made = admin_client.post(
        "/api/problem-report", json={"what": "Hallway Tablet keeps restarting"}
    ).json()
    text = made["file_text"]
    assert "Hallway" not in text and "192.168.4.20" not in text and "hallway" not in text
    crash = made["report"]["crashes"][0]
    assert crash["kind"] == "tablet" and crash["device"].startswith("screen-")
    assert "IllegalStateException" in crash["detail"]
    assert made["report"]["redacted"]["name"] >= 1


def test_a_report_hides_the_house(admin_client) -> None:
    admin_client.post("/api/panels", json={"id": "kitchen", "name": "Kitchen Wall"})
    admin_client.put(
        "/api/problem-report/settings",
        json={"extra_words": ["Elm Street"], "send_crash_summaries": False},
    )
    recent_errors.clear()
    from homeframe.core.logging import get_logger

    get_logger("test").error(
        "ha_unreachable",
        url="http://192.0.2.14:8123",
        where="Elm Street",
        entity="light.kitchen_ceiling",
        token="abc",
    )
    made = admin_client.post("/api/problem-report", json={"what": "Kitchen Wall went blank"})
    assert made.status_code == 200, made.text
    body = made.json()
    text = body["file_text"]
    for leaked in ("Kitchen Wall", "192.0.2.14", "Elm Street", "kitchen_ceiling", 'abc"'):
        assert leaked not in text, leaked
    assert json.loads(text) == body["report"]
    assert "ha_unreachable" in text
    assert body["report"]["about"]["install"] == "docker"
    assert body["file_name"].startswith("homeframe-report-") and body["file_name"].endswith(".json")
    url = body["issue_url"]
    assert url.startswith("https://github.com/Some-Org/homeframe/issues/new?title=")
    assert len(url) <= 7600
    assert "Kitchen" not in body["issue_title"] and "Kitchen" not in body["issue_body"]


def test_crash_summaries_need_somewhere_to_go(admin_client, monkeypatch) -> None:
    body = admin_client.get("/api/problem-report/settings").json()
    assert body == {
        "extra_words": [],
        "send_crash_summaries": False,
        "crash_summaries_available": False,
    }
    refused = admin_client.put("/api/problem-report/settings", json={"send_crash_summaries": True})
    assert refused.status_code == 409
    monkeypatch.setenv("HOMEFRAME_CRASH_REPORT_DSN", "https://key@sentry.example/42")
    on = admin_client.put(
        "/api/problem-report/settings", json={"send_crash_summaries": True}
    ).json()
    assert on["send_crash_summaries"] is True and on["crash_summaries_available"] is True
