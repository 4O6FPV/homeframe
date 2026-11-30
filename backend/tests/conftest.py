from __future__ import annotations

import os

# The loop watchdog exits the process on a stall; a test run is not a
# production loop, and a slow CI box or a debugger pause must not end it.
os.environ.setdefault("HOMEFRAME_LOOP_WATCHDOG", "0")

import errno
import ipaddress
import socket
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from homeframe.app import create_app
from homeframe.auth.csrf import CSRF_HEADER_NAME
from homeframe.core.logging import configure_logging
from homeframe.core.settings import Settings

# --- no test leaves this machine ---------------------------------------------
# Every service a test talks to is a double on loopback (tests/doubles). A
# connect anywhere else is a test reaching a real network: from the house's
# server that is the house (2026-11-30: a tablet test port-scanned a made-up
# address, 31,000 connects, each waiting out its timeout). It is refused here,
# at once, on every host, and the test that tried fails, naming the address.
#
# The guard lives on the socket module, installed once: this conftest is also
# imported as `tests.conftest` by test files that borrow its helpers, and a
# second copy would wrap the first and keep its own list.
_GUARD = getattr(socket, "_tests_stay_on_this_machine", None)
if _GUARD is None:
    _GUARD = {"seen": [], "connect": socket.socket.connect, "connect_ex": socket.socket.connect_ex}
    socket._tests_stay_on_this_machine = _GUARD  # type: ignore[attr-defined]

    def _stays_here(address: object) -> bool:
        if not isinstance(address, tuple):  # AF_UNIX: a path on this machine
            return True
        host = str(address[0]).split("%", 1)[0]
        if host in ("localhost", ""):
            return True
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            return False  # a name: resolving and reaching it would leave the box
        return ip.is_loopback or ip.is_unspecified

    def _guarded_connect(self, address):
        if not _stays_here(address):
            _GUARD["seen"].append(repr(address))
            raise OSError(errno.ENETUNREACH, f"tests do not leave this machine ({address!r})")
        return _GUARD["connect"](self, address)

    def _guarded_connect_ex(self, address):
        if not _stays_here(address):
            _GUARD["seen"].append(repr(address))
            return errno.ENETUNREACH
        return _GUARD["connect_ex"](self, address)

    socket.socket.connect = _guarded_connect  # type: ignore[method-assign]
    socket.socket.connect_ex = _guarded_connect_ex  # type: ignore[method-assign]
_left_the_box: list[str] = _GUARD["seen"]


@pytest.fixture(autouse=True)
def _no_connection_leaves_the_box() -> Iterator[None]:
    _left_the_box.clear()
    yield
    if _left_the_box:
        seen = sorted(set(_left_the_box))
        _left_the_box.clear()
        pytest.fail(f"the test tried to reach {len(seen)} address(es) off this machine: "
                    + ", ".join(seen[:5]))


ADMIN_USER = "admin"
ADMIN_PASSWORD = "a-sufficiently-long-password"


@pytest.fixture(autouse=True)
def _tv_store_in_tmp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test's TV store lives in its own tmp dir. The store keeps its folder in a
    module global (tv/store.py), so a test that used it without starting the app fell
    back to the production default /data/tv, or to an earlier test's folder; as root in
    a container that went unnoticed (2026-11-01, CI as the invoking user). A test or app
    that configures its own folder, or sets HOMEFRAME_TV_DATA, still wins."""
    from homeframe.tv import store

    monkeypatch.setattr(store, "_configured", str(tmp_path / "tv"))


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    s = Settings(data_dir=tmp_path)
    configure_logging(s)
    return s


@pytest.fixture
def app(settings: Settings) -> FastAPI:
    return create_app(settings)


class AdminClient:
    """A logged-in admin TestClient that attaches the CSRF header for you.

    Every mutating admin call needs the double-submit header (FR-SEC-1);
    threading it through by hand in each test buries the thing the test is
    actually about. Tests that care about CSRF *itself* use a raw TestClient.
    """

    def __init__(self, client: TestClient, csrf_token: str) -> None:
        self.raw = client
        self.csrf_token = csrf_token

    def _headers(self, extra: dict[str, str] | None) -> dict[str, str]:
        return {CSRF_HEADER_NAME: self.csrf_token, **(extra or {})}

    def get(self, url: str, **kwargs: Any):
        return self.raw.get(url, **kwargs)

    def post(self, url: str, *, headers: dict[str, str] | None = None, **kwargs: Any):
        return self.raw.post(url, headers=self._headers(headers), **kwargs)

    def put(self, url: str, *, headers: dict[str, str] | None = None, **kwargs: Any):
        return self.raw.put(url, headers=self._headers(headers), **kwargs)

    def patch(self, url: str, *, headers: dict[str, str] | None = None, **kwargs: Any):
        return self.raw.patch(url, headers=self._headers(headers), **kwargs)

    def delete(self, url: str, *, headers: dict[str, str] | None = None, **kwargs: Any):
        return self.raw.delete(url, headers=self._headers(headers), **kwargs)


@contextmanager
def without_session(client: AdminClient) -> Iterator[TestClient]:
    """Make requests over the *same* client with the admin session removed.

    Opening a second `TestClient` on the same app runs a second lifespan, which
    starts the HA client on one event loop and stops it on another — the
    resulting cross-loop error is an artefact of the test setup, not a bug in
    the code under test. Reusing one client and dropping its cookies tests the
    same thing without inventing that problem.
    """
    saved = dict(client.raw.cookies)
    client.raw.cookies.clear()
    try:
        yield client.raw
    finally:
        client.raw.cookies.clear()
        for name, value in saved.items():
            client.raw.cookies.set(name, value)


@pytest.fixture
def admin_client(app: FastAPI) -> Iterator[AdminClient]:
    with TestClient(app) as client:
        response = client.post(
            "/api/setup/admin",
            json={
                "username": ADMIN_USER,
                "display_name": "Admin",
                "password": ADMIN_PASSWORD,
            },
        )
        assert response.status_code == 201, response.text
        yield AdminClient(client, response.json()["csrf_token"])
