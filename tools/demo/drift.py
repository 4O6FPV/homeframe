"""Has the server's answer to the demo house changed shape since the capture?

    python3 tools/demo/drift.py COMMITTED.json FRESH.json

The in-browser demo replays frontend/demo/fixtures/capture.json, what the real
server answered about the demo house when somebody last ran
scripts/demo-capture.sh. When the server's answers change shape (a key added
to an endpoint, an endpoint new or gone, a socket frame with a new field), the
demo shows the old product until the capture is made again. This compares the
committed capture with a fresh one (scripts/ci.sh's `demo-drift` step makes it)
and fails, saying what moved, when their shapes differ.

A shape is the keys and the kinds of values (string, number, boolean, object,
list), recursively, never the values: the clock, the weather and the ids may
differ between two captures of the same server and that is no drift. A list's
shape is the union of its items' shapes; an empty list says nothing about its
items. A value seen as null on one side only is not a change (an optional field
that is empty this time). An object whose keys are data rather than names (entity
ids, dates, paths) is shaped as a map: its values' union, whatever the keys.

Compared: each GET (its status and its body's shape; two keys that differ only in
a moment in their query are one), each socket's frames by type, each event's
frames by type, the e-ink pictures listed, and the file's top-level keys.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

#: A query value that is a moment: such keys are the same question (capture.py).
MOMENT = re.compile(r"^\d{4}-\d{2}-\d{2}([T ][\d:.]+)?(Z|[+-]\d{2}:?\d{2})?$")
#: An object key that is data, not a field's name: an entity id, a path, a time,
#: a number, a minted id.
DATA_KEY = re.compile(r"[.:/@ ]|^\d|^[0-9a-f]{8,}$|^#")

Shape = dict  # kind -> detail: {"obj": {key: Shape}}, {"map": Shape}, {"list": Shape | None}, {"str": True}...


def kind(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int | float):
        return "num"
    if isinstance(value, str):
        return "str"
    if isinstance(value, list):
        return "list"
    return "obj"


def shape(value) -> Shape:
    """The shape of a JSON value (see the module's docstring)."""
    k = kind(value)
    if k == "obj":
        if value and any(DATA_KEY.search(key) for key in value):
            inner: Shape | None = None
            for item in value.values():
                inner = merge(inner, shape(item))
            return {"map": inner}
        return {"obj": {key: shape(item) for key, item in value.items()}}
    if k == "list":
        inner = None
        for item in value:
            inner = merge(inner, shape(item))
        return {"list": inner}
    return {k: True}


def merge(a: Shape | None, b: Shape | None) -> Shape | None:
    """The union of two shapes: what either allows."""
    if a is None:
        return b
    if b is None:
        return a
    out: Shape = dict(a)
    for k, detail in b.items():
        if k not in out:
            out[k] = detail
        elif k == "obj":
            keys = dict(out[k])
            for key, sub in detail.items():
                keys[key] = merge(keys.get(key), sub)
            out[k] = keys
        elif k in ("list", "map"):
            out[k] = merge(out[k], detail)
    return out


def _kinds(s: Shape | None) -> str:
    return "/".join(sorted(k if k not in ("obj", "map") else "object" for k in (s or {}))) or "nothing"


def compare(old: Shape | None, new: Shape | None, where: str = "") -> Iterator[str]:
    """What differs between two shapes, one line each, as `where: what`."""
    if old is None or new is None:
        return  # an empty list on one side: nothing known to compare
    here = where or "(the body)"
    ok, nk = set(old) - {"null"}, set(new) - {"null"}
    if not ok or not nk:
        return  # null on one side only: an empty optional field
    # An object read as a map on one side and as fields on the other is still an object.
    if "map" in ok and "obj" in nk:
        nk = (nk - {"obj"}) | {"map"}
        new = {**new, "map": _as_map(new["obj"])}
    elif "obj" in ok and "map" in nk:
        ok = (ok - {"obj"}) | {"map"}
        old = {**old, "map": _as_map(old["obj"])}
    if ok != nk:
        yield f"{here}: was {_kinds({k: 1 for k in ok})}, now {_kinds({k: 1 for k in nk})}"
    if "obj" in ok and "obj" in nk:
        before, after = old["obj"], new["obj"]
        for key in sorted(set(after) - set(before)):
            yield f"{where}.{key}: added ({_kinds(after[key])})"
        for key in sorted(set(before) - set(after)):
            yield f"{where}.{key}: removed"
        for key in sorted(set(before) & set(after)):
            yield from compare(before[key], after[key], f"{where}.{key}")
    if "map" in ok and "map" in nk:
        yield from compare(old["map"], new["map"], f"{where}{{*}}")
    if "list" in ok and "list" in nk:
        yield from compare(old["list"], new["list"], f"{where}[]")


def _as_map(fields: dict[str, Shape]) -> Shape | None:
    inner = None
    for sub in fields.values():
        inner = merge(inner, sub)
    return inner


#: An id the server minted in a query value (an album made by the seeder,
#: `albums=bundled,ff2248ecda`): new in every capture, so the same question.
MINTED = re.compile(r"\b[0-9a-f]{8,}\b")


def timeless_key(key: str) -> str:
    parts = urlsplit(key)
    query = [(k, MINTED.sub("*", v)) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not MOMENT.match(v)]
    return parts.path + (f"?{urlencode(query)}" if query else "")


def _http(capture: dict) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for key, entry in (capture.get("http") or {}).items():
        same = timeless_key(key)
        if same in out:
            out[same]["shape"] = merge(out[same]["shape"], shape(entry.get("body")))
        else:
            out[same] = {"status": entry.get("status"), "shape": shape(entry.get("body"))}
    return out


def _frames(frames: list) -> dict[str, Shape | None]:
    by_type: dict[str, Shape | None] = {}
    for frame in frames or []:
        if isinstance(frame, dict):
            t = str(frame.get("type"))
            by_type[t] = merge(by_type.get(t), shape(frame))
    return by_type


def _eink(capture: dict) -> set[tuple]:
    return {(e.get("file"), e.get("room_id"), e.get("width"), e.get("height"), e.get("levels"),
             e.get("dither")) for e in capture.get("eink") or [] if isinstance(e, dict)}


def drift(committed: dict, fresh: dict) -> list[str]:
    """Every difference in shape between the committed capture and a fresh one."""
    out: list[str] = []
    for key in sorted(set(fresh) - set(committed)):
        out.append(f"capture.json: top-level key {key!r} is new")
    for key in sorted(set(committed) - set(fresh)):
        out.append(f"capture.json: top-level key {key!r} is gone")

    before, after = _http(committed), _http(fresh)
    for key in sorted(set(after) - set(before)):
        out.append(f"GET {key}: new (the server answers it; the demo does not have it)")
    for key in sorted(set(before) - set(after)):
        out.append(f"GET {key}: gone (the demo has it; the capture no longer asks for it)")
    for key in sorted(set(before) & set(after)):
        if before[key]["status"] != after[key]["status"]:
            out.append(f"GET {key}: status {before[key]['status']} -> {after[key]['status']}")
        out.extend(f"GET {key} {line}" for line in compare(before[key]["shape"], after[key]["shape"]))

    for group, label in (("sockets", "socket"), ("events", "event")):
        old_group, new_group = committed.get(group) or {}, fresh.get(group) or {}
        for name in sorted(set(new_group) - set(old_group)):
            out.append(f"{label} {name}: new")
        for name in sorted(set(old_group) - set(new_group)):
            out.append(f"{label} {name}: gone")
        for name in sorted(set(old_group) & set(new_group)):
            was, now = _frames(old_group[name]), _frames(new_group[name])
            for t in sorted(set(now) - set(was)):
                out.append(f"{label} {name} frame {t!r}: new")
            for t in sorted(set(was) - set(now)):
                out.append(f"{label} {name} frame {t!r}: gone")
            for t in sorted(set(was) & set(now)):
                out.extend(f"{label} {name} frame {t!r} {line}" for line in compare(was[t], now[t]))

    for entry in sorted(_eink(fresh) - _eink(committed), key=str):
        out.append(f"e-ink {entry[0]}: new")
    for entry in sorted(_eink(committed) - _eink(fresh), key=str):
        out.append(f"e-ink {entry[0]}: gone")
    return out


ADVICE = ("The in-browser demo would show the product as it was. Run scripts/demo-capture.sh "
          "and commit frontend/demo/fixtures/ (capture.json and eink/).")


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__)
        return 2
    committed_path, fresh_path = Path(argv[1]), Path(argv[2])
    committed = json.loads(committed_path.read_text(encoding="utf-8"))
    fresh = json.loads(fresh_path.read_text(encoding="utf-8"))
    missing = [e["file"] for e in committed.get("eink") or []
               if isinstance(e, dict) and not (committed_path.parent / e.get("file", "")).is_file()]
    found = drift(committed, fresh) + [f"e-ink {f}: listed but not committed" for f in missing]
    if not found:
        print(f"demo drift: none ({len(fresh.get('http') or {})} answers, "
              f"{len(fresh.get('sockets') or {})} sockets, {len(fresh.get('events') or {})} events "
              f"compared with {committed_path})")
        return 0
    print(f"demo drift: {committed_path} no longer matches what the server answers "
          f"({len(found)} difference(s)):")
    for line in found:
        print(f"  {line}")
    print(ADVICE)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
