"""Finding a server that mDNS cannot reach: relayed announcements and names.

Everything found here is a candidate and nothing more. These tests are about
what is allowed to *become* a candidate (an http(s) URL with a plain host,
never this machine), about one server seen several ways being one choice, and
about never reading a relay's own address as the server's.
"""

from __future__ import annotations

import pytest

from hadash_agent import discovery, setup
from hadash_agent.discovery import (
    announced_url,
    conventional_names,
    discover_server,
    merge_servers,
    named_servers,
    parse_avahi_browse,
    parse_records,
    parse_txt,
    resolve_ipv4,
    search_domains,
)

DIRECT = '=;eth0;IPv4;Homeframe\\032on\\032hub;_homeframe._tcp;local;hub.local;192.0.2.20;8080;"tv_port=8520" "path=/healthz"\n'


def relayed(url: str, *, via: str = "kitchen", address: str = "198.51.100.7", extra: str = "") -> str:
    return (
        f"=;wlan0;IPv4;Homeframe\\032via\\032{via};_homeframe._tcp;local;{via}.local;{address};8080;"
        f'"path=/healthz" "name=Homeframe" "url={url}" "relay=1"{extra}\n'
    )


def test_a_relayed_announcement_is_the_server_at_its_url_not_the_relay() -> None:
    assert parse_records(relayed("http://192.0.2.20:8080")) == [
        {"name": "Homeframe", "url": "http://192.0.2.20:8080", "relay": True}
    ]
    # The relaying screen's own address is never a candidate.
    assert "198.51.100.7" not in str(parse_avahi_browse(relayed("http://192.0.2.20:8080")))


def test_the_same_server_direct_and_through_two_relays_is_one_and_direct() -> None:
    out = (
        relayed("http://192.0.2.20:8080", via="kitchen")
        + DIRECT
        + relayed("http://192.0.2.20:8080", via="hall", address="198.51.100.8")
    )
    assert parse_records(out) == [{"name": "Homeframe on hub", "url": "http://192.0.2.20:8080"}]
    assert setup.parse_servers(out) == parse_records(out)


def test_a_relay_may_name_an_https_address_with_a_path() -> None:
    assert parse_avahi_browse(relayed("https://home.example.net/homeframe")) == [
        "https://home.example.net/homeframe"
    ]


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "javascript:alert(1)",
        "ftp://192.0.2.20",
        "192.0.2.20:8080",  # no scheme: not what a relay writes
        "http://user:pw@192.0.2.20:8080",
        "http://192.0.2.20:8080/?next=http://evil.example",
        "http://192.0.2.20:8080/#x",
        "http://192.0.2.20:99999",
        "http://127.0.0.1:9222",
        "http://localhost:9222",
        "http://kiosk.localhost:9222",
        "http://169.254.169.254",
        "http://0.0.0.0:8080",
        "http://224.0.0.251:8080",
        "http://2130706433:9222",  # 127.0.0.1 as one number
        "http://0x7f.1:9222",
        "http://127.1:9222",
        "http://[::1]:9222",
        "http://host name:8080",
        "http://host\\032name:8080",
        "http://exa\u200bmple.net",
        "http://" + "a" * 250 + ".example",
        "",
    ],
)
def test_a_hostile_url_is_no_candidate_and_never_falls_back_to_the_relay(url: str) -> None:
    assert announced_url(url) is None
    assert parse_records(relayed(url)) == []


def test_a_relay_without_a_url_or_a_url_without_the_relay_mark_is_dropped() -> None:
    no_url = '=;eth0;IPv4;x;_homeframe._tcp;local;x.local;198.51.100.7;8080;"relay=1"\n'
    no_mark = '=;eth0;IPv4;x;_homeframe._tcp;local;x.local;198.51.100.7;8080;"url=http://192.0.2.20:8080"\n'
    odd_mark = '=;eth0;IPv4;x;_homeframe._tcp;local;x.local;198.51.100.7;8080;"relay=yes" "url=http://192.0.2.20:8080"\n'
    assert parse_records(no_url + no_mark + odd_mark) == []


def test_txt_values_are_read_whole_first_one_wins_and_a_semicolon_does_not_split_them() -> None:
    assert parse_txt('"a=1" "A=2" "note=x;y" "bare" "q=say \\"hi\\""') == {
        "a": "1", "note": "x;y", "q": 'say \\"hi\\"',
    }
    line = '=;eth0;IPv4;x;_homeframe._tcp;local;x.local;198.51.100.7;8080;"note=a;b" "url=http://192.0.2.20:8080" "relay=1"\n'
    assert parse_avahi_browse(line) == ["http://192.0.2.20:8080"]


def test_a_relayed_name_is_plain_text_and_short() -> None:
    line = relayed("http://192.0.2.20:8080").replace('"name=Homeframe"', '"name=<b>\\007' + "x" * 90 + '"')
    name = parse_records(line)[0]["name"]
    assert len(name) == 63 and "\x07" not in name


