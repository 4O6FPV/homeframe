"""ASS/SSA subtitles as styled WebVTT (#242).

ASS is a typesetting format: fonts, colors, outlines, exact positions,
rotation, animation, karaoke, vector drawings. The wall player shows
subtitles with the browser's own drawing (a `<track>` of WebVTT), so a
script is turned into the WebVTT that says as much of that as a browser
draws. Measured in Chrome 159 (the mini PC's kiosk browser): a WebVTT
`STYLE` block's `::cue(.class)` rules set the color, font, size, outline
(as `text-shadow`) and box of the words they name, and a cue's `position`,
`line` and `align` settings put it at an exact spot, by either edge or its
middle. What is kept:

- the words and their times, in order, with the line breaks (`\\N`) kept;
- *italic*, **bold** and underline, from the line's style and from its
  override tags (`{\\i1}`), as WebVTT's `<i>`, `<b>` and `<u>`;
- **fonts, sizes and colors**: each style's font, size, fill, outline and
  shadow colors (with their transparency), outline and shadow widths, and
  the opaque box of `BorderStyle: 3`; and the same from override tags
  (`\\fn`, `\\fs`, `\\c`/`\\1c`, `\\2c`, `\\3c`, `\\4c`, `\\alpha`,
  `\\1a`-`\\4a`, `\\bord`, `\\shad`). Every distinct look is one class
  in the file's `STYLE` block;
- **exact positions**: a `\\pos` (or where a `\\move` starts) puts the line
  at that spot of the picture, by the corner, edge or middle its alignment
  names; a line without one sits in its alignment's corner or edge, inside
  the style's or the line's margins. A plain line at the foot in the middle
  keeps the browser's own place for it, which the player lifts above its
  controls;
- **karaoke** (`\\k`, `\\K`, `\\kf`, `\\ko`): a browser does not color
  WebVTT's timed words (`::cue(:future)` changed nothing in Chrome 159), so
  a karaoke line is written as one cue per syllable, each with the words
  sung so far in the fill color and the rest in the style's second color;
- a line repeated at the same moment and spot (one layer per outline or
  shadow, as typesetters do) is said once: the top layer's.

Dropped, because a browser's subtitle drawing has no way to say them:
animation (`\\t`, `\\fad`, `\\move`'s motion), rotation and shearing
(`\\frz`, `\\fax`), stretching and spacing (`\\fscx`, `\\fsp`), blur, clips,
and anything drawn (`{\\p1}m 0 0 l 100 0 ...`): those are shapes, not
words. Fonts are the screen's own: a font that comes inside the film's file
and is not installed on the screen falls back to the screen's sans-serif.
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
_COLOR = re.compile(r"^&?H?([0-9a-fA-F]{1,8})&?$")
#: A font's name as CSS may quote it: letters (any script), digits, spaces,
#: and a few marks. Anything else is left out of the name.
_FONT_CHARS = re.compile(r"[^\w .\-]+", re.UNICODE)
#: More cues than this is a typesetting script, not something to read.
MAX_CUES = 20_000
#: A browser's subtitles are 5% of the picture's height (Chromium's cue size).
_CUE_SHARE = 0.05
#: An ASS font size is the height of a line of the font, about 1.15 times
#: what CSS calls its size.
_LINE_TO_EM = 1 / 1.15
#: Sizes outside these (percent of the browser's own) are a typesetter's
#: trick, not something to read.
_SIZE_RANGE = (40, 400)
#: Outlines and shadows wider than this share of the letters are clamped.
_MAX_EDGE_EM = 0.2


class NotAss(ValueError):
    """Not an ASS/SSA script: it has no `[Events]`."""


@dataclass(frozen=True)
class _Look:
    bold: bool = False
    italic: bool = False
    underline: bool = False
    # Number-pad alignment: 1-3 at the foot, 4-6 in the middle, 7-9 at the top.
    align: int = 2
    font: str = ""
    size: float = 0.0
    # Colors as ASS writes them, 0xAABBGGRR (alpha 0 is opaque).
    fill: int = 0x00FFFFFF
    karaoke: int = 0x0000FFFF
    edge: int = 0x00000000
    shade: int = 0x80000000
    outline: float = 2.0
    shadow: float = 0.0
    box: bool = False
    margins: tuple[int, int, int] = (10, 10, 10)


def _numpad(value: int) -> int | None:
    return value if 1 <= value <= 9 else None


def _legacy(value: int) -> int | None:
    """SSA's older numbering: 1-3 at the foot, 5-7 at the top, 9-11 in the middle."""
    if 1 <= value <= 3:
        return value
    if 5 <= value <= 7:
        return value + 2
    if 9 <= value <= 11:
        return value - 5
    return None


