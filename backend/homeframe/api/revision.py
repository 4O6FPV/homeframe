"""The revision an admin edit was made from — optimistic concurrency.

Two tabs (or two people) can have the same room, screen, person or setting open.
Each record carries a `revision`; the admin sends back the one it loaded as
`?if_revision=`, and a save made from an older copy is refused with 409 (the
handler in app.py) instead of quietly undoing the other save. Dashboards had
this first (api/dashboards.py); this is the same parameter for everything else.
"""

from __future__ import annotations

from fastapi import Query

from homeframe.storage.json_store import Edit

#: What a refused save says, here and in the admin (api/http.ts).
STALE_MESSAGE = "Changed elsewhere — reload to see the latest."


def admin_edit(
    if_revision: int | None = Query(
        default=None,
        ge=0,
        description="Revision the editor loaded; the save is refused if it has moved on.",
    ),
) -> Edit:
    """A FastAPI dependency: this request is an edit, made from `if_revision`."""
    return Edit(expected=if_revision)
