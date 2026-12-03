"""A port another program holds (#79): as the Home Assistant app the server moves
to a free one and says which; anywhere else it stops with one clear line
(homeframe/listen.py)."""

from __future__ import annotations

import errno
import json
import socket
from types import SimpleNamespace
from typing import Any

import pytest

from homeframe import addon, listen


class FakeSocket:
    def __init__(self, port: int) -> None:
        self.port = port
        self.closed = False

    def getsockname(self) -> tuple[str, int]:
        return ("0.0.0.0", self.port)  # noqa: S104 - a fake

    def close(self) -> None:
        self.closed = True


def binder(taken: set[int], opened: list[FakeSocket] | None = None, any_free: int = 40123):
    def bind(host: str, port: int) -> Any:
        if port in taken:
            raise OSError(errno.EADDRINUSE, "Address already in use")
        sock = FakeSocket(port or any_free)
        if opened is not None:
            opened.append(sock)
        return sock
    return bind


def settings(tmp_path, port: int = 8095, tv_port: int = 8520, ingress_port: int = 0):
    return SimpleNamespace(host="0.0.0.0", port=port, tv_port=tv_port,  # noqa: S104
                           ingress_port=ingress_port, data_dir=tmp_path)


@pytest.fixture(autouse=True)
def _no_moves_left_behind():
    yield
    listen.moved.clear()


def test_a_free_port_changes_nothing(tmp_path) -> None:
    s = settings(tmp_path)
    sockets = listen.open_listeners(s, as_addon=True, bind=binder(set()))
    assert (s.port, s.tv_port) == (8095, 8520)
    assert {name: sock.port for name, sock in sockets.items()} == {"web": 8095, "tv": 8520}
    assert listen.moved == {} and listen.notices() == []
    assert not (tmp_path / listen.PORTS_FILE).exists(), "nothing written"


def test_a_taken_web_port_moves_is_remembered_and_said(tmp_path) -> None:
    s = settings(tmp_path)
    sockets = listen.open_listeners(s, as_addon=True, bind=binder({8095}))
    first = listen.WEB_NEARBY[0]
    assert s.port == first and sockets["web"].port == first
    assert s.tv_port == 8520
    kept = json.loads((tmp_path / listen.PORTS_FILE).read_text())
    assert kept["web"] == {"wanted": 8095, "port": first}
    [notice] = listen.notices()
    assert notice["listener"] == "web" and (notice["wanted"], notice["port"]) == (8095, first)
    assert notice["title"] == f"Port 8095 was in use, so screens use {first}"
    assert "Configuration → Network" in notice["detail"]


def test_the_remembered_port_wins_over_the_list(tmp_path) -> None:
    (tmp_path / listen.PORTS_FILE).write_text(json.dumps({"web": {"wanted": 8095, "port": 8547}}))
    s = settings(tmp_path, tv_port=0)
    listen.open_listeners(s, as_addon=True, bind=binder({8095}))
    assert s.port == 8547


def test_a_remembered_port_for_another_setting_is_ignored(tmp_path) -> None:
    (tmp_path / listen.PORTS_FILE).write_text(json.dumps({"web": {"wanted": 9000, "port": 8547}}))
    s = settings(tmp_path, tv_port=0)
    listen.open_listeners(s, as_addon=True, bind=binder({8095}))
    assert s.port == listen.WEB_NEARBY[0]


def test_with_the_whole_list_taken_any_free_port_is_used(tmp_path) -> None:
    s = settings(tmp_path, tv_port=0)
    listen.open_listeners(s, as_addon=True,
                          bind=binder({8095, *listen.WEB_NEARBY}, any_free=40999))
    assert s.port == 40999
    assert json.loads((tmp_path / listen.PORTS_FILE).read_text())["web"]["port"] == 40999


def test_a_taken_tv_port_moves_and_the_tvs_saved_address_follows(tmp_path) -> None:
    s = settings(tmp_path)
    listen.open_listeners(s, as_addon=True, bind=binder({8520}))
    assert (s.port, s.tv_port) == (8095, listen.TV_NEARBY[0])
    assert [n["listener"] for n in listen.notices()] == ["tv"]
    moved_to = listen.TV_NEARBY[0]
    assert listen.follow_tv_move("http://192.0.2.5:8520") == f"http://192.0.2.5:{moved_to}"
    assert listen.follow_tv_move("http://192.0.2.5:9000") == "http://192.0.2.5:9000"
    assert listen.follow_tv_move("") == ""


def test_a_busy_ingress_port_leaves_the_rest_serving(tmp_path) -> None:
    s = settings(tmp_path, ingress_port=63000)
    sockets = listen.open_listeners(s, as_addon=True, bind=binder({63000}))
    assert set(sockets) == {"web", "tv"} and s.ingress_port == 0
    assert [n["listener"] for n in listen.notices()] == ["ingress"]


