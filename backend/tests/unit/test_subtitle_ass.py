"""ASS/SSA subtitles as WebVTT (media/subtitle_ass.py): what is kept of a
styled script, and what is dropped without a trace."""

from __future__ import annotations

import re

import pytest

from homeframe.media.subtitle_ass import NotAss, to_webvtt

HEAD = (
    "[Script Info]\nScriptType: v4.00+\nPlayResX: 1280\nPlayResY: 720\n\n"
    "[V4+ Styles]\n"
    "Format: Name, Fontname, Fontsize, Bold, Italic, Underline, Alignment\n"
    "Style: Default,Arial,48,0,0,0,2\n"
    "Style: Thought,Arial,48,0,-1,0,2\n"
    "Style: Sign,Arial,40,-1,0,0,8\n\n"
    "[Events]\n"
    "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
)


def _event(text: str, *, start: str = "0:00:01.00", end: str = "0:00:03.00",
           style: str = "Default", kind: str = "Dialogue") -> str:  # us-spelling: ignore
    return f"{kind}: 0,{start},{end},{style},,0,0,0,,{text}\n"


def _blocks(*events: str, head: str = HEAD) -> list[str]:
    text = to_webvtt(head + "".join(events))
    assert text.startswith("WEBVTT\n\n") or text == "WEBVTT\n"
    return [cue for cue in text.removeprefix("WEBVTT\n").strip("\n").split("\n\n") if cue]


def _cues(*events: str, head: str = HEAD) -> list[str]:
    """The cues, with the look's classes (`<c.s0>`) taken out: the words, times and places."""
    return [re.sub(r"</?c(?:\.[\w.]+)?>", "", block)
            for block in _blocks(*events, head=head) if not block.startswith("STYLE")]


def _rules(*events: str, head: str = HEAD) -> dict[str, str]:
    """The STYLE block's rules, by class."""
    styles = [block for block in _blocks(*events, head=head) if block.startswith("STYLE")]
    assert len(styles) <= 1
    return dict(re.findall(r"::cue\(\.(\w+)\) \{ (.*); \}", styles[0] if styles else ""))


def test_the_words_their_times_and_their_line_breaks_are_kept() -> None:
    assert _cues(_event(r"Plain words, with a comma\Nand a second line")) == [
        "00:00:01.000 --> 00:00:03.000\nPlain words, with a comma\nand a second line"
    ]
    # A soft break is a space, a hard space stays one, and an empty line
    # (which would end a WebVTT cue) is not written.
    assert _cues(_event(r"one\ntwo\hthree\N\Nfour"))[0].split("\n")[1:] == [
        "one two three", "four"]
    assert _cues(_event("Late", start="1:02:03.45", end="1:02:05.00")) == [
        "01:02:03.450 --> 01:02:05.000\nLate"]


def test_italic_bold_and_underline_come_from_the_tags_and_from_the_style() -> None:
    line = r"One {\i1}italic{\i0}, one {\b1}bold{\b0}, one {\u1}under{\u0}, {\b1\i1}both{\r} none"
    assert _cues(_event(line))[0].split("\n")[1] == (
        "One <i>italic</i>, one <b>bold</b>, one <u>under</u>, <b><i>both</i></b> none"
    )
    assert _cues(_event("All of it", style="Thought"))[0].endswith("\n<i>All of it</i>")
    # Switched off inside an italic style; a weight is bold unless it is the regular one.
    assert _cues(_event(r"Not {\i0}this", style="Thought"))[0].endswith("\n<i>Not </i>this")
    assert _cues(_event(r"{\b700}Heavy{\b400} light"))[0].endswith("\n<b>Heavy</b> light")
    # A look that runs over a line break is closed and opened on each line.
    assert _cues(_event(r"{\i1}one\Ntwo"))[0].split("\n")[1:] == ["<i>one</i>", "<i>two</i>"]


