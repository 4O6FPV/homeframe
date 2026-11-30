"""The <script> elements of a page, read with a real HTML parser.

Tests that pin "this page runs only this script" used a regex over the text,
which a parser-shaped difference (an upper-case <SCRIPT>, an attribute order)
slips past. html.parser reads tags the way a browser's tokenizer names them:
case-folded, attributes split out.
"""

from __future__ import annotations

from html.parser import HTMLParser


class _Scripts(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.found: list[dict[str, str | None]] = []
        self._inside: dict[str, str | None] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script":
            self._inside = dict(attrs)
            self._inside["#text"] = ""
            self.found.append(self._inside)

    def handle_data(self, data: str) -> None:
        if self._inside is not None:
            self._inside["#text"] = (self._inside["#text"] or "") + data

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self._inside = None


def scripts(html: str) -> list[dict[str, str | None]]:
    """Each <script>'s attributes (a bare attribute is None), plus its body as "#text"."""
    parser = _Scripts()
    parser.feed(html)
    parser.close()
    return parser.found
