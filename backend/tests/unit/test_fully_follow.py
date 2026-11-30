"""A Fully tablet's address follows the tablet, once proved (fully/follow.py).

2026-10-30: the first version stored where the page appeared to come from,
which behind Docker's published ports was the bridge gateway (172.26.0.1);
the tablet went unreachable. A candidate now has to answer as this tablet.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from homeframe.fully import follow
from homeframe.fully.client import FullyError


class Recorder:
    def __init__(self):
        self.updates, self.events = [], []

    def update(self, panel_id, patch):
        self.updates.append((panel_id, patch))

    def record(self, panel_id, kind, **detail):
        self.events.append((panel_id, kind, detail))


class Tablet:
    """A Fully that answers only at `real`."""

    def __init__(self, real):
        self.real = real

    def client_for(self, panel):
        real = self.real

        class Client:
            async def device_info(self):
                if panel.fully_host != real:
                    raise FullyError(f"Could not reach Fully at {panel.fully_host}")
                return {"deviceName": "tab"}

        return Client()


class Panel(SimpleNamespace):
    def model_copy(self, update):
        return Panel(**{**self.__dict__, **update})


@pytest.fixture(autouse=True)
def fresh():
    follow._refused.clear()


def _ctx(real="192.0.2.88:2323", proxies=""):
    store = Recorder()
    settings = SimpleNamespace(trusted_proxy_ips_list=[p for p in proxies.split(",") if p])
    return SimpleNamespace(panels=store, events=store, settings=settings, fully=Tablet(real)), store


def _tablet(host="192.0.2.197:2323", kind="fully"):
    return Panel(id="livingroomtab", kind=kind, fully_host=host)


def test_an_ipv6_lease_is_a_bracketed_host_the_client_accepts() -> None:
    from homeframe.fully.client import normalize_host

    ctx, _store = _ctx()
    candidate = follow.candidate_for(ctx, _tablet(), "fd00::58")
    assert candidate == "[fd00::58]:2323"
    assert normalize_host(candidate) == "http://[fd00::58]:2323"


def test_a_new_lease_is_followed_once_the_tablet_answers_there() -> None:
    ctx, store = _ctx()
    candidate = follow.candidate_for(ctx, _tablet(), "192.0.2.88")

    assert candidate == "192.0.2.88:2323"
    assert asyncio.run(follow.prove_and_follow(ctx, _tablet(), candidate)) is True
    assert store.updates == [("livingroomtab", {"fully_host": "192.0.2.88:2323"})]
    assert store.events[0][1] == "address_changed"


def test_dockers_gateway_is_never_stored_and_not_retried_for_a_while() -> None:
    ctx, store = _ctx()
    candidate = follow.candidate_for(ctx, _tablet(), "172.26.0.1")

    assert asyncio.run(follow.prove_and_follow(ctx, _tablet(), candidate)) is False
    assert store.updates == []
    assert follow.candidate_for(ctx, _tablet(), "172.26.0.1") is None


def test_nothing_worth_checking() -> None:
    ctx, _ = _ctx(proxies="192.0.2.10")
    for seen in ("192.0.2.197", "8.8.8.8", "127.0.0.1", "192.0.2.10", "not-an-ip", None):
        assert follow.candidate_for(ctx, _tablet(), seen) is None
    assert follow.candidate_for(ctx, _tablet(kind="agent"), "192.0.2.88") is None
    assert follow.candidate_for(ctx, _tablet(host=None), "192.0.2.88") is None


def test_an_address_with_no_port_stays_without_one() -> None:
    ctx, _ = _ctx()

    assert follow.candidate_for(ctx, _tablet(host="192.0.2.197"), "192.0.2.88") == "192.0.2.88"