def test_the_chosen_port_is_what_home_assistant_and_the_network_are_told(
    tmp_path, monkeypatch
) -> None:
    from tests.unit.test_addon_discovery import Secrets, Tokens, supervisor

    monkeypatch.setenv("SUPERVISOR_TOKEN", "test-token")
    monkeypatch.setenv("HOMEFRAME_ANNOUNCE_PORT", "")
    monkeypatch.setenv("HOMEFRAME_ANNOUNCE_TV_PORT", "")
    s = settings(tmp_path)
    listen.open_listeners(s, as_addon=True, bind=binder({8095, 8520}))
    addon.publish(s, port_file=tmp_path / "port")
    import os

    assert os.environ["HOMEFRAME_ANNOUNCE_PORT"] == str(listen.WEB_NEARBY[0])
    assert os.environ["HOMEFRAME_ANNOUNCE_TV_PORT"] == str(listen.TV_NEARBY[0])
    assert (tmp_path / "port").read_text() == str(listen.WEB_NEARBY[0])

    calls: list = []
    assert addon.offer_integration(Secrets(), Tokens(), s.port, call=supervisor(calls))
    [(_, _, body)] = [c for c in calls if c[0] == "POST"]
    assert body["config"]["port"] == listen.WEB_NEARBY[0]


def test_outside_the_addon_a_busy_port_names_the_setting(tmp_path) -> None:
    opened: list[FakeSocket] = []
    s = settings(tmp_path)
    with pytest.raises(listen.PortInUse) as raised:
        listen.open_listeners(s, as_addon=False, bind=binder({8095}, opened))
    assert raised.value.setting == "HOMEFRAME_PORT"
    assert "Port 8095 is already in use" in raised.value.hint
    assert s.port == 8095

    # The TV port the same way, and the web socket it had opened is closed.
    with pytest.raises(listen.PortInUse) as raised:
        listen.open_listeners(s, as_addon=False, bind=binder({8520}, opened))
    assert raised.value.setting == "HOMEFRAME_TV_PORT"
    assert opened and all(sock.closed for sock in opened)


def test_outside_the_addon_a_really_busy_port_is_explained(tmp_path) -> None:
    holder = socket.socket()
    holder.bind(("127.0.0.1", 0))
    holder.listen(1)
    port = holder.getsockname()[1]
    try:
        with pytest.raises(listen.PortInUse):
            listen.bind_or_explain("127.0.0.1", port, "HOMEFRAME_PORT")
        # And as the add-on, the real thing moves.
        sock, chosen = listen.bind_or_move("127.0.0.1", port, "web", (), tmp_path / "p.json")
        sock.close()
        assert chosen != port
    finally:
        holder.close()


def test_main_stops_with_one_line_on_a_busy_port(tmp_path, monkeypatch, capsys) -> None:
    from homeframe import __main__ as entry

    def busy(_settings, *, as_addon):
        raise listen.PortInUse(8080, "HOMEFRAME_PORT")

    from homeframe.core.settings import Settings

    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    monkeypatch.setattr(entry, "get_settings", lambda: Settings(data_dir=tmp_path))
    monkeypatch.setattr(entry.listen, "open_listeners", busy)
    monkeypatch.setattr(entry.uvicorn, "Server", lambda *_a, **_k: pytest.fail("no server"))
    with pytest.raises(SystemExit) as stopped:
        entry.main()
    assert stopped.value.code == 1
    out = capsys.readouterr().out
    lines = [line for line in out.splitlines() if "port_in_use" in line]
    assert len(lines) == 1 and "HOMEFRAME_PORT" in lines[0]
    assert "Traceback" not in out


def test_no_deprecated_starlette_status_names() -> None:
    """Every HTTP_* status name the server uses exists and is not deprecated."""
    import re
    import warnings
    from pathlib import Path

    import starlette.status

    import homeframe

    names = set()
    for path in Path(homeframe.__file__).parent.rglob("*.py"):
        names.update(re.findall(r"\bstatus\.(HTTP_\d{3}_[A-Z_]+)", path.read_text()))
    assert names
    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)
        for name in sorted(names):
            getattr(starlette.status, name)


def test_the_app_imports_and_builds_without_deprecation_warnings(tmp_path) -> None:
    import os
    import subprocess
    import sys

    env = {**os.environ, "HOMEFRAME_DATA_DIR": str(tmp_path)}
    done = subprocess.run(  # noqa: S603 - our own interpreter and code
        [sys.executable, "-W", "error::DeprecationWarning", "-c",
         "from homeframe.app import create_app; create_app()"],
        env=env, capture_output=True, text=True, timeout=120, check=False,
    )
    assert done.returncode == 0, done.stderr[-3000:]