def _int(text: str, default: int = 0) -> int:
    try:
        return int(float(text.strip()))
    except ValueError:
        return default


def _float(text: str, default: float = 0.0) -> float:
    try:
        value = float(text.strip())
    except ValueError:
        return default
    return value if value == value and abs(value) < 1e6 else default  # NaN, absurd


def _color(text: str, default: int) -> int:
    """`&H00BBGGRR&`, `&HBBGGRR&`, or a plain decimal (SSA writes those)."""
    text = text.strip()
    if text.lstrip("-").isdigit():
        return int(text) & 0xFFFFFFFF
    match = _COLOR.match(text)
    return int(match.group(1), 16) if match else default


def _alpha(text: str) -> int | None:
    match = _COLOR.match(text.strip())
    return int(match.group(1), 16) & 0xFF if match else None


def _with_alpha(color: int, alpha: int) -> int:
    return (alpha << 24) | (color & 0xFFFFFF)


def _rgba(color: int) -> str:
    red, green, blue = color & 0xFF, (color >> 8) & 0xFF, (color >> 16) & 0xFF
    alpha = 255 - ((color >> 24) & 0xFF)
    if alpha == 255:
        return f"#{red:02x}{green:02x}{blue:02x}"
    return f"rgb({red} {green} {blue} / {round(alpha / 255 * 100)}%)"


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


def _pct(value: float) -> str:
    return f"{max(0.0, min(100.0, value)):.4g}%"


@dataclass(frozen=True)
class _Canvas:
    """The script's own picture size: what its positions and sizes count in."""

    width: int = 384
    height: int = 288


def _css(look: _Look, sung: bool, canvas: _Canvas) -> str:
    """The `::cue(.class)` rule's declarations for one look."""
    out = [f"color: {_rgba(look.fill if sung else look.karaoke)}"]
    if look.font:
        out.append(f'font-family: "{look.font}", sans-serif')
    size = look.size or 0
    if size > 0:
        share = size / canvas.height * _LINE_TO_EM / _CUE_SHARE * 100
        low, high = _SIZE_RANGE
        out.append(f"font-size: {max(low, min(high, round(share)))}%")
    # A look with no size of its own: the format's usual 18 on a 288 high picture.
    em = size if size > 0 else canvas.height / 16
    edge = min(_MAX_EDGE_EM, max(0.0, look.outline) / em)
    drop = min(_MAX_EDGE_EM, max(0.0, look.shadow) / em)
    if look.box:
        # An opaque box (BorderStyle 3) takes the outline's color, as players draw it.
        out.append(f"background-color: {_rgba(look.edge)}")
    shadows: list[str] = []
    if edge > 0 and not look.box:
        e, d = f"{edge:.3g}em", f"{edge * 0.7:.3g}em"
        ring = _rgba(look.edge)
        for x, y in ((e, "0"), (f"-{e}", "0"), ("0", e), ("0", f"-{e}"),
                     (d, d), (f"-{d}", d), (d, f"-{d}"), (f"-{d}", f"-{d}")):
            shadows.append(f"{x} {y} 0 {ring}")
    if drop > 0:
        shadows.append(f"{drop:.3g}em {drop:.3g}em 0 {_rgba(look.shade)}")
    if shadows:
        out.append(f"text-shadow: {', '.join(shadows)}")
    return "; ".join(out)


