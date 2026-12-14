"""A TV's slideshow by the photo rules (#240, from #161).

A TV draws its own slideshow from a plain list of picture refs in its bundle
(tv/tv_api.py `bundle_for`), so until now it took the rules' filters and
nothing else. This puts the list in the order the rules ask for, the way a
wall's manifest is (api/photos.py `arrange`), and says how to walk it:

- **Favor recent**: the same weighted shuffle, new each day.
- **On this day** and **Birthdays**: today's memories from the TV's own
  collection first, each with its line ("On this day · 2021"), sent as the
  facts the TV words in its own language (pictures/captions.py).
- **Kids' drawings** (pictures/drawings.py): spread among the photos, each
  with whose it is and when, and shown whole.
- **No repeats**: the TV app remembers what it showed and skips it until
  every picture has had its turn (it keeps the memory itself, so it holds
  with the server out of reach). The server only says the rule is on.

With none of them on, the list and the TV are exactly as they were.
"""

from __future__ import annotations

import datetime
from typing import Any

from homeframe.pictures import captions as said
from homeframe.pictures import drawings, rules


def memory_words(memory: dict[str, Any]) -> str:
    """A memory's line in English (the walls word their own; a TV app that
    knows the facts words them in its language)."""
    return said.words(said.rule_memory(memory))


def arrange(refs: list[str], shapes: dict[str, dict[str, Any] | None],
            photo_rules: rules.PhotoRules, *, today: datetime.date, salt: str,
            birthdays: dict[str, str] | None = None, who: dict[str, str] | None = None,
            ) -> tuple[list[str], dict[str, dict[str, Any]], dict[str, Any]]:
    """(the refs in order, what the caption says for the ones that have one
    (pictures/captions.py: `words` makes the English line), how the TV
    walks them: `{"no_repeats", "ordered", "whole": [refs shown uncropped]}`).

    `who`: ref -> whose drawing it is. `ordered` tells the TV the order is
    the server's (it starts at the top, not somewhere of its own choosing)."""
    refs = list(dict.fromkeys(refs))
    listed = set(refs)
    who = {ref: by for ref, by in (who or {}).items() if ref in listed}
    photos = [{"id": ref.replace("/", "_", 1)} for ref in refs if ref not in who]
    drawn = [ref for ref in refs if ref in who]
    captions: dict[str, dict[str, Any]] = {}
    ordered = False
    if photo_rules.favor_recent:
        photos, ordered = rules.favoring_recent(photos, shapes, today, salt), True
    elif photo_rules.leads or drawn:
        # A day's own shuffle under the memories and between the drawings.
        photos = rules.shuffled(photos, salt)
    if photo_rules.leads:
        photos = rules.with_memories(photos, shapes, photo_rules, today, birthdays)
        for entry in photos:
            if "memory" in entry:
                captions[rules.ref_of(entry)] = said.rule_memory(entry["memory"])
                ordered = True
    out = [rules.ref_of(entry) for entry in photos]
    if drawn:
        drawn = [rules.ref_of(e) for e in rules.shuffled(
            [{"id": ref.replace("/", "_", 1)} for ref in drawn], salt)]
        for ref in drawn:
            captions[ref] = said.drawing(who[ref], drawings.month_of(shapes.get(ref)))
        out, ordered = drawings.weave(out, drawn), True
    return out, captions, {"no_repeats": bool(photo_rules.no_repeats), "ordered": ordered,
                           "whole": drawn}
