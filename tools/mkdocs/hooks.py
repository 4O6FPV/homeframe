"""MkDocs hooks for the Homeframe docs site (mkdocs.yml `hooks:`).

The site is built from docs/ as it is, so the same Markdown reads well on
GitHub, inside the admin (docs/help, served by the server) and here. Three
things make that work:

1. Links that leave the site. A relative link to a file that is not a page of
   the site (a source file, a README elsewhere in the repository, or a doc the
   site leaves out on purpose: `exclude_docs` in mkdocs.yml) becomes a link to
   that file on GitHub, under `repo_url`. A link to a file that exists nowhere
   is left alone, so `mkdocs build --strict` still fails on it.
2. Pages that include a repository-root file (CONTRIBUTING.md, SECURITY.md,
   CODE_OF_CONDUCT.md): a line `<!-- include-root: NAME.md -->` is replaced by
   that file, its own links rewritten as above. A file that does not exist yet
   leaves a short note instead of failing the build.
3. The troubleshooting page: `<!-- troubleshooting -->` is replaced by the
   "Common problems" section of every help article, grouped as in the nav.
4. The Gallery page (`gallery/`): made from the repository's gallery/ folder
   (tools/gallery/gallery_index.py), with the published index beside it
   (`gallery/index.json`, which every Homeframe's Design → Gallery reads) and
   each entry's package and preview picture under `gallery/<id>/`, and each
   theme compiled (`gallery/<id>/theme.json`) for the demo.

A nav entry whose page is listed in OPTIONAL_PAGES and does not exist yet gets
a stub page, so the nav can name a page another change is still writing.
"""

from __future__ import annotations

import posixpath
import re
import sys
from pathlib import Path

from mkdocs.structure.files import File, Files

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
GALLERY = ROOT / "gallery"

sys.path.insert(0, str(ROOT / "tools" / "gallery"))
import gallery_index  # noqa: E402 - tools/gallery/gallery_index.py

# Pages the nav names before they exist (written by other changes): a stub
# stands in until they land.
OPTIONAL_PAGES = {
    "DEMO.md": (
        "# Try the demo\n\n"
        "A demo house you can run with one command, with no Home Assistant "
        "needed, is on its way. Until it lands, follow "
        "[Getting started](help/getting-started.md).\n"
    ),
}

LINK_RE = re.compile(r"(?<!!)\[([^\]]*)\]\(([^)\s]+)(\s+\"[^\"]*\")?\)")
IMG_RE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)\)")
INCLUDE_RE = re.compile(r"^<!--\s*include-root:\s*([A-Za-z0-9_.-]+)\s*-->\s*$", re.M)
TROUBLE_MARK = "<!-- troubleshooting -->"

_site_pages: set[str] = set()
_repo_blob = ""
_nav_help: list[tuple[str, list[tuple[str, str]]]] = []


def _blob(repo_path: str) -> str:
    return f"{_repo_blob}/{repo_path}"


def _rewrite(markdown: str, src_dir: str, *, from_root: bool = False) -> str:
    """Point links that leave the site at GitHub.

    src_dir: the page's directory relative to docs/ ("" or "help"), or, when
    from_root, the directory relative to the repository root of the file the
    text came from.
    """

    def fix(target: str) -> str | None:
        if re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I) or target.startswith(("#", "/")):
            return None
        path, _, frag = target.partition("#")
        if not path:
            return None
        base = src_dir if from_root else posixpath.join("docs", src_dir)
        repo_path = posixpath.normpath(posixpath.join(base, path))
        if repo_path.startswith("../"):
            return None
        if repo_path.startswith("docs/"):
            rel = repo_path[len("docs/"):]
            if rel in _site_pages:
                if not from_root:
                    return None
                # Text from a root file, shown on a page in docs/ (src of the
                # page is docs/): a link relative to that page.
                return rel + (f"#{frag}" if frag else "")
        if not (ROOT / repo_path).exists():
            # Missing everywhere: leave it, so `mkdocs build --strict` fails on it.
            return None
        return _blob(repo_path) + (f"#{frag}" if frag else "")

    def link(m: re.Match) -> str:
        new = fix(m.group(2))
        if new is None:
            return m.group(0)
        return f"[{m.group(1)}]({new}{m.group(3) or ''})"

    def image(m: re.Match) -> str:
        new = fix(m.group(2))
        if new is None or not new.startswith("http"):
            return m.group(0) if new is None else f"![{m.group(1)}]({new})"
        # An image outside the site: GitHub's raw file, not its blob page.
        return f"![{m.group(1)}]({new.replace('/blob/', '/raw/', 1)})"

    out = []
    # Leave fenced code blocks alone.
    for i, chunk in enumerate(re.split(r"(^```.*?^```[ \t]*$)", markdown, flags=re.M | re.S)):
        if i % 2:
            out.append(chunk)
        else:
            out.append(IMG_RE.sub(image, LINK_RE.sub(link, chunk)))
    return "".join(out)


