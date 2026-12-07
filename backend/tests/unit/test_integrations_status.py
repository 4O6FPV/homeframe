"""Each integration's `integration_status()` from the state its service keeps,
and its Test (integrations/, docs/INTEGRATIONS.md)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from homeframe.core.dependency_status import StatusBoard
from homeframe.ha.client import ConnectionState
from homeframe.integrations import ALL, BY_ID
from homeframe.integrations.model import Memory, clean, host_of, problem_of
from homeframe.seasons.plex import PlexError

# Made up, to prove a key never leaves the server.
KEY = "imm1ch-api-key-0123456789abcdefABCDEF"  # gitleaks:allow


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


# --- the words -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("error", "code", "expected"),
    [
        ("Immich refused the API key", "", "refused"),
        ("Mealie rejected the API token", "", "refused"),
        ("Frigate is not answering: Could not reach Frigate: [Errno 111] Connection refused", "",
         "no_answer"),
        ("Could not reach Immich (ConnectTimeout)", "", "no_answer"),
        ("Music Assistant took too long to answer", "", "timeout"),
        ("Plex answered 500", "", "error"),
        ("anything", "invalid_token", "refused"),
        ("anything", "signed_out", "signed_out"),
        ("anything", "unreachable", "no_answer"),
        ("The calendar sent something odd", "", "other"),
    ],
)
def test_a_services_error_becomes_a_problem_code(error, code, expected):
    assert problem_of(error, code).code == expected


def test_words_shown_carry_no_key_no_path_and_no_login():
    said = clean(f"GET http://alex:pw@immich.example.com:2283/api/x?key={KEY} failed with {KEY}",
                 (KEY,))
    assert KEY not in said and "pw" not in said and "/api" not in said
    assert said == "GET immich.example.com:2283 failed with …"
    assert host_of("http://alex:pw@192.0.2.10:32400/library?X-Plex-Token=t") == "192.0.2.10:32400"
    assert host_of("") == "" and host_of("not a url at all") == ""


def test_since_is_never_invented():
    clock = Clock()
    memory = Memory(clock)
    assert memory.since("x", "ok") is None  # already so: when it began is not known
    clock.now = 2000.0
    assert memory.since("x", "ok") is None
    assert memory.since("x", "problem") == 2000.0
    clock.now = 3000.0
    assert memory.since("x", "problem") == 2000.0


# --- the services ------------------------------------------------------------------


def house(**over) -> SimpleNamespace:
    """A server with nothing set up; each test sets up what it is about."""
    board = StatusBoard()
    ha = SimpleNamespace(
        is_connected=False,
        info=lambda: SimpleNamespace(connected=False, state=ConnectionState.DISCONNECTED,
                                     ha_version=None, last_error=None, since=None),
    )
    base = SimpleNamespace(
        status=board,
        ha=ha,
        ha_config=SimpleNamespace(is_configured=False, get=lambda: None, get_token=lambda: None),
        mqtt_config=SimpleNamespace(is_configured=False, get=lambda: None),
        mqtt=SimpleNamespace(connected=False, since=None, connect_error=None),
        frigate_config=SimpleNamespace(get=lambda: None),
        overseerr_config=SimpleNamespace(is_configured=False, get=lambda: None),
        immich_config=SimpleNamespace(to_public=lambda: {"configured": False, "verified": False},
                                      url=lambda: "", api_key=lambda: ""),
        music_config=SimpleNamespace(is_configured=False, get=lambda: None, get_token=lambda: None),
        mealie_config=SimpleNamespace(is_configured=False, to_public=lambda: {},
                                      get_token=lambda: None),
        seasons=SimpleNamespace(store=SimpleNamespace(plex_public=lambda: {"configured": False},
                                                      plex_url=lambda: "", plex_token=lambda: ""),
                                scanned_at=0.0, error=""),
        local=None,
    )
    for key, value in over.items():
        setattr(base, key, value)
    return base


def test_nothing_set_up_is_off_everywhere_and_never_raises():
    ctx, memory = house(), Memory()
    for integration in ALL:
        assert integration.integration_status(ctx, memory).state == "off", integration.id


def immich_house(verified: bool = True) -> SimpleNamespace:
    return house(immich_config=SimpleNamespace(
        to_public=lambda: {"configured": True, "verified": verified},
        url=lambda: "http://immich.example.com:2283",
        api_key=lambda: KEY,
        save=lambda *a, **k: None,
    ))


def test_immich_from_the_re_probes_board_with_its_since():
    ctx, memory = immich_house(), Memory()
    ctx.status.report("immich", "degraded", "Immich refused the API key")
    status = BY_ID["immich"].integration_status(ctx, memory)
    assert status.state == "problem" and status.problem.code == "refused"
    assert status.since == ctx.status.pushed("immich").since
    assert status.host == "immich.example.com:2283"


def test_immich_before_the_first_re_probe_follows_its_last_save():
    assert BY_ID["immich"].integration_status(immich_house(True), Memory()).state == "ok"
    assert BY_ID["immich"].integration_status(immich_house(False), Memory()).state == "unknown"


async def test_immichs_test_runs_the_re_probe_and_never_says_the_key(monkeypatch):
    ctx, memory = immich_house(), Memory()

    async def refused():
        return {"ok": False, "error": f"Immich refused the API key {KEY}"}

    ctx.immich_config.test = refused
    status = await BY_ID["immich"].check(ctx, memory)
    assert status.state == "problem" and status.problem.code == "refused"
    assert KEY not in repr(status)
    assert status.checked_at is not None
    assert ctx.status.get("immich").state == "degraded"  # the board follows the Test


def plex_house(error: str = "", scanned: float = 0.0) -> SimpleNamespace:
    library = SimpleNamespace()
    return house(seasons=SimpleNamespace(
        store=SimpleNamespace(plex_public=lambda: {"configured": True},
                              plex_url=lambda: "http://192.0.2.10:32400", plex_token=lambda: "tok"),
        scanned_at=scanned, error=error, library=library,
    ))


async def test_plex_says_its_last_read_then_what_a_test_found():
    ctx, memory = plex_house(error="Could not reach Plex: All connection attempts failed"), Memory()
    status = BY_ID["plex"].integration_status(ctx, memory)
    assert status.problem.code == "no_answer" and status.host == "192.0.2.10:32400"

    async def identity():
        return {"name": "Home", "version": "1.43.5.11079-b3b13e506"}

    ctx.seasons.library.identity = identity
    status = await BY_ID["plex"].check(ctx, memory)
    assert status.state == "ok" and status.version == "1.43.5.11079-b3b13e506"

    async def refused():
        raise PlexError("Plex refused the token", code="invalid_token")

    ctx.seasons.library.identity = refused
    status = await BY_ID["plex"].check(ctx, memory)
    assert status.problem.code == "refused"
    assert status.version == "1.43.5.11079-b3b13e506"  # the last version heard stays


async def test_mealie_is_not_checked_until_a_test():
    ctx = house(mealie_config=SimpleNamespace(
        is_configured=True, to_public=lambda: {"base_url": "http://mealie.example.com"},
        get_token=lambda: "t0ken-value"))
    memory = Memory()
    assert BY_ID["mealie"].integration_status(ctx, memory).state == "unknown"

    async def about():
        return {"version": "v3.32.0"}

    ctx.mealie = SimpleNamespace(about=about)
    status = await BY_ID["mealie"].check(ctx, memory)
    assert (status.state, status.version) == ("ok", "v3.32.0")


def ha_house(**info) -> SimpleNamespace:
    values = {"connected": False, "state": ConnectionState.DISCONNECTED, "ha_version": None,
              "last_error": None, "since": 50.0, **info}
    return house(
        ha=SimpleNamespace(is_connected=values["connected"],
                           info=lambda: SimpleNamespace(**values)),
        ha_config=SimpleNamespace(is_configured=True,
                                  get=lambda: SimpleNamespace(base_url="http://ha.example.com:8123"),
                                  get_token=lambda: "ha-token-value"),
    )


def test_home_assistant_connected_down_refused_and_not_an_admin():
    ha = BY_ID["home_assistant"]
    ok = ha.integration_status(ha_house(connected=True, state=ConnectionState.CONNECTED,
                                        ha_version="2026.12.0"), Memory())
    assert (ok.state, ok.version, ok.since) == ("ok", "2026.12.0", 50.0)
    down = ha.integration_status(ha_house(last_error="Could not reach Home Assistant: [Errno 113]"),
                                 Memory())
    assert down.problem.code == "no_answer" and down.host == "ha.example.com:8123"
    refused = ha.integration_status(ha_house(state=ConnectionState.AUTH_FAILED), Memory())
    assert refused.problem.code == "refused"
    ctx = ha_house(connected=True, state=ConnectionState.CONNECTED)
    ctx.status.report("home_assistant", "degraded", "not an administrator")
    assert ha.integration_status(ctx, Memory()).problem.code == "not_admin"


def test_mqtt_is_its_sockets_state():
    broker = SimpleNamespace(host="broker.lan", port=1883)
    ctx = house(mqtt_config=SimpleNamespace(is_configured=True, get=lambda: broker),
                mqtt=SimpleNamespace(connected=False, since=70.0,
                                     connect_error="[Errno 111] Connection refused"))
    status = BY_ID["mqtt"].integration_status(ctx, Memory())
    assert (status.state, status.problem.code, status.since, status.host) == (
        "problem", "no_answer", 70.0, "broker.lan:1883")
