"""ASS/SSA subtitles as WebVTT, keeping what WebVTT can say (#242).

ASS is a typesetting format: fonts, colors, outlines, exact positions,
rotation, animation, karaoke, vector drawings. A browser's own subtitle
drawing (a `<track>` of WebVTT) does none of that, and drawing it properly
needs a renderer of its own (libass). This is the honest part that needs no
renderer:

- the words and their times, in order, with the line breaks (`\\N`) kept;
- *italic*, **bold** and underline, from the line's style and from its
  override tags (`{\\i1}`), as WebVTT's `<i>`, `<b>` and `<u>`;
- top, middle or bottom of the picture, from the style's alignment, an
  `\\an` (or old `\\a`) tag, or the height of a `\\pos`/`\\move`;
- every other override tag is dropped without a trace, comments in braces
  too, and so is anything drawn (`{\\p1}m 0 0 l 100 0 ...`): those are
  shapes, not words;
- a line repeated at the same moment (one layer per outline or shadow, as
  typesetters do) is said once.

Left out, and a viewer may notice on heavily typeset releases: fonts, sizes,
colors, left/right placement, exact positions (a sign's translation lands at
the top, middle or bottom, not on the sign), fades and karaoke timing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

#: The fields of an event's line where the file does not say.
_EVENT_FIELDS = (
    "layer", "start", "end", "style", "name", "marginl", "marginr", "marginv", "effect", "text"
)
_TIME = re.compile(r"^\s*(\d+):(\d{1,2}):(\d{1,2})(?:[.:](\d{1,3}))?\s*$")
_BLOCK = re.compile(r"\{([^}]*)\}")
#: An animation's own tags are not the line's: `\t(\i1)` is not italic.
_TRANSFORM = re.compile(r"\\t\s*\([^)]*\)?")
_PLACE = re.compile(r"^(?:pos|move)\s*\(\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)")
#: Where a cue sits: WebVTT's settings for the top and the middle. The top is
#: a little way down, clear of the picture's edge.
_SETTINGS = {"top": " line:10%", "middle": " line:50%", "bottom": ""}
#: More cues than this is a typesetting script, not something to read.
MAX_CUES = 20_000


class NotAss(ValueError):
    """Not an ASS/SSA script: it has no `[Events]`."""


@dataclass(frozen=True)
class _Look:
    bold: bool = False
    italic: bool = False
    underline: bool = False
    place: str = "bottom"


def _numpad(value: int) -> str | None:
    """ASS alignment, as on a number pad: 1-3 bottom, 4-6 middle, 7-9 top."""
    if 1 <= value <= 3:
        return "bottom"
    if 4 <= value <= 6:
        return "middle"
    if 7 <= value <= 9:
        return "top"
    return None


def _legacy(value: int) -> str | None:
    """SSA's older numbering: 1-3 bottom, 5-7 top, 9-11 middle."""
    if 1 <= value <= 3:
        return "bottom"
    if 5 <= value <= 7:
        return "top"
    if 9 <= value <= 11:
        return "middle"
    return None


def _int(text: str, default: int = 0) -> int:
    try:
        return int(float(text.strip()))
    except ValueError:
        return default


def _seconds(text: str) -> float | None:
    match = _TIME.match(text)
    if not match:
        return None
    hours, minutes, seconds, fraction = match.groups()
    part = int((fraction or "0").ljust(3, "0")) / 1000
    return int(hours) * 3600 + int(minutes) * 60 + int(seconds) + part