def _settings(look: _Look, at: tuple[float, float] | None, margins: tuple[int, int, int],
              canvas: _Canvas) -> str:
    """Where a cue sits, as WebVTT cue settings ("" is the browser's own place)."""
    column = (look.align - 1) % 3  # 0 left, 1 middle, 2 right
    row = (look.align - 1) // 3  # 0 foot, 1 middle, 2 top
    horizontal = ("left", "center", "right")[column]
    anchor = ("line-left", "center", "line-right")[column]
    if at is not None:
        x, y = at
        side = ("end", "center", "start")[row]
        return (f" position:{_pct(x / canvas.width * 100)},{anchor} align:{horizontal}"
                f" line:{_pct(y / canvas.height * 100)},{side}")
    left, right, vertical = margins
    out = ""
    if column == 0:
        out += f" position:{_pct(left / canvas.width * 100)},line-left align:left"
    elif column == 2:
        out += f" position:{_pct(100 - right / canvas.width * 100)},line-right align:right"
    if row == 2:
        out += f" line:{_pct(vertical / canvas.height * 100)},start"
    elif row == 1:
        out += " line:50%,center"
    return out


@dataclass
class _Run:
    words: str
    look: _Look
    # When its syllable starts, in seconds from the line's start (karaoke).
    sung_at: float = 0.0


def _parse_line(text: str, look: _Look, styles: dict[str, _Look]) -> tuple[
        list[_Run], _Look, tuple[float, float] | None, list[float]]:
    """One event's text: its runs, the line's look (for where it sits), its
    spot if it is set at one, and its syllables' start times (karaoke)."""
    base = look
    now = look
    line_look = look
    align: int | None = None
    at: tuple[float, float] | None = None
    drawing = False
    runs: list[_Run] = []
    karaoke_at = 0.0
    syllable_at = 0.0
    syllables: list[float] = []

    def say(words: str) -> None:
        if drawing or not words:
            return
        words = words.replace("\\N", "\n").replace("\\n", " ").replace("\\h", "\u00a0")
        for index, piece in enumerate(words.split("\n")):
            if index:
                runs.append(_Run("\n", now, syllable_at))
            if piece:
                runs.append(_Run(piece, now, syllable_at))

    position = 0
    for block in _BLOCK.finditer(text):
        say(text[position:block.start()])
        position = block.end()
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
                align = align or _numpad(int(tag[2:]))
            elif re.fullmatch(r"a\d{1,2}", tag):
                align = align or _legacy(int(tag[1:]))
            elif (found := re.fullmatch(r"(?:k|K|kf|ko)(\d+(?:\.\d+)?)", tag)):
                syllable_at = karaoke_at
                syllables.append(syllable_at)
                karaoke_at += float(found.group(1)) / 100
            elif tag.startswith("fn"):
                name = _FONT_CHARS.sub("", tag[2:]).strip()[:64]
                now = replace(now, font=name or base.font)
            elif re.fullmatch(r"fs\d+(?:\.\d+)?", tag):
                now = replace(now, size=_float(tag[2:], base.size) or base.size)
            elif (found := re.fullmatch(r"([1-4]?)c(&?H?[0-9a-fA-F]{1,8}&?)?", tag)):
                which, value = found.group(1) or "1", found.group(2)
                field = {"1": "fill", "2": "karaoke", "3": "edge", "4": "shade"}[which]
                old = getattr(now, field)
                fresh = getattr(base, field) if value is None else _with_alpha(
                    _color(value, old) & 0xFFFFFF, old >> 24)
                now = replace(now, **{field: fresh})
            elif (found := re.fullmatch(r"([1-4])a(&?H?[0-9a-fA-F]{1,2}&?)", tag)):
                field = {"1": "fill", "2": "karaoke", "3": "edge", "4": "shade"}[found.group(1)]
                alpha = _alpha(found.group(2))
                if alpha is not None:
                    now = replace(now, **{field: _with_alpha(getattr(now, field), alpha)})
            elif (found := re.fullmatch(r"alpha(&?H?[0-9a-fA-F]{1,2}&?)", tag)):
                alpha = _alpha(found.group(1))
                if alpha is not None:
                    now = replace(now, fill=_with_alpha(now.fill, alpha),
                                  karaoke=_with_alpha(now.karaoke, alpha),
                                  edge=_with_alpha(now.edge, alpha),
                                  shade=_with_alpha(now.shade, alpha))
            elif re.fullmatch(r"bord\d+(?:\.\d+)?", tag):
                now = replace(now, outline=_float(tag[4:], base.outline))
            elif re.fullmatch(r"shad\d+(?:\.\d+)?", tag):
                now = replace(now, shadow=_float(tag[4:], base.shadow))
            elif tag.startswith("r"):
                base = styles.get(tag[1:].strip().lstrip("*").casefold(), look)
                now = base
            elif (found := _PLACE.match(tag)) and at is None:
                at = (_float(found.group(1)), _float(found.group(2)))
    say(text[position:])
    if align is not None:
        line_look = replace(line_look, align=align)
    return runs, line_look, at, syllables