def test_a_flood_of_announcements_is_cut_off() -> None:
    out = "".join(relayed(f"http://192.0.2.{n}:8080", via=f"r{n}") for n in range(1, 120))
    assert len(parse_records(out)) == discovery.MAX_RECORDS


# --- one server, several names -------------------------------------------------------


def test_one_server_by_address_relay_and_name_is_one_choice() -> None:
    table = {"homeframe.lan": "192.0.2.20", "homeframe": "192.0.2.20"}
    found = [
        {"name": "homeframe.lan", "url": "http://homeframe.lan:8080", "named": True},
        {"name": "Homeframe", "url": "http://homeframe.lan:8080", "relay": True},
        {"name": "Homeframe on hub", "url": "http://192.0.2.20:8080"},
        {"name": "homeframe", "url": "http://homeframe:8080", "named": True},
        {"name": "Other", "url": "http://192.0.2.30:8080"},
    ]
    merged = merge_servers(found, table.get)
    assert [s["url"] for s in merged] == ["http://192.0.2.20:8080", "http://192.0.2.30:8080"]


def test_another_port_or_path_on_the_same_address_is_another_server() -> None:
    found = [
        {"name": "a", "url": "http://192.0.2.20:8080"},
        {"name": "b", "url": "http://192.0.2.20:8081"},
        {"name": "c", "url": "https://192.0.2.20/homeframe"},
    ]
    assert len(merge_servers(found, lambda _h: None)) == 3


def test_an_address_needs_no_resolver_and_a_number_is_not_a_name() -> None:
    assert resolve_ipv4("192.0.2.20") == "192.0.2.20"
    assert resolve_ipv4("2130706433") is None
    assert resolve_ipv4("") is None


# --- by name -----------------------------------------------------------------------


def test_the_search_domains_come_from_resolv_conf(tmp_path) -> None:
    conf = tmp_path / "resolv.conf"
    conf.write_text("# made by DHCP\nnameserver 192.0.2.1\nsearch Lan home.arpa. local bad_domain! lan\ndomain example.net\n")
    assert search_domains(conf) == ["lan", "home.arpa", "example.net"]
    assert search_domains(tmp_path / "missing") == []


def test_the_names_asked_for_are_the_conventional_ones() -> None:
    assert conventional_names(["lan"]) == ["homeframe.lan", "homeframe", "homeframe.local"]


def test_only_names_that_resolve_to_a_private_address_are_candidates() -> None:
    table = {
        "homeframe.lan": "100.64.0.9",  # a carrier's shared range: not a house's own
        "homeframe": "10.0.0.20",
        "homeframe.local": "127.0.0.1",
        "homeframe.example.net": "100.64.0.10",
    }
    asked: list[str] = []

    def resolve(name: str) -> str | None:
        asked.append(name)
        return table.get(name)

    found = named_servers(domains=lambda: ["lan", "example.net"], resolve=resolve)
    assert found == [{"name": "homeframe", "url": "http://homeframe:8080", "named": True}]
    # Names only: no address was made up, nothing was scanned.
    assert sorted(asked) == sorted(table)


def test_a_resolver_that_never_answers_does_not_hold_the_search() -> None:
    import threading
    import time

    never = threading.Event()
    started = time.monotonic()
    assert named_servers(domains=list, resolve=lambda _n: never.wait(5) and None, timeout=0.2) == []
    assert time.monotonic() - started < 2
    never.set()


# --- a server that moved ------------------------------------------------------------


def test_a_moved_server_is_found_through_a_relay_only_when_it_proves_itself() -> None:
    asked: list[str] = []

    def prove(url: str, _timeout: float, _secret: str) -> bool:
        asked.append(url)
        return url == "http://192.0.2.21:8080"

    found = discover_server(
        current_url="http://192.0.2.20:8080",
        secret="s",
        browse=lambda _t: relayed("http://192.0.2.99:8080") + relayed("http://192.0.2.21:8080", via="hall"),
        healthy=lambda _u, _t: False,
        prove=prove,
        named=list,
    )
    assert found == "http://192.0.2.21:8080"
    assert asked == ["http://192.0.2.99:8080", "http://192.0.2.21:8080"]


def test_a_moved_server_is_found_by_name_only_when_it_proves_itself() -> None:
    def named() -> list[dict]:
        return [{"name": "homeframe", "url": "http://homeframe:8080", "named": True}]

    kwargs = {"current_url": "http://192.0.2.20:8080", "secret": "s", "browse": lambda _t: "",
              "healthy": lambda _u, _t: False, "named": named}
    assert discover_server(prove=lambda *_a: True, **kwargs) == "http://homeframe:8080"
    assert discover_server(prove=lambda *_a: False, **kwargs) is None