def _strip_h1(text: str) -> str:
    return re.sub(r"\A\s*#\s[^\n]*\n", "", text, count=1)


def _common_problems(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    m = re.search(r"^## Common problems[^\n]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return m.group(1).strip() if m else ""


def on_config(config, **kwargs):
    global _repo_blob
    _repo_blob = (config.get("repo_url") or "").rstrip("/") + "/blob/main"
    return config


def on_files(files: Files, config, **kwargs):
    for name, body in OPTIONAL_PAGES.items():
        if files.get_file_from_path(name) is None:
            files.append(File.generated(config, name, content=body))
    _gallery(files, config)
    _site_pages.clear()
    _site_pages.update(f.src_uri for f in files.documentation_pages())
    return files


def _gallery(files: Files, config) -> None:
    """The Gallery page, its index and its entries' files (gallery_index.py)."""
    index = gallery_index.build_index(GALLERY)
    files.append(File.generated(config, "gallery/index.md", content=gallery_index.render_page(index)))
    files.append(File.generated(config, "gallery/index.json", content=gallery_index.index_bytes(index)))
    for rel, source in gallery_index.files_of(GALLERY, index):
        files.append(File.generated(config, f"gallery/{rel}", abs_src_path=str(source)))
    # Each theme compiled, for the demo published beside the site (?gallery=<id>).
    for rel, body in gallery_index.compiled_themes(GALLERY, index, required=True):
        files.append(File.generated(config, f"gallery/{rel}", content=body))


def on_nav(nav, config, files, **kwargs):
    # The help articles, grouped as the nav groups them (for troubleshooting).
    _nav_help.clear()

    def walk(items, trail):
        for item in items:
            if item.is_section:
                walk(item.children, trail + [item.title])
            elif item.is_page and item.file.src_uri.startswith("help/"):
                group = " / ".join(trail[1:] or trail) or "Help"
                if not _nav_help or _nav_help[-1][0] != group:
                    _nav_help.append((group, []))
                _nav_help[-1][1].append((item.title or item.file.src_uri, item.file.src_uri))

    walk(nav.items, [])
    return nav


def on_page_markdown(markdown: str, page, config, files, **kwargs):
    src_dir = posixpath.dirname(page.file.src_uri)

    def include(m: re.Match) -> str:
        name = m.group(1)
        path = ROOT / name
        if not path.is_file():
            return f"*{name} is not in the repository yet.*\n"
        body = _strip_h1(path.read_text(encoding="utf-8"))
        return _rewrite(body, posixpath.dirname(name), from_root=True)

    markdown = INCLUDE_RE.sub(include, markdown)

    if TROUBLE_MARK in markdown:
        parts, seen = [], set()
        for group, pages in _nav_help:
            section = []
            for title, uri in pages:
                if uri in seen:
                    continue
                seen.add(uri)
                body = _common_problems(DOCS / uri)
                if not body:
                    continue
                # The article's own links are relative to help/.
                body = re.sub(r"\]\((?![a-z][a-z0-9+.-]*:|#|/)([^)#\s]*)(#[^)\s]*)?\)",
                              lambda mm: f"]({posixpath.normpath(posixpath.join('help', mm.group(1))) if mm.group(1) else uri}{mm.group(2) or ''})",
                              body)
                body = re.sub(r"\]\(#", f"]({uri}#", body)
                section.append(f"### [{title}]({uri})\n\n{body}\n")
            if section:
                parts.append(f"## {group}\n\n" + "\n".join(section))
        markdown = markdown.replace(TROUBLE_MARK, "\n".join(parts))

    return _rewrite(markdown, src_dir)
