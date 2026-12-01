"""The theme library and who wears what.

Shipped themes (catalog/*.json) are finished and read-only: editing one is
refused, and "Customise" forks it into a custom theme ("Bloom (custom)") kept
in the `themes` collection with its origin, so it can be compared with and
reverted to the original. An update to a shipped theme never touches a fork;
the fork says when its original changed (`original_changed`).

Who wears what is one record (`theme_assignments`): the house's theme, and
any room's or screen's own, with the theme each replaced so one click puts it
back (kept 30 days). A screen wears its own, else its room's, else the
house's: the one inheritance rule of §8.1.

A screen is a panel (its id) or a TV ("tv:<tv id>", `tv_screen`): the TVs
live in their own store with their own ids, so their assignments carry the
prefix and cannot meet a panel's. A TV's room is its own `room` (one of the
house's rooms, the walls' list), so a room's theme reaches its TVs too.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import time
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from homeframe.core.logging import get_logger
from homeframe.models.appearance import Appearance
from homeframe.storage.json_store import Edit, JsonCollection, RecordNotFound, StorageError
from homeframe.themes import color as C
from homeframe.themes.derive import compile_theme
from homeframe.themes.schema import STAGES, Theme

log = get_logger(__name__)

CATALOG = Path(__file__).parent / "catalog"
#: The catalog's order in the gallery (the comps' order).
ORDER = (
    "artifact",
    "bloom",
    "paper",
    "cinema",
    "clear",
    "mono",
    "linen",
    "playroom",
    "seasons",
    "instrument",
    "night-hotel",
)
DEFAULT = "artifact"
ASSIGNMENTS_ID = "theme_assignments"
REVERT_DAYS = 30
TV_SCREEN = "tv:"
Scope = Literal["house", "room", "screen"]


class ThemeError(ValueError):
    """A request about themes that cannot be done; the message is for people."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def tv_screen(tv_id: str) -> str:
    """A TV's key among the screens' assignments."""
    return f"{TV_SCREEN}{tv_id}"


def _hash(data: dict) -> str:
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()[:16]


@lru_cache(maxsize=1)
def shipped() -> dict[str, tuple[Theme, str]]:
    out: dict[str, tuple[Theme, str]] = {}
    for path in sorted(CATALOG.glob("*.json")):
        raw = json.loads(path.read_text())
        theme = Theme.model_validate(raw)
        out[theme.id] = (theme, _hash(theme.dump()))
    return out


def _design(theme: Theme) -> dict:
    """The parts of a theme a fork can change and revert: not its id or name."""
    d = theme.dump()
    return {k: d[k] for k in ("tokens", "variants", "devices", "photo") if k in d}


def _diff(a: Any, b: Any, path: str = "") -> list[dict]:
    if isinstance(a, dict) and isinstance(b, dict):
        out: list[dict] = []
        for k in sorted(set(a) | set(b)):
            out += _diff(a.get(k), b.get(k), f"{path}.{k}" if path else k)
        return out
    return [] if a == b else [{"path": path, "original": a, "custom": b}]


