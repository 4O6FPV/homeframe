"""The problem report's redactor (system/redact.py): what must never leave the
house becomes a placeholder, the same value always the same one, and what a
reader needs (log event names, versions, timestamps, tracebacks' code) stays.
Every name, address and token here is made up.
"""

from __future__ import annotations

import re
import time

import pytest

from homeframe.system.redact import PLACEHOLDER, Redactor, parse_word_list

# --- the private-words list -------------------------------------------------------------

WORD_LIST = """
# the house's own words, one per line (scripts/check-private.sh's format)
Alex
Doe
Maple Crescent
Fernwood-5G

kiddo.example
"""


def test_the_word_list_reads_like_check_private() -> None:
    assert parse_word_list(WORD_LIST) == [
        "Alex",
        "Doe",
        "Maple Crescent",
        "Fernwood-5G",
        "kiddo.example",
    ]


@pytest.mark.parametrize(
    "line",
    [
        "Alex left",
        "alex left",  # any case
        "ALEX left",
        "person.alex_doe",  # `_` and `.` are edges, as in check-private
        "hi-alex-hi",
        "kiosk for Alex.",
        "Wi-Fi Fernwood-5G dropped",
        "lives at 12 Maple  Crescent",  # any run of spaces inside a term
        "maple crescent",
    ],
)
def test_private_words_are_caught_whole(line: str) -> None:
    out = Redactor(parse_word_list(WORD_LIST)).text(line)
    for word in ("alex", "fernwood", "maple"):
        assert word not in out.lower(), out
    # An entity id goes whole, name and all.
    assert "<name-" in out or "<entity-" in out


@pytest.mark.parametrize("line", ["Alexander", "Alexa says", "Doesn't matter", "docker"])
def test_a_word_never_matches_inside_another(line: str) -> None:
    assert Redactor(["Alex", "Doe"]).text(line) == line


def test_a_word_inside_a_placeholder_is_never_unpicked() -> None:
    # Words that are also placeholder kinds must not eat the placeholders.
    r = Redactor(["ip", "name", "token", "url"])
    out = r.text("ip 10.1.2.3 then name Kim, url http://x.test/a token=abc")
    assert re.fullmatch(r"[^<>]*(<[a-z]+-\d+>[^<>]*)+", out), out
    assert "10.1.2.3" not in out and "abc" not in out


def test_one_letter_words_are_ignored() -> None:
    assert Redactor(["a", " "]).text("a b c") == "a b c"


# --- secrets ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "secret"),
    [
        ("token=s3cr3tvalue", "s3cr3tvalue"),
        ('{"access_token": "abc.def.ghi"}', "abc.def.ghi"),
        ("password: hunter2", "hunter2"),
        ("api_key=K-123", "K-123"),
        ("X-Device-Token: dt_987", "dt_987"),
        ("pin=1234", "1234"),
        ("Authorization: Bearer abcdefghijkl", "abcdefghijkl"),
        ("authorization=rawtoken99", "rawtoken99"),
        ("Basic dXNlcjpwYXNzd29yZA==", "dXNlcjpwYXNzd29yZA=="),
        ("session=abcd; Path=/", "abcd"),
        ("?token=qwerty12&x=1", "qwerty12"),
        ("psk: correct horse", "correct"),
        ("latitude=51.5074 longitude=-0.1278", "51.5074"),
        ("dsn=https://k@sentry.test/1", "https://k@sentry.test/1"),
    ],
)
def test_secrets_by_name(line: str, secret: str) -> None:
    out = Redactor().text(line)
    assert secret not in out, out
    assert "<secret-" in out or "<url-" in out


def test_jwts_and_long_tokens() -> None:
    # A made-up token ({"alg":"HS256"} / {"sub":"1234"}), joined at run time so
    # secret scanners don't mistake the test data for a real key.
    jwt = ".".join(["eyJhbGciOiJIUzI1NiJ9", "eyJzdWIiOiIxMjM0In0",
                    "dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"])
    hexed = "0123456789abcdef0123456789abcdef"
    b64 = "Zm9vYmFyYmF6cXV4MTIzNDU2Nzg5MGFiY2RlZmdo"
    out = Redactor().text(f"jwt {jwt} hex {hexed} key {b64}")
    for value in (jwt, hexed, b64, "eyJ"):
        assert value not in out
    assert out.count("<token-") == 3


def test_long_words_without_digits_are_kept() -> None:
    # Log event names and identifiers: what a reader needs.
    line = "kiosk_devtools_unreachable_on_the_kitchen_wall_panel_again"
    assert Redactor().text(line) == line


