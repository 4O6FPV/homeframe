"""Is the version a service runs one Homeframe is tested with? (tested.yaml)

A verdict, for the Integrations page's version line:

- ``tested``: between the oldest and newest release in the table;
- ``newer``: past the newest tested; usually fine, said as a caution;
- ``older``: before the oldest the code is written for;
- ``breaks``: a release known to break something (its note says what);
- ``unknown``: no version, or none in the table to compare with.
"""

from __future__ import annotations

import functools
import re
from dataclasses import dataclass
from importlib import resources
from typing import Any

import yaml

SCHEMA = "homeframe-tested/v1"


@dataclass(frozen=True)
class Tested:
    id: str
    oldest: str | None
    newest: str | None
    breaks: tuple[tuple[str, str], ...] = ()


def parse_version(text: str | None) -> tuple[int, ...] | None:
    """The leading numbers of a version ("v3.32.0" -> (3, 32, 0), "0.18.2-cfa08c5"
    -> (0, 18, 2), "2.11.0b10" -> (2, 11, 0)); None when it has none."""
    found = re.match(r"\s*v?(\d+(?:\.\d+)*)", str(text or ""))
    if not found:
        return None
    return tuple(int(part) for part in found.group(1).split("."))


def _cmp(version: tuple[int, ...], bound: tuple[int, ...]) -> int:
    """-1, 0, 1, comparing only as many parts as the bound names: 2026.12.3
    is "2026.12" for a table that says 2026.12."""
    head = version[: len(bound)] + (0,) * max(0, len(bound) - len(version))
    return (head > bound) - (head < bound)


def parse(raw: dict[str, Any]) -> dict[str, Tested]:
    if not isinstance(raw, dict) or raw.get("schema") != SCHEMA:
        raise ValueError(f"tested.yaml is not {SCHEMA}")
    out: dict[str, Tested] = {}
    for key, entry in (raw.get("services") or {}).items():
        entry = entry or {}
        oldest, newest = entry.get("oldest"), entry.get("newest")
        for value in (oldest, newest):
            if value is not None and parse_version(str(value)) is None:
                raise ValueError(f"{key}: {value!r} is not a version")
        if oldest is not None and newest is not None and _cmp(
            parse_version(str(newest)) or (), parse_version(str(oldest)) or ()
        ) < 0:
            raise ValueError(f"{key}: newest {newest} is before oldest {oldest}")
        breaks = tuple(
            (str(b["version"]), str(b.get("note") or "")) for b in entry.get("breaks") or []
        )
        out[str(key)] = Tested(
            str(key),
            None if oldest is None else str(oldest),
            None if newest is None else str(newest),
            breaks,
        )
    return out


@functools.cache
def table() -> dict[str, Tested]:
    text = resources.files("homeframe.integrations").joinpath("tested.yaml").read_text("utf-8")
    return parse(yaml.safe_load(text))


def verdict(
    service: str, version: str | None, tested: dict[str, Tested] | None = None
) -> dict[str, Any]:
    """{"status", "oldest", "newest", "note"} for the page."""
    entry = (tested if tested is not None else table()).get(service)
    out: dict[str, Any] = {
        "status": "unknown",
        "oldest": entry.oldest if entry else None,
        "newest": entry.newest if entry else None,
    }
    parsed = parse_version(version)
    if entry is None or parsed is None:
        return out
    text = str(version).strip().lstrip("v")
    for prefix, note in entry.breaks:
        if text == prefix or text.startswith(prefix + ".") or text.startswith(prefix + "-"):
            return {**out, "status": "breaks", "note": note}
    if entry.oldest and _cmp(parsed, parse_version(entry.oldest) or ()) < 0:
        return {**out, "status": "older"}
    if entry.newest and _cmp(parsed, parse_version(entry.newest) or ()) > 0:
        return {**out, "status": "newer"}
    if entry.oldest is None and entry.newest is None:
        return out
    return {**out, "status": "tested"}