class ThemeService:
    def __init__(self, themes: JsonCollection, config: JsonCollection) -> None:
        self._col = themes
        self._config = config
        self._compiled: dict[str, tuple[str, dict]] = {}
        self._tv: dict[str, tuple[tuple[str, str | None], dict]] = {}

    # --- the library ----------------------------------------------------------
    def _custom(self) -> dict[str, dict]:
        out = {}
        for rec in self._col.list_all():
            try:
                Theme.model_validate(rec["theme"])
            except Exception:  # noqa: BLE001 - a broken record is skipped, not fatal
                log.warning("theme_record_invalid", id=rec.get("id"))
                continue
            out[rec["id"]] = rec
        return out

    def get(self, theme_id: str) -> Theme | None:
        if theme_id in shipped():
            return shipped()[theme_id][0]
        try:
            rec = self._col.get(theme_id)
        except (RecordNotFound, StorageError):
            return None
        # A stored theme that no longer validates (a later schema, a restored
        # backup, a hand edit) is no theme: whoever wore it falls back to the
        # room's, the house's, then the default, rather than failing hello.
        try:
            return Theme.model_validate(rec["theme"])
        except Exception:  # noqa: BLE001
            log.warning("theme_record_invalid", id=theme_id)
            return None

    def _record(self, theme_id: str) -> dict:
        try:
            return self._col.get(theme_id)
        except RecordNotFound:
            raise ThemeError(f"There is no theme {theme_id!r}.", 404) from None

    def is_shipped(self, theme_id: str) -> bool:
        return theme_id in shipped()

    def describe(self, theme_id: str) -> dict:
        """A theme as the admin lists it: the file, where it came from, its
        contrast, and what a screen would be sent."""
        from homeframe.themes.contrast import check

        theme = self.get(theme_id)
        if theme is None:
            raise ThemeError(f"There is no theme {theme_id!r}.", 404)
        out = {
            "theme": theme.dump(),
            "shipped": self.is_shipped(theme_id),
            "origin": None,
            "contrast": check(theme).as_dict(),
            "compiled": self.compiled(theme_id),
        }
        if not out["shipped"]:
            rec = self._col.get(theme_id)
            origin = rec.get("origin") or {}
            base = shipped().get(origin.get("from") or "")
            out["origin"] = {
                **origin,
                "original_changed": bool(base and origin.get("hash") != base[1]),
                "original_name": base[0].name if base else None,
            }
            out["revision"] = rec.get("revision")
        return out

    def list(self) -> list[dict]:
        rows = []
        ids = [i for i in ORDER if i in shipped()] + sorted(i for i in shipped() if i not in ORDER)
        custom = self._custom()
        for theme_id in ids + sorted(custom):
            theme = self.get(theme_id)
            if theme is None:
                continue
            c = self.compiled(theme_id)
            rows.append(
                {
                    "id": theme.id,
                    "name": theme.name,
                    "description": theme.description,
                    "shipped": theme_id in shipped(),
                    "from": (custom.get(theme_id, {}).get("origin") or {}).get("from"),
                    "swatch": {
                        s: {
                            k: c["stages"][s][v]
                            for k, v in (
                                ("paper", "--hd-bg"),
                                ("card", "--hd-surface"),
                                ("ink", "--hd-text"),
                                ("accent", "--hd-accent"),
                            )
                        }
                        for s in STAGES
                    },
                    "attrs": c["attrs"],
                    # What a TV takes of it (themes/tv.py): its arrangement, and
                    # whether it keeps the photo.
                    "tv": {
                        "layout": theme.devices.tv.layout or theme.variants.layout,
                        "window": theme.variants.window,
                        "look": theme.variants.tv_look,
                    },
                    "notes": theme.notes.model_dump(),
                }
            )
        return rows

    def compiled(self, theme_id: str) -> dict:
        theme = self.get(theme_id)
        if theme is None:
            raise ThemeError(f"There is no theme {theme_id!r}.", 404)
        key = _hash(theme.dump())
        hit = self._compiled.get(theme_id)
        if hit and hit[0] == key:
            return hit[1]
        out = compile_theme(theme)
        self._compiled[theme_id] = (key, out)
        return out

    def _new_id(self, base: str) -> str:
        stem = f"{base}-custom"[:44]
        candidate, n = stem, 2
        while candidate in shipped() or self._col.exists(candidate):
            candidate, n = f"{stem}-{n}", n + 1
        return candidate

    def fork(self, theme_id: str, *, name: str | None = None) -> Theme:
        """Customise: a copy that can be edited, named "<Name> (custom)"."""
        source = self.get(theme_id)
        if source is None:
            raise ThemeError(f"There is no theme {theme_id!r}.", 404)
        root = (
            theme_id
            if self.is_shipped(theme_id)
            else ((self._col.get(theme_id).get("origin") or {}).get("from") or theme_id)
        )
        base = shipped().get(root)
        data = source.dump()
        data["id"] = self._new_id(root)
        data["name"] = (name or f"{base[0].name if base else source.name} (custom)")[:60]
        data["author"] = ""
        theme = Theme.model_validate(data)
        self._col.put(
            theme.id,
            {
                "id": theme.id,
                "theme": theme.dump(),
                "origin": {
                    "kind": "fork",
                    "from": root,
                    "hash": base[1] if base else None,
                    "at": int(time.time()),
                },
            },
        )
        log.info("theme_forked", source=theme_id, id=theme.id)
        return theme

    def save(self, theme: Theme, *, edit: Edit | None = None) -> Theme:
        if self.is_shipped(theme.id):
            raise ThemeError(
                f"{theme.name} is a shipped theme and stays as it is. "
                "Customize makes a copy you can change.",
                403,
            )
        try:
            rec = self._col.get(theme.id)
        except (RecordNotFound, StorageError):
            raise ThemeError(f"There is no custom theme {theme.id!r}.", 404) from None
        self._col.put(theme.id, {**rec, "theme": theme.dump()}, edit=edit)
        self._compiled.pop(theme.id, None)
        return theme

    def origins(self) -> dict[str, dict]:
        """Where each custom theme came from (a fork, a file, the gallery)."""
        return {tid: dict(rec.get("origin") or {}) for tid, rec in self._custom().items()}

    def install(self, theme: Theme, *, origin: dict, replace: bool = False) -> Theme:
        """A theme from a shared file, beside the others: a custom theme that
        keeps where it came from. `replace` puts it over the custom theme with
        its id; a shipped theme is never replaced, and nothing is overwritten
        unasked."""
        if self.is_shipped(theme.id):
            raise ThemeError(f"{theme.name} is a shipped theme and stays as it is.", 409)
        exists = self._col.exists(theme.id)
        if exists and not replace:
            raise ThemeError(f"There is already a theme {theme.id!r}.", 409)
        if replace and not exists:
            raise ThemeError(f"There is no custom theme {theme.id!r} to replace.", 404)
        self._col.put(theme.id, {"id": theme.id, "theme": theme.dump(), "origin": origin})
        self._compiled.pop(theme.id, None)
        log.info("theme_installed", id=theme.id, replace=replace)
        return theme

    def revert_to_original(self, theme_id: str) -> Theme:
        if self.is_shipped(theme_id):
            raise ThemeError("A shipped theme is already the original.", 400)
        rec = self._record(theme_id)
        base = shipped().get((rec.get("origin") or {}).get("from") or "")
        if not base:
            raise ThemeError(
                "This theme was not made from a shipped one, "
                "so there is no original to go back to.",
                400,
            )
        data = {k: v for k, v in rec["theme"].items() if k != "photo"}
        data.update(_design(base[0]))
        theme = Theme.model_validate(data)
        self._col.put(
            theme_id, {**rec, "theme": theme.dump(), "origin": {**rec["origin"], "hash": base[1]}}
        )
        self._compiled.pop(theme_id, None)
        return theme

    def compare(self, theme_id: str) -> list[dict]:
        if self.is_shipped(theme_id):
            return []
        rec = self._record(theme_id)
        base = shipped().get((rec.get("origin") or {}).get("from") or "")
        if not base:
            return []
        return _diff(_design(base[0]), _design(Theme.model_validate(rec["theme"])))

    def delete(self, theme_id: str) -> None:
        if self.is_shipped(theme_id):
            raise ThemeError("A shipped theme cannot be deleted.", 403)
        if self.get(theme_id) is None:
            raise ThemeError(f"There is no theme {theme_id!r}.", 404)
        a = self.assignments()
        users = (
            ([("house", None)] if a["house"] == theme_id else [])
            + [("room", r) for r, t in a["rooms"].items() if t == theme_id]
            + [("screen", s) for s, t in a["screens"].items() if t == theme_id]
        )
        if users:
            raise ThemeError("Screens are wearing this theme. Choose another for them first.", 409)
        self._col.delete(theme_id)

    # --- who wears what -------------------------------------------------------
    def assignments(self) -> dict:
        try:
            rec = self._config.get(ASSIGNMENTS_ID)
        except RecordNotFound:
            rec = None
        except StorageError:
            # Not "no record": the defaults are served for now, said loudly.
            log.exception("theme_assignments_unreadable")
            rec = None
        rec = dict(rec or {})
        rec.setdefault("house", DEFAULT)
        rec.setdefault("rooms", {})
        rec.setdefault("screens", {})
        rec.setdefault("history", [])
        return rec

    def _store(self, rec: dict) -> None:
        cutoff = time.time() - REVERT_DAYS * 86400
        rec["history"] = [h for h in rec.get("history", []) if h.get("at", 0) >= cutoff][-50:]
        rec["id"] = ASSIGNMENTS_ID
        self._config.put(ASSIGNMENTS_ID, rec)

    def assign(self, scope: Scope, theme_id: str | None, target: str | None = None) -> dict:
        if theme_id is not None and self.get(theme_id) is None:
            raise ThemeError(f"There is no theme {theme_id!r}.", 404)
        a = self.assignments()
        if scope == "house":
            if theme_id is None:
                raise ThemeError("The house always wears a theme.")
            previous = a["house"]
            a["house"] = theme_id
        else:
            if not target:
                raise ThemeError(f"Say which {scope}.")
            book = a["rooms" if scope == "room" else "screens"]
            previous = book.get(target)
            if theme_id is None:
                book.pop(target, None)
            else:
                book[target] = theme_id
        if previous != theme_id:
            a["history"].append(
                {
                    "scope": scope,
                    "target": target,
                    "previous": previous,
                    "theme": theme_id,
                    "at": int(time.time()),
                }
            )
        self._store(a)
        log.info("theme_assigned", scope=scope, target=target, theme=theme_id, previous=previous)
        return a

    def last_change(self, scope: Scope, target: str | None = None) -> dict | None:
        for h in reversed(self.assignments()["history"]):
            if h["scope"] == scope and h.get("target") == target:
                return h
        return None

    def revert(self, scope: Scope, target: str | None = None) -> dict:
        """One click back to what this house, room or screen wore before."""
        h = self.last_change(scope, target)
        if h is None:
            raise ThemeError("There is nothing to go back to.", 409)
        previous = h["previous"]
        if previous is not None and self.get(previous) is None:
            previous = DEFAULT if scope == "house" else None
        a = self.assign(scope, previous, target)
        # The undo is not itself something to undo, and the change it undid is
        # spent: a second click goes one further back.
        if (
            a["history"]
            and a["history"][-1].get("theme") == previous
            and a["history"][-1].get("scope") == scope
        ):
            a["history"].pop()
        a["history"] = [x for x in a["history"] if x != h]
        self._store(a)
        return a

    def resolve(self, *, panel_id: str | None, room_id: str | None) -> str:
        a = self.assignments()
        for candidate in (
            a["screens"].get(panel_id or ""),
            a["rooms"].get(room_id or ""),
            a["house"],
            DEFAULT,
        ):
            if candidate and self.get(candidate) is not None:
                return candidate
        return DEFAULT

    def for_panel(self, *, panel_id: str | None, room_id: str | None) -> dict:
        return self.compiled(self.resolve(panel_id=panel_id, room_id=room_id))

    def for_tv(self, *, tv_id: str, room_id: str | None, today: date | None = None) -> dict | None:
        """The compact world a TV wears (themes/tv.py): its own theme
        ("tv:<id>"), else its room's, else the house's. None for a theme whose
        TVs keep the app's own look (tv_look "app"): a TV sent no world draws
        exactly as it did before themes."""
        from homeframe.themes.tv import season_of, tv_world

        theme_id = self.resolve(panel_id=tv_screen(tv_id), room_id=room_id)
        theme = self.get(theme_id)
        if theme is None:  # pragma: no cover - resolve returns a theme that exists
            theme_id, theme = DEFAULT, shipped()[DEFAULT][0]
        if theme.variants.tv_look == "app":
            return None
        today = today or date.today()
        key = (_hash(theme.dump()), season_of(today) if theme.tokens.seasons else None)
        hit = self._tv.get(theme_id)
        if hit and hit[0] == key:
            return hit[1]
        out = tv_world(theme, today=today)
        self._tv[theme_id] = (key, out)
        return out

    # --- migration --------------------------------------------------------------
    def adopt_appearance(self, appearance: Appearance, *, existing: bool = True) -> str | None:
        """Once: the house keeps the look it has.

        A house that already had screens (`existing`) adopts the shipped theme
        closest to what they drew (`current_look`): the theme of the face it
        wore. Where what the screens drew differs from that theme in anything
        a theme can say, the house wears a fork of it named "Your current
        look" carrying those differences, so nothing on any screen changes
        until someone picks another theme. A new house starts on the shipped
        theme of its face (the default)."""
        try:
            self._config.get(ASSIGNMENTS_ID)
            return None
        except RecordNotFound:
            pass
        # (a StorageError propagates: an unreadable record is never overwritten)
        face = appearance.face if appearance.face in shipped() else DEFAULT
        base = shipped()[face][0]
        chosen = face
        look = current_look(appearance, base) if existing else base
        if _design(look) != _design(base):
            made: str | None = None
            try:
                theme = self.fork(face, name=CURRENT_LOOK)
                made = theme.id
                data = theme.dump()
                data.update(_design(look))
                data["description"] = (
                    f"What the screens showed before themes: {base.name} with this "
                    "house's own colors and menus, and the TVs' own look."
                )[:300]
                theme = Theme.model_validate(data)
                self.save(theme)
                chosen = theme.id
            except Exception:  # noqa: BLE001 - the shipped face, never a half-made fork
                log.exception("themes_adopt_fork_failed", face=face)
                if made:
                    with contextlib.suppress(Exception):
                        self._col.delete(made)
                chosen = face
        self._store({"house": chosen, "rooms": {}, "screens": {}, "history": []})
        log.info("themes_adopted", face=appearance.face, theme=chosen, existing=existing)
        return chosen


