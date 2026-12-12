"""Devices people already own (#148): the guide's catalog.

  GET /api/owned-devices   every adoptable wall panel and photo frame
                           (panels/devices.py) and the e-readers
                           (eink/readers.py): how each is added, its limits,
                           its steps and where they were read.

Linking a screen to its device and its own relays is the screen's own PATCH
(`device_model`, `own_entities`; api/panels.py).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from homeframe.auth.deps import require_admin
from homeframe.auth.users import User
from homeframe.eink import readers
from homeframe.panels import devices

router = APIRouter(prefix="/api", tags=["panels"])


@router.get("/owned-devices")
def owned_devices(_admin: User = Depends(require_admin)) -> dict:
    return {
        "devices": devices.catalog(),
        "readers": [
            {
                "client": client,
                **info,
                "models": [r.name for r in readers.READERS if r.client == client],
            }
            for client, info in readers.CLIENTS.items()
        ],
        "min_android": "Android 11",
        "min_webview": devices.MIN_WEBVIEW,
        "read_on": devices.READ_ON,
    }
