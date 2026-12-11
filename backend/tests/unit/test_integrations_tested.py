"""The "tested with" table (integrations/tested.yaml) cannot drift from the code
CI runs: its ids are integrations, its versions parse and are in order, Home
Assistant's oldest is the registry's own minimum, and every version a test
double answers with is inside its service's range."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from homeframe.features import registry
from homeframe.integrations import BY_ID, compat
from tests.doubles import mock_frigate, mock_ha
from tests.doubles.mock_overseerr import MockOverseerrState


def test_every_entry_is_an_integration_and_parses():
    table = compat.table()
    assert table, "tested.yaml lists nothing"
    for key in table:
        assert key in BY_ID, f"tested.yaml names {key!r}, which is no integration"


def test_home_assistants_oldest_is_the_registrys_minimum():
    detect = registry.load().dependencies["home_assistant"].detect
    assert detect["working"]["method"] == "ha_version"
    assert compat.table()["home_assistant"].oldest == str(detect["working"]["min"])


def _frigate_double_version() -> str:
    found = re.search(r'"version": "([^"]+)"', Path(mock_frigate.__file__).read_text("utf-8"))
    assert found, "the Frigate double no longer answers a version"
    return found.group(1)


@pytest.mark.parametrize(
    ("service", "version"),
    [
        ("home_assistant", mock_ha.HA_VERSION),
        ("overseerr", MockOverseerrState().version),
        ("frigate", _frigate_double_version()),
    ],
)
def test_the_doubles_versions_are_tested_ones(service, version):
    assert compat.verdict(service, version)["status"] == "tested", (
        f"the {service} double answers {version}, outside tested.yaml's range"
    )


def test_the_docs_page_says_what_the_table_says():
    """docs/TESTED-VERSIONS.md is the table for people; it must not drift."""
    page = Path(__file__).parents[3] / "docs" / "TESTED-VERSIONS.md"
    if not page.exists():  # a tree without the docs (an installed package)
        pytest.skip("no docs in this tree")
    rows = {}
    for line in page.read_text("utf-8").splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) == 5 and cells[1].startswith("`"):
            rows[cells[1].strip("`")] = (cells[2], cells[3])
    table = compat.table()
    assert set(rows) == set(table), "the page and tested.yaml list different services"
    for key, entry in table.items():
        assert rows[key] == (entry.oldest or "any", entry.newest or "not reported"), key
    assert not any(entry.breaks for entry in table.values()) or "None right now" not in (
        page.read_text("utf-8")
    ), "tested.yaml lists a release that breaks something; say so on the page"


TABLE = compat.parse({
    "schema": compat.SCHEMA,
    "services": {
        "x": {"oldest": "2024.4", "newest": "2026.12",
              "breaks": [{"version": "2026.1", "note": "Cameras stop."}]},
        "y": {"oldest": None, "newest": None},
    },
})


@pytest.mark.parametrize(
    ("version", "status"),
    [
        ("2026.12.3", "tested"),  # a patch of the newest tested
        ("2024.4.0", "tested"),
        ("2027.1.0", "newer"),
        ("2024.3.9", "older"),
        ("2026.1.2", "breaks"),
        ("2026.10.0", "tested"),  # "2026.1" is not a prefix of 2026.10
        ("", "unknown"),
        ("dev", "unknown"),
    ],
)
def test_a_verdict(version, status):
    assert compat.verdict("x", version, TABLE)["status"] == status


def test_a_break_carries_its_note_and_no_bounds_is_unknown():
    assert compat.verdict("x", "2026.1.0", TABLE)["note"] == "Cameras stop."
    assert compat.verdict("y", "1.0", TABLE)["status"] == "unknown"
    assert compat.verdict("nothing", "1.0", TABLE)["status"] == "unknown"


@pytest.mark.parametrize(
    ("text", "parsed"),
    [("v3.32.0", (3, 32, 0)), ("0.18.2-cfa08c5", (0, 18, 2)), ("2.11.0b10", (2, 11, 0)),
     ("1.43.5.11079-b3b13e506", (1, 43, 5, 11079)), ("dev", None)],
)
def test_versions_as_services_write_them(text, parsed):
    assert compat.parse_version(text) == parsed


def test_a_table_out_of_order_is_refused():
    with pytest.raises(ValueError):
        compat.parse({"schema": compat.SCHEMA, "services": {"x": {"oldest": "2", "newest": "1"}}})
    with pytest.raises(ValueError):
        compat.parse({"schema": compat.SCHEMA, "services": {"x": {"newest": "latest"}}})
