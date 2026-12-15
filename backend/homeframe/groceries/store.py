"""What the house has told Homeframe about its groceries, and the aisle
grouping kept beside each list.

One record in the config collection:

- `staples`: what the house always has (shown unticked on the review sheet).
- `aisle_order`: the order this house's store has its aisles in.
- `overrides`: an item moved to another aisle, remembered by what it is.
- `last_list`: the list ingredients were last sent to.
- `lists`: per list, `grouping` ("auto", "on" or "off"), `fed` (it has
  received a meal's ingredients) and `items` (the aisle of each item sent,
  by what it is).

The grouping lives here for every kind of list (Home Assistant's, Homeframe's
own, one kept in a task manager): none of them has sections, so the list
itself stays a flat list other apps read as before, written in aisle order,
and Homeframe's own views read the aisles from here.
"""

from __future__ import annotations

from typing import Any

from homeframe.groceries.aisles import (
    AISLES,
    aisle_for,
    aisle_of_label,
    item_key,
    normal_order,
)
from homeframe.groceries.parse import DEFAULT_STAPLES
from homeframe.storage.json_store import JsonCollection, RecordNotFound

RECORD_ID = "groceries"
SCHEMA_VERSION = 1
GROUPING_MODES = ("auto", "on", "off")
MAX_STAPLES = 100
MAX_OVERRIDES = 500
MAX_LIST_ITEMS = 400
MAX_LISTS = 50


def _clean_staples(value: object) -> list[str]:
    if not isinstance(value, list):
        return list(DEFAULT_STAPLES)
    out: list[str] = []
    for item in value:
        word = " ".join(str(item).split()).lower()[:60]
        if word and word not in out:
            out.append(word)
    return out[:MAX_STAPLES]


def _aisle_map(value: object, limit: int) -> dict[str, str]:
    if not isinstance(value, dict):
        return {}
    pairs = [(str(k), v) for k, v in value.items() if v in AISLES and k]
    # The newest are kept: a dict keeps the order things were written in.
    return dict(pairs[-limit:])