def test_every_other_tag_comment_and_drawing_is_dropped_cleanly() -> None:
    assert _cues(
        _event(r"{\blur2\frz30\fscx120\c&H00FFFF&\fnComic Sans\fs30}Clean "
               r"{note to self}words"),
        _event(r"{\p1\pos(100,100)}m 0 0 l 100 0 100 100 0 100{\p0}", start="0:00:04.00",
               end="0:00:05.00"),
        _event(r"{\p1}m 0 0 l 5 5{\p0}after the shape", start="0:00:06.00", end="0:00:07.00"),
        # An animation's own tags are not the line's, and what has no
        # in-between (italic) or no way to be drawn (a turn, a clip) is not eased.
        _event(r"{\t(0,500,\i1\frz90\clip(0,0,10,10))}Still upright", start="0:00:10.00",
               end="0:00:11.00"),
        _event("a note to the typesetter", kind="Comment"),
    ) == [
        "00:00:01.000 --> 00:00:03.000\nClean words",
        "00:00:06.000 --> 00:00:07.000\nafter the shape",
        "00:00:10.000 --> 00:00:11.000\nStill upright",
    ]


def test_what_webvtt_would_read_as_markup_is_written_as_text() -> None:
    assert _cues(_event("Tom & Jerry <3 --> you"))[0].endswith(
        "\nTom &amp; Jerry &lt;3 --&gt; you")


@pytest.mark.parametrize(
    ("text", "style", "setting"),
    [
        # Top and middle without a spot: the top inside the margin (10 of 720).
        (r"{\an8}Up", "Default", " line:1.389%,start"),
        (r"{\an5}Mid", "Default", " line:50%,center"),
        # The foot in the middle is the browser's own place for it.
        (r"{\an2}Down", "Sign", ""),
        ("From the style", "Sign", " line:1.389%,start"),
        # The old numbering: 6 is the top, 10 the middle.
        (r"{\a6}Up", "Default", " line:1.389%,start"),
        (r"{\a10}Mid", "Default", " line:50%,center"),
        # Left and right, inside the margins.
        (r"{\an1}Left", "Default", " position:0.7812%,line-left align:left"),
        (r"{\an9}Right", "Default", " position:99.22%,line-right align:right line:1.389%,start"),
        # A spot: there exactly, by the corner, edge or middle the alignment names.
        (r"{\pos(640,60)}Sign", "Default", " position:50%,center align:center line:8.333%,end"),
        (r"{\an7\pos(128,72)}Sign", "Default",
         " position:10%,line-left align:left line:10%,start"),
        (r"{\an6\pos(1152,360)}Sign", "Default",
         " position:90%,line-right align:right line:50%,center"),
        # A move that goes nowhere is a spot.
        (r"{\move(640,360,640,360)}Sign", "Default",
         " position:50%,center align:center line:50%,end"),
        (r"{\pos(640,700)}Sign", "Sign", " position:50%,center align:center line:97.22%,start"),
        # The first placement in a line is the line's.
        (r"{\an8}Up{\an2} still", "Default", " line:1.389%,start"),
    ],
)
def test_where_a_line_sits_is_kept(text: str, style: str, setting: str) -> None:
    assert _cues(_event(text, style=style))[0].split("\n")[0] == (
        f"00:00:01.000 --> 00:00:03.000{setting}")


def test_a_line_s_own_margins_are_used_over_its_style_s() -> None:
    event = "Dialogue: 0,0:00:01.00,0:00:03.00,Sign,,0,0,72,,Lower\n"  # us-spelling: ignore
    assert _cues(event)[0].split("\n")[0] == "00:00:01.000 --> 00:00:03.000 line:10%,start"


STYLED = (
    "[Script Info]\nScriptType: v4.00+\nPlayResX: 1280\nPlayResY: 720\n\n"
    "[V4+ Styles]\n"
    "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
    "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
    "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
    "Style: Default,DejaVu Serif,48,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,"
    "0,0,0,0,100,100,0,0,1,2,1,2,20,20,30,1\n"
    "Style: Box,Noto Sans,24,&H0000FFFF,&H000000FF,&H40400000,&H80000000,"
    "-1,0,0,0,100,100,0,0,3,2,0,8,20,20,40,1\n\n"
    "[Events]\n"
    "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
)


