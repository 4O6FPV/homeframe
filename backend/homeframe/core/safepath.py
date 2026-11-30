"""One way to turn a name from a request into a file under a known folder.

Every route that serves or removes a file by an id it was given (a picture ref,
an icon's package, a test build's version) builds the path here, so a name like
`..` or `a/../../etc` can never reach outside the folder it is meant for.

`inside()` normalises the joined path and checks it still starts with the
folder: the check code scanners (CodeQL's py/path-injection) recognise, so the
guard is visible to them as well as to a reader. It does not resolve symlinks:
a bundled-pictures folder may hold links to the house's own photo share, and
those keep working.
"""

from __future__ import annotations

import os


class PathEscape(ValueError):
    """The name would have left its folder."""


def inside(base: str | os.PathLike[str], *parts: str) -> str:
    """`base` joined with `parts`, normalised; `PathEscape` if that leaves `base`
    (or is `base` itself: a name always names something in it)."""
    root = os.path.normpath(os.path.abspath(os.fspath(base)))
    path = os.path.normpath(os.path.join(root, *parts))
    if not path.startswith(root.rstrip(os.sep) + os.sep):
        raise PathEscape(f"{path!r} is outside {root!r}")
    return path