@dataclass(frozen=True)
class _Cue:
    start: float
    end: float
    settings: str
    text: str


class _Classes:
    """Every distinct look's rule, named once for the file's STYLE block."""

    def __init__(self, canvas: _Canvas) -> None:
        self._canvas = canvas
        self._names: dict[str, str] = {}

    def name(self, look: _Look, sung: bool) -> str:
        rule = _css(look, sung, self._canvas)
        if rule not in self._names:
            self._names[rule] = f"s{len(self._names)}"
        return self._names[rule]

    def block(self) -> list[str]:
        if not self._names:
            return []
        # The browser's own dark plate under every cue: the script's outlines
        # and boxes are its own, so it has none of its own.
        rules = ["::cue { background-color: transparent; }"]
        rules += [f"::cue(.{name}) {{ {rule}; }}" for rule, name in self._names.items()]
        return ["STYLE", *rules, ""]


def _mark(runs: list[_Run], classes: _Classes, sung_until: float | None) -> str:
    """The runs as cue text, line by line; `sung_until`: karaoke's moment."""
    lines: list[str] = []
    current: list[tuple[str, _Look, bool]] = []
    for run in [*runs, _Run("\n", _Look())]:
        if run.words != "\n":
            sung = sung_until is None or run.sung_at <= sung_until
            current.append((run.words, run.look, sung))
            continue
        # Pieces with one look in a row read as one.
        merged: list[list] = []
        for words, look, sung in current:
            if merged and merged[-1][1] == look and merged[-1][2] == sung:
                merged[-1][0] += words
            else:
                merged.append([words, look, sung])
        # (class, marked words): words of one class in a row share one span.
        spans: list[list[str]] = []
        first, last = 0, len(merged) - 1
        for index, (piece, look, sung) in enumerate(merged):
            # The line's own edges are trimmed; what is between words is kept.
            piece = piece.lstrip() if index == first else piece
            piece = piece.rstrip() if index == last else piece
            if not piece:
                continue
            out = _escape(piece)
            if look.underline:
                out = f"<u>{out}</u>"
            if look.italic:
                out = f"<i>{out}</i>"
            if look.bold:
                out = f"<b>{out}</b>"
            name = classes.name(look, sung)
            if spans and spans[-1][0] == name:
                spans[-1][1] += out
            else:
                spans.append([name, out])
        marked = "".join(f"<c.{name}>{words}</c>" for name, words in spans)
        # The same look on both sides of a tag that changed nothing reads as one.
        for tag in ("u", "i", "b"):
            marked = marked.replace(f"</{tag}><{tag}>", "")
        if marked and re.sub(r"<[^>]*>", "", marked).replace("\u00a0", "").strip():
            lines.append(marked)
        current = []
    return "\n".join(lines)