def test_fonts_sizes_colors_outlines_and_shadows_are_kept_as_classes() -> None:
    blocks = _blocks(_event("Plain"), _event("Boxed", style="Box"), head=STYLED)
    assert blocks[0].split("\n")[:2] == ["STYLE", "::cue { background-color: transparent; }"]
    rules = _rules(_event("Plain"), _event("Boxed", style="Box"), head=STYLED)
    plain, boxed = rules["s0"], rules["s1"]
    assert plain.startswith(
        'color: #ffffff; font-family: "DejaVu Serif", sans-serif; font-size: 116%')
    # A 2-wide black outline as a ring of shadows, and a half-transparent drop shadow.
    assert "0.0417em 0 0 #000000" in plain
    assert plain.endswith("0.0208em 0.0208em 0 rgb(0 0 0 / 50%)")
    # BorderStyle 3: an opaque box in the outline's color, no ring. Colors are BGR.
    assert boxed == ('color: #ffff00; font-family: "Noto Sans", sans-serif; font-size: 58%; '
                     "background-color: rgb(0 0 64 / 75%)")
    assert blocks[1:] == ["00:00:01.000 --> 00:00:03.000\n<c.s0>Plain</c>",
                          "00:00:01.000 --> 00:00:03.000 line:5.556%,start\n<c.s1><b>Boxed</b></c>"]


def test_override_tags_change_the_look_of_the_words_after_them() -> None:
    line = (r"White {\c&H0000FF&}red {\1a&H80&}see-through{\r} {\fnDejaVu Sans\fs96}big "
            r"{\3c&H00FF00&\bord4}green edge{\bord0\shad0} flat")
    blocks = _blocks(_event(line), head=STYLED)
    rules = _rules(_event(line), head=STYLED)
    classes = re.findall(r"<c\.(\w+)>([^<]*)</c>", blocks[-1])
    looks = {words.strip(): rules[name] for name, words in classes}
    assert looks["White"].startswith("color: #ffffff;")
    assert looks["red"].startswith("color: #ff0000;")
    assert looks["see-through"].startswith("color: rgb(255 0 0 / 50%);")
    assert '"DejaVu Sans", sans-serif; font-size: 232%' in looks["big"]
    assert "#00ff00" in looks["green edge"] and "0.0417em 0 0 #00ff00" in looks["green edge"]
    assert "text-shadow" not in looks["flat"]


def test_a_font_name_cannot_carry_css_of_its_own() -> None:
    rules = _rules(_event(r'{\fnA";color:red;x:y(}Hi'), head=STYLED)
    assert list(rules.values())[0].startswith(
        'color: #ffffff; font-family: "Acolorredxy", sans-serif;')


def test_karaoke_is_one_cue_per_syllable_sung_in_the_fill_color() -> None:
    line = r"{\k50}Ka{\k100}ra{\kf50}o{\ko100}ke"
    blocks = _blocks(_event(line, start="0:00:08.00", end="0:00:12.00"), head=STYLED)
    rules = _rules(_event(line, start="0:00:08.00", end="0:00:12.00"), head=STYLED)
    sung = next(name for name, rule in rules.items() if rule.startswith("color: #ffffff"))
    unsung = next(name for name, rule in rules.items() if rule.startswith("color: #ff0000"))
    assert blocks[1:] == [
        f"00:00:08.000 --> 00:00:08.500\n<c.{sung}>Ka</c><c.{unsung}>raoke</c>",
        f"00:00:08.500 --> 00:00:09.500\n<c.{sung}>Kara</c><c.{unsung}>oke</c>",
        f"00:00:09.500 --> 00:00:10.000\n<c.{sung}>Karao</c><c.{unsung}>ke</c>",
        f"00:00:10.000 --> 00:00:12.000\n<c.{sung}>Karaoke</c>",
    ]
    # Syllables past the line's end are not written.
    assert len(_cues(_event(r"{\k500}one{\k500}two", end="0:00:04.00"), head=STYLED)) == 1