def _stamp(seconds: float) -> str:
    whole = max(0, round(seconds * 1000))
    hours, rest = divmod(whole, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    return f"{hours:02d}:{minutes:02d}:{rest // 1000:02d}.{rest % 1000:03d}"


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _fields(line: str) -> list[str]:
    return [name.strip().lower() for name in line.split(":", 1)[1].split(",")]


def _line(text: str, look: _Look, styles: dict[str, _Look], height: int) -> tuple[str, str]:
    """One event's text as WebVTT cue text, and where it sits."""
    base = look
    now = look
    place: str | None = None
    drawing = False
    # Runs of text with one look each; "\n" is a line break of its own.
    runs: list[tuple[str, _Look]] = []

    def say(words: str) -> None:
        if drawing or not words:
            return
        words = words.replace("\\N", "\n").replace("\\n", " ").replace("\\h", "\u00a0")
        for at, piece in enumerate(words.split("\n")):
            if at:
                runs.append(("\n", now))
            if piece:
                runs.append((piece, now))

    at = 0
    for block in _BLOCK.finditer(text):
        say(text[at:block.start()])
        at = block.end()
        for tag in _TRANSFORM.sub("", block.group(1)).split("\\")[1:]:
            tag = tag.strip()
            if re.fullmatch(r"i[01]?", tag):
                now = replace(now, italic=tag == "i1" if tag != "i" else base.italic)
            elif re.fullmatch(r"b\d*", tag):
                now = replace(now, bold=_int(tag[1:]) not in (0, 400) if tag != "b" else base.bold)
            elif re.fullmatch(r"u[01]?", tag):
                now = replace(now, underline=tag == "u1" if tag != "u" else base.underline)
            elif re.fullmatch(r"p\d+", tag):
                drawing = tag != "p0"
            elif re.fullmatch(r"an\d", tag):
                place = place or _numpad(int(tag[2:]))
            elif re.fullmatch(r"a\d{1,2}", tag):
                place = place or _legacy(int(tag[1:]))
            elif tag.startswith("r"):
                base = styles.get(tag[1:].strip().lstrip("*").casefold(), look)
                now = replace(base, place=now.place)
            elif (found := _PLACE.match(tag)) and height > 0 and place is None:
                # A sign set at a spot: the third of the picture it is in.
                share = float(found.group(2)) / height
                place = "top" if share < 1 / 3 else "middle" if share < 2 / 3 else "bottom"
    say(text[at:])

    lines: list[str] = []
    current: list[tuple[str, _Look]] = []
    for words, how in [*runs, ("\n", now)]:
        if words != "\n":
            current.append((words, how))
            continue
        marked = ""
        first, last = 0, len(current) - 1
        for index, (piece, style) in enumerate(current):
            # The line's own edges are trimmed; what is between words is kept.
            piece = piece.lstrip() if index == first else piece
            piece = piece.rstrip() if index == last else piece
            if not piece:
                continue
            out = _escape(piece)
            if style.underline:
                out = f"<u>{out}</u>"
            if style.italic:
                out = f"<i>{out}</i>"
            if style.bold:
                out = f"<b>{out}</b>"
            marked += out
        # The same look on both sides of a tag that changed nothing reads as one.
        for name in ("u", "i", "b"):
            marked = marked.replace(f"</{name}><{name}>", "")
        if marked.replace("\u00a0", "").strip():
            lines.append(marked)
        current = []
    return "\n".join(lines), place or look.place


def to_webvtt(script: str) -> str:
    """An ASS or SSA script as WebVTT. Raises `NotAss` for anything else."""
    styles: dict[str, _Look] = {}
    style_fields: list[str] = []
    event_fields = list(_EVENT_FIELDS)
    section = ""
    legacy = False
    height = 288  # the format's own default where the script does not say
    events: list[tuple[float, float, str, str]] = []
    saw_events = False
    for raw in script.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip().lower()
            legacy = section == "v4 styles"
            saw_events = saw_events or section == "events"
            continue
        head, _, rest = line.partition(":")
        head = head.strip().lower()
        if section == "script info" and head == "playresy":
            height = _int(rest, height) or height
        elif section in ("v4+ styles", "v4 styles"):
            if head == "format":
                style_fields = _fields(line)
            elif head == "style" and style_fields:
                values = dict(zip(style_fields, (v.strip() for v in rest.split(",")), strict=False))
                align = _int(values.get("alignment", "2"), 2)
                styles[values.get("name", "").lstrip("*").casefold()] = _Look(
                    bold=_int(values.get("bold", "0")) != 0,
                    italic=_int(values.get("italic", "0")) != 0,
                    underline=_int(values.get("underline", "0")) != 0,
                    place=(_legacy(align) if legacy else _numpad(align)) or "bottom",
                )
        elif section == "events":
            if head == "format":
                event_fields = _fields(line)
            # The format's own word. us-spelling: ignore
            elif head == "dialogue" and "text" in event_fields:  # us-spelling: ignore
                parts = rest.split(",", len(event_fields) - 1)
                if len(parts) < len(event_fields):
                    continue
                values = dict(zip(event_fields, parts, strict=False))
                start = _seconds(values.get("start", ""))
                end = _seconds(values.get("end", ""))
                if start is None or end is None or end <= start:
                    continue
                look = styles.get(values.get("style", "").strip().lstrip("*").casefold(), _Look())
                # Leading spaces after the comma are not the line's.
                text, place = _line(values["text"].strip(), look, styles, height)
                if text:
                    events.append((start, end, text, place))
    if not saw_events:
        raise NotAss("no events")
    out = ["WEBVTT", ""]
    seen: set[tuple[float, float, str, str]] = set()
    # In the order they are read; a stable sort keeps a script's own order
    # for lines that start together.
    for event in sorted(events, key=lambda e: e[0]):
        if event in seen:
            continue
        seen.add(event)
        if len(seen) > MAX_CUES:
            break
        start, end, text, place = event
        out += [f"{_stamp(start)} --> {_stamp(end)}{_SETTINGS[place]}", text, ""]
    return "\n".join(out)