def to_webvtt(script: str) -> str:
    """An ASS or SSA script as WebVTT. Raises `NotAss` for anything else."""
    styles: dict[str, _Look] = {}
    style_fields: list[str] = []
    event_fields = list(_EVENT_FIELDS)
    section = ""
    legacy = False
    width = height = 0
    # (layer, start, end, style's look, text, margins)
    raw_events: list[tuple[int, float, float, _Look, str, tuple[int, int, int]]] = []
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
            height = _int(rest, 0)
        elif section == "script info" and head == "playresx":
            width = _int(rest, 0)
        elif section in ("v4+ styles", "v4 styles"):
            if head == "format":
                style_fields = _fields(line)
            elif head == "style" and style_fields:
                values = dict(zip(style_fields, (v.strip() for v in rest.split(",")), strict=False))
                align = _int(values.get("alignment", "2"), 2)
                fill = _color(values.get("primarycolour", ""), 0x00FFFFFF)
                if legacy:
                    # SSA keeps one transparency for the whole style.
                    fill = _with_alpha(fill, _int(values.get("alphalevel", "0")) & 0xFF)
                styles[values.get("name", "").lstrip("*").casefold()] = _Look(
                    bold=_int(values.get("bold", "0")) != 0,
                    italic=_int(values.get("italic", "0")) != 0,
                    underline=_int(values.get("underline", "0")) != 0,
                    align=(_legacy(align) if legacy else _numpad(align)) or 2,
                    font=_FONT_CHARS.sub("", values.get("fontname", "")).strip()[:64],
                    size=_float(values.get("fontsize", "0")),
                    fill=fill,
                    karaoke=_color(values.get("secondarycolour", ""), 0x0000FFFF),
                    edge=_color(values.get("outlinecolour", values.get("tertiarycolour", "")), 0),
                    shade=_color(values.get("backcolour", ""), 0x80000000),
                    outline=_float(values.get("outline", "2"), 2.0),
                    shadow=_float(values.get("shadow", "0")),
                    box=_int(values.get("borderstyle", "1"), 1) == 3,
                    margins=(_int(values.get("marginl", "10"), 10),
                             _int(values.get("marginr", "10"), 10),
                             _int(values.get("marginv", "10"), 10)),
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
                own = tuple(_int(values.get(name, "0"))
                            for name in ("marginl", "marginr", "marginv"))
                margins = tuple(o or s for o, s in zip(own, look.margins, strict=True))
                # Leading spaces after the comma are not the line's.
                raw_events.append((_int(values.get("layer", "0")), start, end, look,
                                   values["text"].strip(), margins))  # type: ignore[arg-type]
    if not saw_events:
        raise NotAss("no events")
    # The script's picture: a missing side follows the other at 4:3, as players do.
    if not width and not height:
        width, height = 384, 288
    canvas = _Canvas(width or round(height * 4 / 3), height or round(width * 3 / 4))
    classes = _Classes(canvas)
    # (start, end, settings, plain words) -> (layer, cues): the top layer's is kept.
    kept: dict[tuple[float, float, str, str], tuple[int, list[_Cue]]] = {}
    for layer, start, end, look, text, margins in raw_events:
        runs, line_look, at, syllables = _parse_line(text, look, styles)
        settings = _settings(line_look, at, margins, canvas)
        plain = "".join(run.words for run in runs).strip()
        if not plain.replace("\u00a0", "").replace("\n", "").strip():
            continue
        cues: list[_Cue] = []
        if syllables:
            # One cue per syllable: what is sung so far in the fill color.
            bounds = [start + offset for offset in syllables if start + offset < end]
            for index, at_time in enumerate(bounds):
                until = bounds[index + 1] if index + 1 < len(bounds) else end
                if until <= at_time:
                    continue
                words = _mark(runs, classes, at_time - start)
                if words:
                    cues.append(_Cue(at_time, until, settings, words))
        else:
            words = _mark(runs, classes, None)
            if words:
                cues.append(_Cue(start, end, settings, words))
        if not cues:
            continue
        key = (start, end, settings, plain)
        if key not in kept or layer > kept[key][0]:
            kept[key] = (layer, cues)
    every = [cue for _layer, cues in kept.values() for cue in cues]
    out = ["WEBVTT", ""]
    body: list[str] = []
    seen: set[_Cue] = set()
    # In the order they are read; a stable sort keeps a script's own order
    # for lines that start together.
    for cue in sorted(every, key=lambda c: c.start):
        if cue in seen:
            continue
        seen.add(cue)
        if len(seen) > MAX_CUES:
            break
        body += [f"{_stamp(cue.start)} --> {_stamp(cue.end)}{cue.settings}", cue.text, ""]
    # The rules first: WebVTT reads STYLE blocks only before the first cue.
    return "\n".join([*out, *classes.block(), *body])
