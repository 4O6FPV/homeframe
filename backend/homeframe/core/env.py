"""Environment variables under the project's name, with the old one still read.

The project was called hadash, and every installed server's compose file sets
HADASH_* variables. HOMEFRAME_* is the name now; HADASH_* keeps working as a
fallback so nobody's install breaks on upgrade, and when both are set the new
name wins. `Settings` gets the same rule through its sources (settings.py);
this is the same rule for the few places that read os.environ directly.
"""

from __future__ import annotations

import os

PREFIX = "HOMEFRAME_"
LEGACY_PREFIX = "HADASH_"


def getenv(name: str, default: str | None = None) -> str | None:
    """`HOMEFRAME_<name>`, else `HADASH_<name>`, else `default`.

    `name` is given without a prefix: `getenv("TV_DATA")`.
    """
    for prefix in (PREFIX, LEGACY_PREFIX):
        value = os.environ.get(prefix + name)
        if value is not None:
            return value
    return default