class GroceryStore:
    def __init__(self, collection: JsonCollection) -> None:
        self._col = collection

    def _record(self) -> dict[str, Any]:
        try:
            return self._col.get(RECORD_ID)
        except RecordNotFound:
            return {}

    def _lists(self, record: dict[str, Any]) -> dict[str, dict[str, Any]]:
        lists = record.get("lists")
        out: dict[str, dict[str, Any]] = {}
        for list_id, entry in (lists.items() if isinstance(lists, dict) else []):
            if not isinstance(entry, dict):
                continue
            mode = entry.get("grouping")
            out[str(list_id)] = {
                "grouping": mode if mode in GROUPING_MODES else "auto",
                "fed": bool(entry.get("fed")),
                "items": _aisle_map(entry.get("items"), MAX_LIST_ITEMS),
            }
        return out

    def read(self) -> dict[str, Any]:
        record = self._record()
        return {
            "staples": _clean_staples(record.get("staples")),
            "aisle_order": normal_order(record.get("aisle_order")),
            "overrides": _aisle_map(record.get("overrides"), MAX_OVERRIDES),
            "last_list": str(record.get("last_list") or ""),
            "lists": self._lists(record),
        }

    def _write(self, state: dict[str, Any]) -> dict[str, Any]:
        lists = dict(list(state["lists"].items())[-MAX_LISTS:])
        self._col.put(RECORD_ID, {**state, "lists": lists, "id": RECORD_ID,
                                  "schema_version": SCHEMA_VERSION})
        return self.read()

    def public(self) -> dict[str, Any]:
        """The settings a screen or the admin reads (no per-item data)."""
        state = self.read()
        return {
            "aisles": list(AISLES),
            "staples": state["staples"],
            "aisle_order": state["aisle_order"],
            "lists": {
                list_id: {"grouping": entry["grouping"], "fed": entry["fed"]}
                for list_id, entry in state["lists"].items()
            },
        }

    def save_settings(
        self, *, staples: list[str] | None = None, aisle_order: list[str] | None = None,
        grouping: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Absent parts keep what is stored."""
        state = self.read()
        if staples is not None:
            state["staples"] = _clean_staples(staples)
        if aisle_order is not None:
            state["aisle_order"] = normal_order(aisle_order)
        for list_id, mode in (grouping or {}).items():
            if mode in GROUPING_MODES:
                entry = state["lists"].setdefault(
                    list_id, {"grouping": "auto", "fed": False, "items": {}})
                entry["grouping"] = mode
        self._write(state)
        return self.public()

    # --- a list's aisles --------------------------------------------------------

    def record_added(self, list_id: str, items: list[dict], *, remember: bool = True) -> None:
        """Meal ingredients went onto `list_id`: `items` are `{text, key, aisle}`.

        The list now counts as fed (its views group by aisle unless turned
        off), each item's aisle is kept beside the list, and an aisle the
        sender chose over the map's is remembered for the next shop.
        """
        state = self.read()
        entry = state["lists"].pop(list_id, None) or {"grouping": "auto", "fed": False,
                                                      "items": {}}
        entry["fed"] = True
        for item in items:
            aisle = item.get("aisle")
            if aisle not in AISLES:
                continue
            written = item_key(str(item.get("text") or ""))
            if written:
                entry["items"].pop(written, None)
                entry["items"][written] = aisle
            key = str(item.get("key") or written)
            if key and aisle != aisle_for(key, state["overrides"]):
                state["overrides"].pop(key, None)
                state["overrides"][key] = aisle
        entry["items"] = _aisle_map(entry["items"], MAX_LIST_ITEMS)
        state["lists"][list_id] = entry
        if remember:
            state["last_list"] = list_id
        self._write(state)

    def move(self, list_id: str, summary: str, aisle: str) -> None:
        """An item put in another aisle on a screen: remembered for this list
        and for the next time the item is added anywhere."""
        if aisle not in AISLES:
            raise ValueError(f"Not an aisle: {aisle!r}")
        key = item_key(summary)
        if not key:
            return
        state = self.read()
        state["overrides"].pop(key, None)
        state["overrides"][key] = aisle
        entry = state["lists"].get(list_id)
        if entry is not None:
            entry["items"].pop(key, None)
        self._write(state)

    def grouped(self, list_id: str) -> bool:
        entry = self.read()["lists"].get(list_id)
        if entry is None:
            return False
        return entry["grouping"] == "on" or (entry["grouping"] == "auto" and entry["fed"])

    def annotate(self, list_id: str, items: list[dict]) -> dict[str, Any] | None:
        """The aisles of a list's items, when the list is grouped; else None
        (and the list reads exactly as it did before this feature).

        An item added by hand or by voice has no entry beside the list: its
        aisle comes from the same map, by what it is called.
        """
        state = self.read()
        entry = state["lists"].get(list_id)
        on = entry is not None and (
            entry["grouping"] == "on" or (entry["grouping"] == "auto" and entry["fed"]))
        if not on:
            return None
        for item in items:
            item["aisle"] = _aisle_of(state, entry, str(item.get("summary") or ""))
        return {"aisles": state["aisle_order"]}

    def by_aisle(self, list_id: str, texts: list[str],
                 labels: list[str] | None = None) -> list[dict[str, Any]]:
        """A list's items under their aisles, in the house's order, whether or
        not its views are grouped: the list as it is shopped, for sharing.
        Each item keeps its place within its aisle; an empty aisle is left out.

        `labels`: each item's Mealie label, for a Mealie list (#136). A label
        that names an aisle ("Produce", "Frozen Foods") puts the item there;
        one of the house's own ("Costco") is a heading of its own, as
        `{aisle: "other", label, items}`, just before "Other"."""
        return [{key: value if key != "items" else [text for _index, text in value]
                 for key, value in group.items()}
                for group in self._groups(list_id, texts, labels)]

    def shop_order(self, list_id: str, texts: list[str],
                   labels: list[str] | None = None) -> list[int]:
        """The order a list's items are shopped in, as their indexes in
        `texts`: what "Sort by aisle" writes back to the list."""
        return [index for group in self._groups(list_id, texts, labels)
                for index, _text in group["items"]]

    def _groups(self, list_id: str, texts: list[str],
                labels: list[str] | None) -> list[dict[str, Any]]:
        state = self.read()
        entry = state["lists"].get(list_id)
        groups: dict[str, list[tuple[int, str]]] = {aisle: [] for aisle in state["aisle_order"]}
        own: dict[str, list[tuple[int, str]]] = {}
        for index, text in enumerate(texts):
            words = " ".join(str(text).split())
            if not words:
                continue
            label = " ".join(str(labels[index]).split())[:60] if (
                labels and index < len(labels) and labels[index]) else ""
            key = item_key(words)
            aisle = state["overrides"].get(key)
            if aisle is None and label:
                aisle = aisle_of_label(label)
                if aisle is None:
                    own.setdefault(label, []).append((index, words))
                    continue
            groups.setdefault(aisle or _aisle_of(state, entry, words), []).append((index, words))
        out: list[dict[str, Any]] = []
        for aisle, items in groups.items():
            if aisle == "other":
                out += [{"aisle": "other", "label": name, "items": mine}
                        for name, mine in own.items()]
            if items:
                out.append({"aisle": aisle, "items": items})
        return out


def _aisle_of(state: dict[str, Any], entry: dict[str, Any] | None, summary: str) -> str:
    """An item's aisle: the house's own choice, then the one it was sent to
    this list with, then the built-in map, by what it is called."""
    key = item_key(summary)
    return (
        state["overrides"].get(key)
        or (entry["items"].get(key) if entry else None)
        or aisle_for(key)
    )
