from __future__ import annotations

import os

# The loop watchdog exits the process on a stall; a test run is not a
# production loop, and a slow CI box or a debugger pause must not end it.
os.environ.setdefault("HOMEFRAME_LOOP_WATCHDOG", "0")

import copy as _copy
import errno
import ipaddress
import socket
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi import routing as _fastapi_routing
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


# --- cheap password hashing and no disk flushes, in tests only -----------------
# After the routes (below), half of what was left of an integration test's setup was two
# things (runner profile, 2026-12-09): one Argon2 hash at production strength
# for the admin every test creates (64 MiB and three passes: 140 ms beside
# three other workers), and 41 fsyncs for the records a first start writes
# (another 140 ms). Neither is what any test is about.
#
# Hashing stays real Argon2id through the same functions, with the smallest
# parameters the library takes. Production's hasher is untouched code
# (auth/passwords.py builds it from the library's defaults); it is kept here
# and tests/unit/test_password_hasher_defaults.py holds it to them.
#
# fsync makes a write survive a power cut, which no test can observe: the
# write, the rename over the old file and every read behave the same. A test
# that wants to see the flush patches os.fsync itself, over this.
from homeframe.auth import passwords as _passwords  # noqa: E402

if getattr(_passwords, "_tests_production_hasher", None) is None:
    from argon2 import PasswordHasher as _PasswordHasher

    _passwords._tests_production_hasher = _passwords._hasher  # type: ignore[attr-defined]
    _passwords._hasher = _PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)
if getattr(os, "_tests_real_fsync", None) is None:
    os._tests_real_fsync = os.fsync  # type: ignore[attr-defined]
    os.fsync = lambda fd: None  # type: ignore[assignment]


# --- where the time went -------------------------------------------------------
# pytest's --durations names the slowest tests; it cannot say what the suite
# spends on fixtures against the tests themselves. One line at the end of every
# run does: setup, call and teardown, summed over the workers.
_PHASES = {"setup": 0.0, "call": 0.0, "teardown": 0.0}


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    if report.when in _PHASES:
        _PHASES[report.when] += report.duration


def pytest_terminal_summary(terminalreporter: Any, config: pytest.Config) -> None:
    if hasattr(config, "workerinput") or not any(_PHASES.values()):
        return
    terminalreporter.write_line(
        "time in tests, summed over the workers: "
        + ", ".join(f"{name} {seconds:.0f} s" for name, seconds in _PHASES.items())
    )


# --- each route's request state is built once per worker ----------------------
# FastAPI builds a route's request state (its dependency tree and the pydantic
# validators for every parameter and body) the first time a request reaches the
# router that holds it, and keeps it on the app. Production pays that once. A
# test suite pays it for every app: measured on the runner 2026-12-09, a fresh
# app's first two requests spent 1.35 s of 1.6 s building 709 routes, and that
# was the 2 to 4 s of `setup` in front of every integration test under load.
#
# What is built depends only on the route (a module-level object, the same one
# in every app) and on how its router was included (prefix, tags,
# dependencies and so on). So it is kept per (route, how it was included) and
# each app gets its own shallow copy carrying its own
# `dependency_overrides_provider`: the one field that names the app. Nothing
# in the copy holds a store, a session, a context or any other state of an
# app; FastAPI reads these objects at request time and never writes them.
# A route or an include that is not the same as last time is built by FastAPI
# as before. tests/unit/test_shared_route_state.py holds this to FastAPI's own
# answer, route by route.
_ROUTES = getattr(_fastapi_routing, "_tests_shared_route_state", None)
if _ROUTES is None:
    _ROUTES = {"built": {}, "hits": 0, "misses": 0, "installed": False,
               "fastapi": getattr(_fastapi_routing._EffectiveRouteContext, "from_api_route", None)
               if hasattr(_fastapi_routing, "_EffectiveRouteContext") else None}
    _fastapi_routing._tests_shared_route_state = _ROUTES  # type: ignore[attr-defined]
    # Routes made per app (none today) would pile up here; past this, start over.
    _ROUTES_KEPT = 20_000

    def _included_how(include_context: Any) -> tuple[Any, ...]:
        """Everything FastAPI reads from an include to build a route, but the app."""
        c = include_context
        return (c.included_router, c.prefix, tuple(c.tags), tuple(c.dependencies),
                c.default_response_class, c.responses, tuple(c.callbacks), c.deprecated,
                c.include_in_schema, c.generate_unique_id_function, c.strict_content_type)

    def _shared_from_api_route(cls, *, original_route, include_context):
        built = _ROUTES["built"]
        how = _included_how(include_context)
        for route, seen_how, template in built.get(id(original_route), ()):
            if route is original_route and seen_how == how:
                _ROUTES["hits"] += 1
                context = _copy.copy(template)
                context.dependency_overrides_provider = (
                    include_context.dependency_overrides_provider)
                return context
        _ROUTES["misses"] += 1
        context = _ROUTES["fastapi"].__func__(
            cls, original_route=original_route, include_context=include_context)
        if len(built) >= _ROUTES_KEPT:
            built.clear()
        # The route itself is kept beside its id, so the id cannot be reused.
        built.setdefault(id(original_route), []).append((original_route, how, context))
        return context

    if _ROUTES["fastapi"] is not None:
        _fastapi_routing._EffectiveRouteContext.from_api_route = classmethod(  # type: ignore[method-assign]
            _shared_from_api_route)
        _ROUTES["installed"] = True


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
    resulting cross-loop error is an artifact of the test setup, not a bug in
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


@pytest.fixture
def midday_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every screen scheduler reads local time 12:00, whatever the real clock says.

    For tests that want a night window to hold "always" (`ALWAYS_NIGHT`): no
    window value covers all 24 hours (`is_night` is `start <= now < end`), so
    the clock is pinned inside it instead. A scheduler's clock is read, never
    set, so a property that ignores assignment pins the ones tests build too.
    """
    from datetime import UTC, datetime

    from homeframe.rules.screen import ScreenScheduler

    noon = datetime(2026, 6, 15, 12, 0, tzinfo=UTC)
    monkeypatch.setattr(
        ScreenScheduler, "_clock", property(lambda self: (lambda: noon), lambda self, value: None),
        raising=False,
    )
