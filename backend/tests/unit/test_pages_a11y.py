"""The pages the server sends itself (sign in, enroll, pair a screen, connect
an assistant, no board, waiting for the server, browser too old) are not in
the browser crawl, so the basics a screen reader, a keyboard and a forced
colors mode need are held here, from the files (issue 133)."""

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

import homeframe

PAGES = Path(homeframe.__file__).parent / "pages"
HTML = sorted(PAGES.glob("*.html"))
CSS = sorted(PAGES.glob("*.css"))


class _Outline(HTMLParser):
    """What the checks below ask of a page, gathered in one pass."""

    def __init__(self) -> None:
        super().__init__()
        self.lang: str | None = None
        self.viewport = ""
        self.title = ""
        self.h1 = 0
        self.landmarks = 0
        self.unnamed_inputs: list[str] = []
        self.silent_errors: list[str] = []
        self.unnamed_buttons = 0
        self._labels = 0
        self._in: list[str] = []
        self._button_text: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        self._in.append(tag)
        if tag == "html":
            self.lang = a.get("lang")
        if tag == "meta" and a.get("name") == "viewport":
            self.viewport = a.get("content") or ""
        if tag == "h1":
            self.h1 += 1
        if tag in ("main", "form"):
            self.landmarks += 1
        if tag == "label":
            self._labels += 1
        if tag == "input":
            self._in.pop()  # a void element: no end tag follows
            named = self._labels > 0 or a.get("aria-label") or a.get("aria-labelledby")
            if a.get("type") != "hidden" and not named:
                self.unnamed_inputs.append(a.get("id") or a.get("name") or "?")
        if tag in ("meta", "link", "br"):
            self._in.pop()
        if "error" in (a.get("class") or "").split() and a.get("role") != "alert":
            self.silent_errors.append(a.get("id") or "?")
        if tag == "button":
            self._button_text = a.get("aria-label") or ""

    def handle_endtag(self, tag: str) -> None:
        if tag == "label":
            self._labels -= 1
        if tag == "button":
            if not (self._button_text or "").strip():
                self.unnamed_buttons += 1
            self._button_text = None
        if tag in self._in:
            while self._in.pop() != tag:
                pass

    def handle_data(self, data: str) -> None:
        if self._in and self._in[-1] == "title":
            self.title += data
        if self._button_text is not None:
            self._button_text += data


def _outline(path: Path) -> _Outline:
    outline = _Outline()
    outline.feed(path.read_text(encoding="utf-8"))
    return outline


def test_there_are_pages_to_check() -> None:
    assert {"login.html", "pair.html", "enroll.html", "offline.html"} <= {p.name for p in HTML}
    assert "auth.css" in {p.name for p in CSS}


@pytest.mark.parametrize("page", HTML, ids=lambda p: p.name)
def test_a_page_says_its_language_and_has_a_title_a_heading_and_a_landmark(page: Path) -> None:
    outline = _outline(page)
    assert outline.lang, "a screen reader picks its voice from <html lang>"
    assert outline.title.strip()
    assert outline.h1 == 1
    assert outline.landmarks >= 1, "the content sits in <main> or a <form>"


@pytest.mark.parametrize("page", HTML, ids=lambda p: p.name)
def test_a_page_can_be_zoomed(page: Path) -> None:
    """Larger text on these pages is the browser's zoom: nothing may switch it off."""
    viewport = _outline(page).viewport.replace(" ", "")
    assert "width=device-width" in viewport
    assert "user-scalable=no" not in viewport
    assert "maximum-scale" not in viewport


@pytest.mark.parametrize("page", HTML, ids=lambda p: p.name)
def test_every_field_and_button_has_a_name_and_every_error_is_announced(page: Path) -> None:
    outline = _outline(page)
    assert outline.unnamed_inputs == [], "a field is inside its <label> (or carries aria-label)"
    assert outline.unnamed_buttons == 0
    # "Wrong password" filled in by script is silent to a screen reader
    # unless the element it lands in is an alert.
    assert outline.silent_errors == []


@pytest.mark.parametrize("sheet", CSS, ids=lambda p: p.name)
def test_focus_is_never_drawn_with_a_shadow_alone(sheet: Path) -> None:
    """A forced-colors mode (Windows High Contrast) drops box shadows: a ring
    made of one, on a rule that also removes the outline, leaves a keyboard
    with no visible focus. A transparent outline is painted there instead."""
    css = re.sub(r"/\*.*?\*/", "", sheet.read_text(encoding="utf-8"), flags=re.S)
    assert not re.search(r"outline\s*:\s*(none|0)\b", css)


def test_the_sign_in_pages_answer_more_contrast_and_less_motion() -> None:
    css = (PAGES / "auth.css").read_text(encoding="utf-8")
    more = css[css.index("@media (prefers-contrast: more)"):]
    assert "--dim: var(--ink)" in more
    assert "--line: var(--ink)" in more
    assert "@media (prefers-reduced-motion: reduce) { button { transition: none; } }" in css
    assert css.count("outline: 2px solid transparent") == 3
