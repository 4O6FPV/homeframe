"""The add-on offers the integration to Home Assistant through the Supervisor,
token included (homeframe/addon.py, offer_integration)."""

from __future__ import annotations

from typing import Any

from homeframe import addon


class Secrets:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def get(self, key: str, default: str | None = None) -> str | None:
        return self.values.get(key, default)

    def set(self, key: str, value: str) -> None:
        self.values[key] = value


class Tokens:
    def __init__(self) -> None:
        self.live: set[str] = set()
        self.made: list[str] = []

    def authenticate(self, presented: str) -> object | None:
        return object() if presented in self.live else None

    def create(self, name: str, *, created_by: str | None = None) -> tuple[object, str]:
        plaintext = f"hfm_{len(self.made)}"
        self.made.append(name)
        self.live.add(plaintext)
        return object(), plaintext


NETWORK = {"data": {"interfaces": [
    {"primary": False, "ipv4": {"address": ["172.30.32.1/23"]}},
    {"primary": True, "ipv4": {"address": ["192.0.2.5/24"]}},
]}}


def supervisor(calls: list[tuple[str, str, Any]]):
    def call(
        method: str, url: str, token: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        calls.append((method, url, body))
        return NETWORK if url == addon.NETWORK_INFO else {"result": "ok"}
    return call


def test_outside_the_add_on_nothing_is_offered(monkeypatch) -> None:
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    calls: list = []
    assert addon.offer_integration(Secrets(), Tokens(), 8095, call=supervisor(calls)) is False
    assert calls == []


def test_the_offer_carries_the_host_address_port_and_a_kept_token(monkeypatch) -> None:
    monkeypatch.setenv("SUPERVISOR_TOKEN", "sv")
    secrets, tokens, calls = Secrets(), Tokens(), []
    assert addon.offer_integration(secrets, tokens, 8095, call=supervisor(calls))
    method, url, body = calls[-1]
    assert (method, url) == ("POST", addon.DISCOVERY)
    config = {"host": "192.0.2.5", "port": 8095, "token": "hfm_0"}
    assert body == {"service": "homeframe", "config": config}
    assert tokens.made == [addon.TOKEN_NAME]
    # A restart offers the same token: no new one in the admin's list.
    addon.offer_integration(secrets, tokens, 8095, call=supervisor(calls))
    assert calls[-1][2]["config"]["token"] == "hfm_0" and len(tokens.made) == 1


def test_a_revoked_token_is_replaced(monkeypatch) -> None:
    monkeypatch.setenv("SUPERVISOR_TOKEN", "sv")
    secrets, tokens, calls = Secrets(), Tokens(), []
    addon.offer_integration(secrets, tokens, 8095, call=supervisor(calls))
    tokens.live.clear()  # revoked in the admin
    addon.offer_integration(secrets, tokens, 8095, call=supervisor(calls))
    assert calls[-1][2]["config"]["token"] == "hfm_1"


def test_no_primary_interface_means_the_loopback() -> None:
    assert addon.host_address({"data": {"interfaces": []}}) == "127.0.0.1"
