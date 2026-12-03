"""The house's public address for the personal app (core/public_url.py)."""

from __future__ import annotations

from types import SimpleNamespace

from homeframe.core.public_url import is_public_name, public_url


def test_the_first_domain_name_is_the_public_address_over_https() -> None:
    hosts = ["10.0.0.5:8080", "localhost", "homeframe.local", "home.example.com"]
    assert public_url(SimpleNamespace(allowed_hosts_list=hosts)) == "https://home.example.com"


def test_addresses_local_names_and_wildcards_are_not_public() -> None:
    for host in ("10.0.0.5", "10.0.0.5:8080", "[::1]", "fe80::1", "box.lan", "x.home.arpa",
                 "*.example.com", "localhost", ""):
        assert not is_public_name(host), host
    assert is_public_name("home.example.com:8443")
    assert public_url(SimpleNamespace(allowed_hosts_list=["10.0.0.5"])) is None
    assert public_url(SimpleNamespace()) is None
