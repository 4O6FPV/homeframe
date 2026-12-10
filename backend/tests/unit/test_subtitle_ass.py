"""ASS/SSA subtitles as WebVTT (media/subtitle_ass.py): what is kept of a
styled script, and what is dropped without a trace."""

from __future__ import annotations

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


def _cues(*events: str, head: str = HEAD) -> list[str]:
    text = to_webvtt(head + "".join(events))
    assert text.startswith("WEBVTT\n\n") or text == "WEBVTT\n"
    return [cue for cue in text.removeprefix("WEBVTT\n").strip("\n").split("\n\n") if cue]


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
        _event(r"{\fad(200,200)\blur2\c&H00FFFF&\fnComic Sans\fs30}Clean {note to self}words"),
        _event(r"{\p1\pos(100,100)}m 0 0 l 100 0 100 100 0 100{\p0}", start="0:00:04.00",
               end="0:00:05.00"),
        _event(r"{\p1}m 0 0 l 5 5{\p0}after the shape", start="0:00:06.00", end="0:00:07.00"),
        _event(r"{\k20}ka{\k30}ra{\k25}o{\k40}ke", start="0:00:08.00", end="0:00:09.00"),
        # An animation's own tags are not the line's.
        _event(r"{\t(0,500,\fs60\i1)}Still upright", start="0:00:10.00", end="0:00:11.00"),
        _event("a note to the typesetter", kind="Comment"),
    ) == [
        "00:00:01.000 --> 00:00:03.000\nClean words",
        "00:00:06.000 --> 00:00:07.000\nafter the shape",
        "00:00:08.000 --> 00:00:09.000\nkaraoke",
        "00:00:10.000 --> 00:00:11.000\nStill upright",
    ]


def test_what_webvtt_would_read_as_markup_is_written_as_text() -> None:
    assert _cues(_event("Tom & Jerry <3 --> you"))[0].endswith(
        "\nTom &amp; Jerry &lt;3 --&gt; you")


@pytest.mark.parametrize(
    ("text", "style", "setting"),
    [
        (r"{\an8}Up", "Default", " line:10%"),
        (r"{\an5}Mid", "Default", " line:50%"),
        (r"{\an2}Down", "Sign", ""),
        ("From the style", "Sign", " line:10%"),
        # The old numbering: 6 is the top, 10 the middle.
        (r"{\a6}Up", "Default", " line:10%"),
        (r"{\a10}Mid", "Default", " line:50%"),
        # A sign set at a spot: the third of the picture it is in.
        (r"{\pos(640,60)}Sign", "Default", " line:10%"),
        (r"{\move(640,360,700,360)}Sign", "Default", " line:50%"),
        (r"{\pos(640,700)}Sign", "Sign", ""),
        # The first placement in a line is the line's.
        (r"{\an8}Up{\an2} still", "Default", " line:10%"),
    ],
)
def test_top_middle_and_bottom_are_kept(text: str, style: str, setting: str) -> None:
    assert _cues(_event(text, style=style))[0].split("\n")[0] == (
        f"00:00:01.000 --> 00:00:03.000{setting}")


def test_an_old_ssa_script_counts_its_alignment_the_old_way() -> None:
    head = (
        "[Script Info]\nScriptType: v4.00\n\n[V4 Styles]\n"
        "Format: Name, Fontname, Bold, Italic, Alignment\n"
        "Style: Top,Arial,0,0,6\n\n[Events]\n"
        "Format: Marked, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    event = "Dialogue: Marked=0,0:00:01.00,0:00:02.00,*Top,,0,0,0,,Up\n"  # us-spelling: ignore
    assert _cues(event, head=head) == ["00:00:01.000 --> 00:00:02.000 line:10%\nUp"]


def test_a_layered_line_is_said_once_and_the_cues_are_in_order() -> None:
    assert _cues(
        _event("Second", start="0:00:05.00", end="0:00:06.00"),
        _event(r"{\pos(640,360)\bord4}SIGN", style="Sign"),
        _event(r"{\pos(640,360)}SIGN", style="Sign"),
        _event("Never shown", start="0:00:09.00", end="0:00:09.00"),
    ) == [
        "00:00:01.000 --> 00:00:03.000 line:50%\n<b>SIGN</b>",
        "00:00:05.000 --> 00:00:06.000\nSecond",
    ]


def test_a_script_without_a_format_line_or_with_a_byte_order_mark_is_still_read() -> None:
    script = "﻿[Script Info]\r\n\r\n[Events]\r\n" + _event("Hello").replace("\n", "\r\n")
    assert to_webvtt(script) == "WEBVTT\n\n00:00:01.000 --> 00:00:03.000\nHello\n"
    assert to_webvtt("[Events]\n") == "WEBVTT\n"


def test_anything_that_is_not_a_script_is_refused() -> None:
    for text in ("", "1\n00:00:01,000 --> 00:00:02,000\nSubRip\n", "WEBVTT\n"):
        with pytest.raises(NotAss):
            to_webvtt(text)
