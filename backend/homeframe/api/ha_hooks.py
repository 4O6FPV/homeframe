"""The house's optional Home Assistant scripts (ha/hooks.py), in the admin.

Read and written by an admin only: Setup → Connections → Home Assistant.
A save sends every TV its config again, since a TV shows or hides the buttons
a hook makes possible (Ask the speaker, Plex in its search).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from homeframe.api.revision import admin_edit
from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.ha.hooks import HOOKS, LEGACY_SCRIPTS, HaHooks
from homeframe.storage.json_store import Edit

log = get_logger(__name__)

router = APIRouter(prefix="/api/setup/ha-hooks", tags=["setup"])


def _public(hooks: HaHooks) -> dict[str, Any]:
    return {
        **hooks.model_dump(mode="json"),
        "hooks": [
            {"id": hook, "label": label, "was": LEGACY_SCRIPTS.get(hook, "")}
            for hook, label in HOOKS.items()
        ],
    }


@router.get("")
def get_hooks(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    return _public(ctx.ha_hooks.get())


@router.put("")
async def put_hooks(
    body: HaHooks,
    edit: Edit = Depends(admin_edit),
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    saved = ctx.ha_hooks.save(body, edit=edit)
    ctx.audit.record(actor=admin.id, action="ha_hooks.save", detail={"hooks": saved.scripts})
    try:
        from homeframe.tv import tvs

        await tvs.push_all()
    except Exception:  # noqa: BLE001 - a TV gets it on its next connect
        log.exception("ha_hooks_tv_push_failed")
    return _public(saved)
