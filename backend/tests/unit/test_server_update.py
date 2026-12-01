"""The server's own update check (system/server_update.py): which install
path this is, the one GitHub call (no identifiers, no redirects), the
versions compared, security releases spotted, the helper's folder, and what
"Install security fixes" may do by itself.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from homeframe import __version__
from homeframe.storage.json_store import JsonStore
from homeframe.system import server_update as su


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in (
        "SUPERVISOR_TOKEN",
        "HOMEFRAME_IMAGE",
        "HOMEFRAME_INSTALL",
        "HOMEFRAME_REPOSITORY",
        "HADASH_IMAGE",
        "HADASH_INSTALL",
        "HADASH_REPOSITORY",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOMEFRAME_UPDATES_DIR", str(tmp_path / "updates"))


def test_install_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    assert su.install_path() == "source"
    monkeypatch.setenv("HOMEFRAME_IMAGE", "ghcr.io/o/homeframe")
    assert su.install_path() == "docker"
    monkeypatch.setenv("HOMEFRAME_INSTALL", "demo")
    assert su.install_path() == "demo"
    monkeypatch.setenv("SUPERVISOR_TOKEN", "x")
    assert su.install_path() == "addon"


# The placeholder as the private source carries it, in pieces so that
# scripts/set-owner.sh (which fills it at publish time) leaves this file alone.
PLACEHOLDER = "REPLACE_" "OWNER/REPLACE_" "REPO"


def test_no_repository_before_publishing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(su, "REPOSITORY", PLACEHOLDER)
    assert su.repository() is None  # the placeholder is still in the source
    monkeypatch.setenv("HOMEFRAME_REPOSITORY", "Some-Org/homeframe")
    assert su.repository() == "Some-Org/homeframe"
    monkeypatch.setenv("HOMEFRAME_REPOSITORY", "evil/../x/y")
    assert su.repository() is None


@pytest.mark.parametrize(
    ("candidate", "current", "is_newer", "patch"),
    [
        ("0.4.1", "0.4.0", True, True),
        ("v0.4.1", "0.4.0", True, True),
        ("0.5.0", "0.4.9", True, False),
        ("1.0.0", "0.9.9", True, False),
        ("0.4.0", "0.4.0", False, False),
        ("0.3.9", "0.4.0", False, False),
        ("0.10.0", "0.9.0", True, False),
        ("0.4.1-rc.1", "0.4.0", False, False),
        ("garbage", "0.4.0", False, False),
    ],
)
def test_versions(candidate: str, current: str, is_newer: bool, patch: bool) -> None:
    assert su.newer(candidate, current) is is_newer
    assert su.patch_only(candidate, current) is patch


def test_a_release_with_a_security_section() -> None:
    body = {
        "tag_name": "v0.4.1",
        "body": "## Fixed\n- a\n\n### Security\n- b",
        "html_url": "https://github.com/o/r/releases/tag/v0.4.1",
    }
    found = su.parse_release(body)
    assert found and found["security"] is True and found["version"] == "0.4.1"
    assert (
        su.parse_release({**body, "body": "security is mentioned in passing"})["security"] is False
    )
    assert su.parse_release({**body, "prerelease": True}) is None
    assert su.parse_release({**body, "html_url": "javascript:alert(1)"})["url"] is None


def test_the_one_call_carries_nothing_about_the_house() -> None:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"tag_name": "v9.9.9", "body": "notes"})

    found = asyncio.run(su.fetch_latest("o/r", transport=httpx.MockTransport(answer)))
    assert found["version"] == "9.9.9"
    (request,) = seen
    assert str(request.url) == "https://api.github.com/repos/o/r/releases/latest"
    assert request.method == "GET" and not request.content
    assert request.headers["user-agent"] == "Homeframe-update-check"
    assert __version__ not in request.headers["user-agent"]
    assert "cookie" not in request.headers and "authorization" not in request.headers


def test_a_redirect_is_not_followed() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "https://elsewhere.test/"})

    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(su.fetch_latest("o/r", transport=httpx.MockTransport(answer)))


def _service(tmp_path: Path, fetch=None) -> su.ServerUpdates:
    return su.ServerUpdates(JsonStore(tmp_path / "store"), fetch=fetch)


def test_off_makes_no_call(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOMEFRAME_REPOSITORY", "o/r")
    calls: list[str] = []

    async def fetch(repo: str) -> dict:
        calls.append(repo)
        return {
            "version": "9.9.9",
            "notes": "",
            "security": False,
            "url": None,
            "published_at": None,
        }

    service = _service(tmp_path, fetch)
    service.set_settings(su.UpdateSettings(policy="off"))
    assert service.checks() is False
    asyncio.run(service.check())
    assert calls == []
    service.set_settings(su.UpdateSettings(policy="notify"))
    asyncio.run(service.check())
    assert calls == ["o/r"]
    assert service.available()["version"] == "9.9.9"


def test_the_add_on_never_asks_github(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOMEFRAME_REPOSITORY", "o/r")
    monkeypatch.setenv("SUPERVISOR_TOKEN", "x")
    assert _service(tmp_path).checks() is False


def test_a_failed_check_keeps_what_it_knew(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOMEFRAME_REPOSITORY", "o/r")
    answers = [
        {"version": "9.9.9", "notes": "", "security": False, "url": None, "published_at": None}
    ]

    async def fetch(repo: str) -> dict:
        if answers:
            return answers.pop()
        raise httpx.ConnectError("down")

    service = _service(tmp_path, fetch)
    asyncio.run(service.check())
    record = asyncio.run(service.check())
    assert record["ok"] is False and record["error"] == "GitHub could not be reached."
    assert service.available()["version"] == "9.9.9"


def _helper_alive(folder: Path, **fields) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "status.json").write_text(
        json.dumps({"heartbeat": time.time(), "state": "idle", **fields})
    )


def test_the_helper_is_there_only_while_it_beats(tmp_path: Path) -> None:
    folder = tmp_path / "updates"
    assert su.helper_status(folder) is None
    _helper_alive(folder)
    assert su.helper_status(folder)["state"] == "idle"
    (folder / "status.json").write_text(json.dumps({"heartbeat": time.time() - 600}))
    assert su.helper_status(folder) is None


def test_a_request_is_written_whole(tmp_path: Path) -> None:
    folder = tmp_path / "updates"
    folder.mkdir()
    rid = su.ask_helper("update", "0.4.1", folder)
    assert json.loads((folder / "request.json").read_text()) == {
        "id": rid,
        "action": "update",
        "version": "0.4.1",
    }
    assert [p.name for p in folder.iterdir()] == ["request.json"]


def _security_service(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version: str, security: bool
):
    monkeypatch.setenv("HOMEFRAME_REPOSITORY", "o/r")
    monkeypatch.setenv("HOMEFRAME_IMAGE", "ghcr.io/o/homeframe")
    monkeypatch.setattr(su, "__version__", "0.4.0")

    async def fetch(repo: str) -> dict:
        return {
            "version": version,
            "notes": "",
            "security": security,
            "url": None,
            "published_at": None,
        }

    service = _service(tmp_path, fetch)
    service.set_settings(su.UpdateSettings(policy="security"))
    asyncio.run(service.check())
    audit = SimpleNamespace(entries=[])
    audit.record = lambda **kw: audit.entries.append(kw)
    return service, SimpleNamespace(audit=audit)


def test_security_fixes_install_by_themselves_only_as_chosen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "updates"
    service, ctx = _security_service(tmp_path, monkeypatch, "0.4.1", True)
    assert service.auto_install(ctx) is None  # no helper: only announced
    _helper_alive(folder)
    assert service.auto_install(ctx)
    assert json.loads((folder / "request.json").read_text())["version"] == "0.4.1"
    assert ctx.audit.entries[0]["action"] == "server.auto_update"


@pytest.mark.parametrize(("version", "security"), [("0.4.1", False), ("0.5.0", True)])
def test_anything_else_waits_for_the_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version: str, security: bool
) -> None:
    folder = tmp_path / "updates"
    service, ctx = _security_service(tmp_path, monkeypatch, version, security)
    _helper_alive(folder)
    assert service.auto_install(ctx) is None
    assert not (folder / "request.json").exists()


def test_a_failed_security_install_is_not_retried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "updates"
    service, ctx = _security_service(tmp_path, monkeypatch, "0.4.1", True)
    _helper_alive(folder, state="failed", version="0.4.1")
    assert service.auto_install(ctx) is None
    service.set_settings(su.UpdateSettings(policy="notify"))
    _helper_alive(folder)
    assert service.auto_install(ctx) is None


def test_the_add_on_reads_the_supervisor(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SUPERVISOR_TOKEN", "tok")

    def answer(request: httpx.Request) -> httpx.Response:
        assert request.url == "http://supervisor/addons/self/info"
        assert request.headers["authorization"] == "Bearer tok"
        return httpx.Response(
            200,
            json={
                "data": {
                    "slug": "abc123_homeframe",
                    "version": "0.4.0",
                    "version_latest": "0.4.1",
                    "update_available": True,
                    "auto_update": False,
                }
            },
        )

    info = asyncio.run(su.addon_info(transport=httpx.MockTransport(answer)))
    assert info["update_available"] is True and info["latest"] == "0.4.1"
    assert (
        info["link"]
        == "https://my.home-assistant.io/redirect/supervisor_addon/?addon=abc123_homeframe"
    )


@pytest.mark.parametrize("owner", ["homeframe", "Some-Org"])
def test_set_owner_fills_only_the_repository(
    owner: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The module as scripts/set-owner.sh leaves it at publish time: the filled
    repository is the one checked, even when the owner's name is a word the
    module uses elsewhere (the public repository is homeframe/homeframe)."""
    source = Path(su.__file__).read_text(encoding="utf-8")
    if PLACEHOLDER not in source:
        pytest.skip("published tree: set-owner has already run")
    filled = tmp_path / "server_update_published.py"
    filled.write_text(
        source.replace("REPLACE_" "OWNER", owner).replace("REPLACE_" "REPO", "homeframe"),
        encoding="utf-8",
    )
    spec = importlib.util.spec_from_file_location("server_update_published", filled)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    assert module.REPOSITORY == f"{owner}/homeframe"
    assert module.repository() == f"{owner}/homeframe"