#: The fork a house that had screens before themes wears (adopt_appearance).
CURRENT_LOOK = "Your current look"

#: What a face's stylesheet drew at each stage before themes, where that is
#: not the shipped theme's own stage (measured on the last stylesheet before
#: themes, 2d0b0ae2): the stage it took its palette from, and any colours of
#: its own ("night_ink": the house's night ink).
#:  - Bloom had no night palette: a night board kept its evening one.
#:  - Artifact's window boards were dark all day (the theme's evening), with
#:    an ember glow in the evening and a night palette whose text was the
#:    house's night ink.
_BEFORE: dict[str, dict[str, dict[str, str]]] = {
    "bloom": {"night": {"from": "evening"}},
    "artifact": {
        "day": {"from": "evening"},
        "resting": {"from": "evening"},
        "evening": {"from": "evening", "paper": "#241816", "paper_2": "#201615"},
        "night": {
            "from": "evening",
            "paper": "#05070c",
            "paper_2": "#050608",
            "card": "#0c0e11",
            "card_2": "#121519",
            "card_raised": "#101317",
            "ink": "night_ink",
            "dim": "#707a86",
        },
    },
}


def current_look(appearance: Appearance, base: Theme) -> Theme:
    """What the screens drew before themes, as a theme: `base` (the shipped
    theme of the face they wore) with every difference the theme format can
    carry. Before themes:
      - a board was always drawn over its pictures (window "photos");
      - its sheets, menus and overlays were the window's own neutral glass,
        its house glyphs amber (sheets "window");
      - the TVs wore the TV app's own look: its accent and focus ring, its
        typeface and menus (tv_look "app");
      - the house's accents (light stages: accent_light, dark: accent_dark),
        and its night ink on the night face;
      - motion at the runtime's own calm pace;
      - a face's palette at night as its stylesheet had it (_BEFORE_STAGE).
    Every colour is set only where it differs from `base`'s, so a fork shows
    only real changes in Compare with original."""
    data = base.dump()
    tokens, variants = data["tokens"], data["variants"]
    variants["window"] = "photos"
    variants["sheets"] = "window"
    variants["tv_look"] = "app"
    tokens["motion"] = "calm"
    stages = tokens["stages"]
    shipped_stages = {k: dict(v) for k, v in stages.items()}
    for stage, before in _BEFORE.get(base.id, {}).items():
        s = dict(shipped_stages[before["from"]])
        if before["from"] != stage:
            # the border and rule were the source's ink at its alpha: keep them so
            s.setdefault("border", C.with_alpha(s["ink"], 0.12))
        for key, value in before.items():
            if key != "from":
                s[key] = C.from_hex(appearance.night_ink if value == "night_ink" else value)
        stages[stage] = s
    day_dark = C.is_dark(stages["day"]["paper"])
    for name, s in stages.items():
        want = (
            appearance.accent_dark
            if (name in ("evening", "night") or day_dark)
            else appearance.accent_light
        )
        if C.hex_of(s["accent"]) != want.lower():
            s["accent"] = C.from_hex(want)
            s.pop("accent_text", None)
    night_text = C.hex_of(stages["night"]["ink"])
    if appearance.night_ink.lower() != night_text:
        tokens["night_ink"] = C.from_hex(appearance.night_ink)
    return Theme.model_validate(data)