def test_an_old_ssa_script_counts_its_alignment_the_old_way() -> None:
    head = (
        "[Script Info]\nScriptType: v4.00\n\n[V4 Styles]\n"
        "Format: Name, Fontname, Bold, Italic, Alignment\n"
        "Style: Top,Arial,0,0,6\n\n[Events]\n"
        "Format: Marked, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    event = "Dialogue: Marked=0,0:00:01.00,0:00:02.00,*Top,,0,0,0,,Up\n"  # us-spelling: ignore
    assert _cues(event, head=head) == ["00:00:01.000 --> 00:00:02.000 line:3.472%,start\nUp"]


def test_a_layered_line_is_said_once_and_the_cues_are_in_order() -> None:
    assert _cues(
        _event("Second", start="0:00:05.00", end="0:00:06.00"),
        _event(r"{\pos(640,360)\bord4}SIGN", style="Sign"),
        _event(r"{\pos(640,360)}SIGN", style="Sign"),
        _event("Never shown", start="0:00:09.00", end="0:00:09.00"),
    ) == [
        "00:00:01.000 --> 00:00:03.000 position:50%,center align:center line:50%,start"
        "\n<b>SIGN</b>",
        "00:00:05.000 --> 00:00:06.000\nSecond",
    ]
    # The top layer's look is the one kept (the fill over its outline layer).
    layered = (
        _event(r"{\pos(640,360)\c&H000000&}SIGN")
        # The format's own word. us-spelling: ignore
        + _event(r"{\pos(640,360)}SIGN").replace("Dialogue: 0,", "Dialogue: 1,")  # noqa: E501
    )
    rules = _rules(layered, head=STYLED)
    blocks = _blocks(layered, head=STYLED)
    assert len(blocks) == 2
    name = re.search(r"<c\.(\w+)>", blocks[1]).group(1)
    assert rules[name].startswith("color: #ffffff")


def test_a_script_without_a_format_line_or_with_a_byte_order_mark_is_still_read() -> None:
    script = "﻿[Script Info]\r\n\r\n[Events]\r\n" + _event("Hello").replace("\n", "\r\n")
    assert to_webvtt(script).endswith("\n\n00:00:01.000 --> 00:00:03.000\n<c.s0>Hello</c>\n")
    assert to_webvtt("[Events]\n") == "WEBVTT\n"


def test_anything_that_is_not_a_script_is_refused() -> None:
    for text in ("", "1\n00:00:01,000 --> 00:00:02,000\nSubRip\n", "WEBVTT\n"):
        with pytest.raises(NotAss):
            to_webvtt(text)


def _timed(*events: str, head: str = HEAD) -> list[tuple[str, str, str]]:
    """(times, settings, words) of each cue, the words with their class kept."""
    out = []
    for block in _blocks(*events, head=head):
        if block.startswith("STYLE"):
            continue
        first, words = block.split("\n", 1)
        out.append((first[:29], first[29:].strip(), words))
    return out


def test_a_fade_is_a_cue_a_tenth_of_a_second_with_the_words_opacity() -> None:
    event = _event(r"{\fad(200,300)}Fade", start="0:00:01.00", end="0:00:02.00")
    rules = _rules(event, head=STYLED)
    cues = _timed(event, head=STYLED)
    assert [times for times, _, _ in cues] == [
        "00:00:01.000 --> 00:00:01.100", "00:00:01.100 --> 00:00:01.200",
        "00:00:01.200 --> 00:00:01.700",
        "00:00:01.700 --> 00:00:01.800", "00:00:01.800 --> 00:00:01.900",
        "00:00:01.900 --> 00:00:02.000"]
    opacity = [re.search(r"opacity: ([\d.]+)", rules[re.search(r"<c\.(\w+)>", w).group(1)])
               for _, _, w in cues]
    # Halfway through each step: a quarter and three quarters in, then all of it.
    assert [float(m.group(1)) if m else 1.0 for m in opacity] == [
        0.25, 0.75, 1.0, 0.84, 0.5, 0.17]
    # The outline and shadow keep their own colors: the opacity fades them with the words.
    assert all("#000000" in rule for rule in rules.values())


def test_a_full_fade_holds_its_transparencies_and_an_invisible_moment_is_not_written() -> None:
    # Gone until 0.5 s, in by 0.7 s, held half-transparent from 0.7 s.
    event = _event(r"{\fade(255,0,128,500,700,700,700)}Late", start="0:00:01.00",
                   end="0:00:02.00")
    rules = _rules(event, head=STYLED)
    cues = _timed(event, head=STYLED)
    assert cues[0][0] == "00:00:01.500 --> 00:00:01.600"
    assert cues[-1][0] == "00:00:01.700 --> 00:00:02.000"
    assert "opacity: 0.50" in rules[re.search(r"<c\.(\w+)>", cues[-1][2]).group(1)]


def test_a_move_steps_the_cue_s_position_along_its_path() -> None:
    cues = _timed(_event(r"{\an5\move(0,360,1280,360,0,500)}Go", end="0:00:02.00"))
    assert [(times, settings) for times, settings, _ in cues] == [
        ("00:00:01.000 --> 00:00:01.100", "position:10%,center align:center line:50%,center"),
        ("00:00:01.100 --> 00:00:01.200", "position:30%,center align:center line:50%,center"),
        ("00:00:01.200 --> 00:00:01.300", "position:50%,center align:center line:50%,center"),
        ("00:00:01.300 --> 00:00:01.400", "position:70%,center align:center line:50%,center"),
        ("00:00:01.400 --> 00:00:01.500", "position:90%,center align:center line:50%,center"),
        ("00:00:01.500 --> 00:00:02.000", "position:100%,center align:center line:50%,center"),
    ]
    # No times: the whole line long; a long move takes at most 40 steps.
    long = _timed(_event(r"{\move(0,0,1280,720)}Far", start="0:00:00.00", end="0:01:00.00"))
    assert len(long) == 40 and long[0][1].startswith("position:1.25%")


def test_a_transform_eases_the_colors_and_size_of_the_words_after_it() -> None:
    line = r"Plain {\t(0,400,2,\c&H0000FF&\fs96\bord0)}grows"
    event = _event(line, start="0:00:01.00", end="0:00:02.00")
    rules = _rules(event, head=STYLED)
    cues = _timed(event, head=STYLED)
    assert [times for times, _, _ in cues] == [
        "00:00:01.000 --> 00:00:01.100", "00:00:01.100 --> 00:00:01.200",
        "00:00:01.200 --> 00:00:01.300", "00:00:01.300 --> 00:00:01.400",
        "00:00:01.400 --> 00:00:02.000"]
    looks = [rules[re.findall(r"<c\.(\w+)>", words)[1]] for _, _, words in cues]
    plain = {re.findall(r"<c\.(\w+)>", words)[0] for _, _, words in cues}
    # The words before it keep their look.
    assert len(plain) == 1 and rules[plain.pop()].startswith("color: #ffffff")
    # Accelerated (2): slow, then fast. Red is ff0000 at the end, and twice the size.
    assert looks[0].startswith("color: #fffbfb") and "font-size: 118%" in looks[0]
    assert looks[-1].startswith("color: #ff0000") and "font-size: 232%" in looks[-1]
    # The outline eased away; the shadow is the style's.
    assert looks[-1].endswith("text-shadow: 0.0104em 0.0104em 0 rgb(0 0 0 / 50%)")
    # A transform with no times runs the whole line; `\r` ends it.
    whole = _timed(_event(r"{\t(\alpha&HFF&)}gone{\r} here", end="0:00:02.00"))
    assert len(whole) == 10 and all(w.endswith(" here") for _, _, w in _cues_of(whole))


def _cues_of(cues: list[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
    return [(t, s, re.sub(r"</?c(?:\.[\w.]+)?>", "", w)) for t, s, w in cues]
