"""The help articles (docs/help/*.md): listed, read and searched.

Short, task-focused Markdown in the repo, so they are reviewed like code and
carry no PII (scripts/check-private.sh). The image ships them at
/app/docs/help (deploy/Dockerfile); a source checkout reads the repo's own.
Every badge and "What you need" line links to one by its name, and the admin
renders it as text (never as HTML) in its help sheet.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
MAX_BYTES = 64 * 1024


def help_dir() -> Path | None:
    candidates = [
        os.environ.get("HOMEFRAME_HELP_DIR", ""),
        "/app/docs/help",
        str(Path(__file__).resolve().parents[3] / "docs" / "help"),
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_dir():
            return Path(candidate)
    return None


@dataclass(frozen=True)
class Article:
    name: str
    title: str
    body: str

    def summary(self) -> str:
        for line in self.body.splitlines()[1:]:
            text = line.strip()
            if text and not text.startswith("#"):
                return re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text).replace("**", "")[:200]
        return ""


@lru_cache(maxsize=1)
def articles() -> dict[str, Article]:
    where = help_dir()
    if where is None:
        return {}
    out: dict[str, Article] = {}
    for path in sorted(where.glob("*.md")):
        name = path.stem
        if not NAME.match(name) or path.stat().st_size > MAX_BYTES:
            continue
        body = path.read_text("utf-8")
        first = next((line for line in body.splitlines() if line.startswith("# ")), f"# {name}")
        out[name] = Article(name, first[2:].strip(), body)
    return out


def get(name: str) -> Article | None:
    if not NAME.match(name):
        return None
    return articles().get(name)


def search(query: str, limit: int = 20) -> list[tuple[Article, str]]:
    """Articles matching every word of `query`, title matches first, each with
    the line that matched (for the result list)."""
    words = [w for w in re.findall(r"\w+", query.lower()) if len(w) > 1][:8]
    if not words:
        return []
    scored: list[tuple[int, Article, str]] = []
    for article in articles().values():
        title, body = article.title.lower(), article.body.lower()
        if not all(w in title or w in body for w in words):
            continue
        score = sum(5 for w in words if w in title) + sum(body.count(w) for w in words)
        line = next(
            (
                ln.strip()
                for ln in article.body.splitlines()[1:]
                if any(w in ln.lower() for w in words)
            ),
            "",
        )
        scored.append((score, article, line.lstrip("#-*0123456789. ")[:200]))
    scored.sort(key=lambda item: (-item[0], item[1].title))
    return [(article, line) for _, article, line in scored[:limit]]