# --- addresses ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "value", "kind"),
    [
        ("from 192.0.2.14", "192.0.2.14", "ip"),
        ("10.0.0.255:8123 refused", "10.0.0.255", "ip"),
        ("net 172.16.4.0/24", "172.16.4.0", "ip"),
        ("v6 fe80::1ff:fe23:4567:890a%eth0", "fe80::1ff:fe23:4567:890a", "ip"),
        ("v6 2001:db8:85a3:0:0:8a2e:370:7334 up", "2001:db8:85a3:0:0:8a2e:370:7334", "ip"),
        ("v6 2001:db8::1", "2001:db8::1", "ip"),
        ("mac aa:bb:cc:dd:ee:ff", "aa:bb:cc:dd:ee:ff", "mac"),
        ("mac AA-BB-CC-DD-EE-0F", "AA-BB-CC-DD-EE-0F", "mac"),
        ("mac aabb.ccdd.eeff", "aabb.ccdd.eeff", "mac"),
        ("mail kim.lee+hf@example.com", "kim.lee+hf@example.com", "email"),
        ("GET http://ha.test:8123/api/states", "ha.test:8123/api/states", "url"),
        ("rtsp://user:pw@cam.lan:554/stream", "user:pw@cam.lan", "url"),
        ("wss://home.example.org/api/websocket", "home.example.org", "url"),
        ("host kitchen-tab.local answered", "kitchen-tab.local", "host"),
        ("dns hass.myhome.space", "hass.myhome.space", "host"),
        ("tunnel box.tail1234.ts.net", "box.tail1234.ts.net", "host"),
        ("router.home.arpa", "router.home.arpa", "host"),
        ('File "/home/kim/hf/x.py"', "kim", "user"),
        ("C:\\Users\\kim\\AppData", "kim", "user"),
        ("at 51.50735, -0.12776", "51.50735", "place"),
        ("call +44 20 7946 0958", "7946", "phone"),
        ("id 123e4567-e89b-12d3-a456-426614174000", "123e4567", "id"),
    ],
)
def test_addresses_and_ids(line: str, value: str, kind: str) -> None:
    out = Redactor().text(line)
    assert value not in out, out
    assert f"<{kind}-1>" in out, out


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("listening on 127.0.0.1:8080 and 0.0.0.0", None),
        ("version 0.14.0, build 2026-12-01T10:00:00+00:00", None),
        ("at 12:30:45", None),
        ("agent 0.4.1 on Python 3.13.1", None),
        # A URL is hidden whole, whoever it points at; its scheme stays.
        ("see https://github.com/owner/repo/issues", "see https://<url-1>"),
        ("pulled ghcr.io/owner/homeframe", None),
        ("app.homeframe.tv crashed", None),
        ("log.info(x) request.app.state time.sleep(1) sensor.py", None),
    ],
)
def test_what_a_reader_needs_is_kept(line: str, expected: str | None) -> None:
    assert Redactor().text(line) == (line if expected is None else expected)


# --- linear time ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "%" * 50_000,  # email: every `%` was a start that read the rest
        "1.000" + " " * 50_000 + "x",  # coordinates: two runs of spaces split every way
        "a@b.co1" * 7_000,  # emails one after another
        "x%40a" * 10_000,
        " " * 50_000,
        "." * 50_000,
    ],
)
def test_a_pathological_report_is_redacted_in_linear_time(text: str) -> None:
    # Each took tens of seconds before (quadratic); linear, it is milliseconds.
    started = time.perf_counter()
    Redactor(["Kitchen Wall"]).text(text)
    assert time.perf_counter() - started < 3.0


def test_addresses_one_after_another_are_all_found() -> None:
    # A match starts only where a run starts, but right after an address
    # the next one still counts.
    out = Redactor().text("a@b.com.c@d.com a@b.com1x@d.com to=k%40x.org%2Cm%40y.org")
    assert out == "<email-1><email-2> <email-1><email-3> to=<email-4>"


# --- Home Assistant entity ids ------------------------------------------------------------


@pytest.mark.parametrize(
    "entity",
    [
        "light.kitchen_ceiling",
        "binary_sensor.front_door_contact",
        "media_player.living_room_tv",
        "sensor.bedroom_temperature_2",
        "person.someone",
        "camera.driveway",
        "input_boolean.guest_mode",
        "alarm_control_panel.house",
        "device_tracker.phone_kim",
        "lock.back_door",
        "todo.shopping_list",
    ],
)
def test_entity_ids_keep_their_domain(entity: str) -> None:
    domain, _, object_id = entity.partition(".")
    out = Redactor().text(f"state of {entity} changed")
    assert object_id not in out
    assert out == f"state of {domain}.<entity-1> changed"


# --- consistency and structures -----------------------------------------------------------


def test_the_same_value_is_the_same_placeholder() -> None:
    r = Redactor(["Kim"])
    a = r.text("lost 10.0.0.5 (Kim's tablet)")
    b = r.text("found 10.0.0.5 again; kim says hi; 10.0.0.6 too")
    assert "<ip-1>" in a and "<ip-1>" in b and "<ip-2>" in b
    assert a.count("<name-1>") == 1 and b.count("<name-1>") == 1
    assert r.counts() == {"ip": 2, "name": 1}


def test_structures_drop_sensitive_keys_and_redact_the_rest() -> None:
    r = Redactor(["Kim"])
    out = r.value(
        {
            "token": "abc",
            "Password": "p",
            "api-key": "k",
            "empty_secret": None,
            "screen Kim": {"ip": "192.168.0.9", "list": ["kim@example.com", 3, True, None]},
        }
    )
    assert out["token"] == "<secret>"
    assert out["Password"] == "<secret>"
    assert out["api-key"] == "<secret>"
    assert out["empty_secret"] is None
    inner = out["screen <name-1>"]
    assert inner["ip"] == "<ip-1>"
    assert inner["list"] == ["<email-1>", 3, True, None]


