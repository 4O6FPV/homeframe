"""The `homeframe.api.panel_ws` package, as its submodules reach it at runtime.

Tests patch names on the package itself — `log`, `MAX_PENDING_FRAMES` — and
the code has to read the patched value, so the submodules look those names up
through here on each use rather than binding them at import. Imported locally
because the package imports its submodules while it is still loading.
"""

from __future__ import annotations

from types import ModuleType


def package() -> ModuleType:
    """`homeframe.api.panel_ws`, with whatever is patched onto it right now."""
    from homeframe.api import panel_ws

    return panel_ws