def test_a_traceback_reads_and_leaks_nothing() -> None:
    trace = (
        "Traceback (most recent call last):\n"
        '  File "/home/kim/homeframe/backend/homeframe/ha/client.py", line 88, in _connect\n'
        '    await ws.connect(f"ws://{host}/api/websocket")\n'
        "httpx.ConnectError: [Errno 113] connect to 192.0.2.14:8123 (ha.kimshouse.net) "
        "failed for light.kim_bedroom token=deadbeefcafe0123456789abcdef0011\n"
    )
    out = Redactor(["Kim"]).text(trace)
    for leaked in ("kim", "192.0.2", "kimshouse", "deadbeef", "bedroom"):
        assert leaked not in out.lower(), out
    assert "Traceback (most recent call last):" in out
    assert "line 88, in _connect" in out
    assert "httpx.ConnectError" in out
    assert "light.<entity-1>" in out


def test_every_placeholder_has_the_one_shape() -> None:
    r = Redactor(["Kim"])
    out = r.text("Kim 10.0.0.1 aa:bb:cc:dd:ee:ff kim@x.org light.a token=b http://c.d")
    for found in re.findall(r"<[^>]*>", out):
        assert PLACEHOLDER.fullmatch(found), found


# --- what the independent review found (each was a leak) ----------------------------------


def test_json_escaped_details_are_still_redacted() -> None:
    import json

    r = Redactor(["Kim Doe"])
    detail = "x\nKim Doe left\nlight.kim_bedroom off\n\tsensor.office_t"
    out = r.text(json.dumps({"exception": detail}))
    for leaked in ("Kim", "kim_bedroom", "office_t"):
        assert leaked not in out, out
    nested = r.text(json.dumps({"body": json.dumps({"password": "hunter2"})}))
    assert "hunter2" not in nested, nested


@pytest.mark.parametrize(
    "line",
    ["kitchen-wall offline", "kitchen_wall.png", "KitchenWall", "Kitchen%20Wall", "Kitchen+Wall"],
)
def test_a_name_with_any_separator_or_none(line: str) -> None:
    out = Redactor(["Kitchen Wall"]).text(line)
    assert "kitchen" not in out.lower() and "<name-1>" in out, out


def test_one_name_is_one_placeholder_however_it_is_written() -> None:
    r = Redactor(["Kitchen Wall"])
    assert r.text("Kitchen Wall, kitchen_wall, KitchenWall") == "<name-1>, <name-1>, <name-1>"


@pytest.mark.parametrize(
    ("line", "leak"),
    [
        ("{{ states.sensor.kitchen_temp.state }}", "kitchen_temp"),
        ("sensor.kitchen_temp.attributes.unit", "kitchen_temp"),
        ("image_processing.doorbell_faces", "doorbell_faces"),
        ("persistent_notification.http_login", "http_login"),
    ],
)
def test_entity_ids_in_templates_and_rarer_domains(line: str, leak: str) -> None:
    assert leak not in Redactor().text(line)


def test_services_say_what_failed_and_stay() -> None:
    assert Redactor().text("light.turn_on failed") == "light.turn_on failed"
    assert Redactor().text("datetime.datetime") == "datetime.datetime"


@pytest.mark.parametrize(
    ("line", "leak"),
    [
        ("remote abcd1234efgh.ui.nabu.casa", "nabu"),
        ("router fritz.box", "fritz"),
        ("[-122.33210, 47.60620]", "122.33"),
        ("at 47.6062 -122.3321", "47.60"),
        ("password=correct horse battery", "horse"),
        ("password=ab,cd", "cd"),
        ("Authorization: Token abcdef", "abcdef"),
        ("Cookie: a=1; other=BBB", "BBB"),
        ('plex "xYz12AbC34dEf56GhI78"', "xYz12"),
        ("/library?token%3Dabc123", "abc123"),
        ("mac AABBCCDDEEF1", "AABBCC"),
        ("zigbee 0x00158d0001a2b3c4", "00158d"),
        ("from 192.168.001.005", "001.005"),
        ("call (206) 555-1234", "555"),
        ("mail kim%40example.com", "kim"),
    ],
)
def test_review_leaks_are_closed(line: str, leak: str) -> None:
    assert leak not in Redactor().text(line)


def test_text_is_cut_at_a_space_before_it_is_redacted() -> None:
    from homeframe.system.redact import cut

    short = cut("lost 10.0.0.5 then 192.168.10.20", 25)
    assert "192.168" not in short and short.endswith("…")
    assert cut("short", 10) == "short"


def test_coordinates_under_a_key_are_dropped_whatever_their_type() -> None:
    assert Redactor().value({"lat": 47.6, "lon": -122.3, "gps": [1, 2]}) == {
        "lat": "<secret>",
        "lon": "<secret>",
        "gps": "<secret>",
    }
