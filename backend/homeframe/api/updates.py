"""The update center: the server, the screens, the TVs and the tablets in one
place (Settings → System → Updates). Admin only.

  GET  /api/updates            everything: this server's version and how it
                               updates, the screens' software, each TV's and
                               tablet's app version
  PUT  /api/updates/settings   {policy: notify | security | off}
  POST /api/updates/check      check GitHub now (not for the add-on, nor "off")
  POST /api/updates/install    {version}: through the optional helper only
  POST /api/updates/rollback   through the optional helper only

How each install path updates is system/server_update.py; the helper that
does one-tap updates for a Docker install is system/helper.py.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.system import server_update as su

log = get_logger(__name__)

router = APIRouter(prefix="/api/updates", tags=["updates"])


def _commands(install: str, latest: str | None) -> dict[str, list[str]]:
    """What to type when there is no helper, by install path."""
    repo = su.repository()
    image = (
        f"ghcr.io/{repo.split('/')[0].lower()}/homeframe" if repo else "ghcr.io/<owner>/homeframe"
    )
    version = latest or "<version>"
    if install == "docker":
        verify = []
        if repo:
            verify = [
                f"cosign verify {image}:{version} \\\n"
                "  --certificate-identity-regexp "
                f"'^https://github.com/{repo}/\\.github/workflows/release\\.yml@' \\\n"
                "  --certificate-oidc-issuer https://token.actions.githubusercontent.com"
            ]
        return {
            "verify": verify,
            "update": [
                f"# in .env, beside compose.yml: HOMEFRAME_IMAGE={image}:{version}",
                "docker compose pull server announce",
                "docker compose up -d server announce",
            ],
            "rollback": [
                f"# in .env: HOMEFRAME_IMAGE={image}:<the version you had>",
                "docker compose up -d server announce",
            ],
        }
    if install == "source":
        return {
            "verify": [],
            "update": ["git pull", "deploy/build.sh", "docker compose up -d"],
            "rollback": [
                "docker images homeframe-local/server",
                "HOMEFRAME_BUILD=<tag> docker compose up -d server announce",
            ],
        }
    return {"verify": [], "update": [], "rollback": []}


async def _server(ctx: AppContext) -> dict[str, Any]:
    service = su.updates_of(ctx)
    install = su.install_path()
    last = service.last_check() or {}
    available = service.available()
    helper = su.helper_status() if install == "docker" else None
    addon = None
    if install == "addon":
        try:
            addon = await su.addon_info()
        except Exception as exc:  # noqa: BLE001 - said in the admin
            log.info("addon_update_info_failed", error=type(exc).__name__)
            addon = {"error": True}
    return {
        "version": su.running_version(),
        "install": install,
        "policy": service.settings().policy,
        "checks": service.checks(),
        "published": su.repository() is not None,
        "last_check": (
            {"at": last.get("at"), "ok": last.get("ok"), "error": last.get("error")}
            if last
            else None
        ),
        "latest": available,
        "addon": addon,
        "helper": (
            {
                "state": helper.get("state"),
                "step": helper.get("step"),
                "message": helper.get("message"),
                "action": helper.get("action"),
                "version": helper.get("version"),
                "can_roll_back": bool(helper.get("can_roll_back")),
                "previous": (helper.get("previous") or {}).get("version"),
            }
            if helper
            else None
        ),
        "commands": _commands(install, (available or {}).get("version")),
    }


def _devices(request: Request, ctx: AppContext) -> dict[str, list[dict[str, Any]]]:
    from homeframe.api.status import screens

    tvs: list[dict[str, Any]] = []
    tablets: list[dict[str, Any]] = []
    try:
        from homeframe.tv import tvs as tv_store

        versions = {str(t["id"]): t.get("app_version") or None for t in tv_store.listing()}
    except Exception:  # noqa: BLE001 - no TV store: no TVs
        versions = {}
    for entry in screens(request, ctx):
        row = {
            "id": entry["id"],
            "name": entry["name"],
            "href": entry["href"],
            "state": (entry.get("status") or {}).get("state"),
        }
        if entry.get("source") == "tv":
            tvs.append({**row, "version": versions.get(str(entry["id"]))})
        elif entry.get("kind") == "tablet":
            panel = ctx.panels.get(entry["id"])
            version = getattr(getattr(panel, "health", None), "agent_version", None)
            tablets.append({**row, "version": version})
    for row in tvs + tablets:
        row["behind"] = su.newer(su.running_version(), row.get("version"))
    return {"tvs": tvs, "tablets": tablets}


def _screens(ctx: AppContext) -> dict[str, Any]:
    from homeframe.api.agent import shipped_agent_version
    from homeframe.api.screen_updates import _pis
    from homeframe.provision.updates import software_of

    shipped = shipped_agent_version()
    records = software_of(ctx).all()
    pis = _pis(ctx)
    behind = sum(
        1
        for p in pis
        if shipped and (records.get(p.id) or {}).get("version") not in (None, shipped)
    )
    return {"shipped": shipped, "total": len(pis), "behind": behind}


async def _centre(request: Request, ctx: AppContext) -> dict[str, Any]:
    try:
        screens = _screens(ctx)
    except Exception:  # noqa: BLE001 - one part unreadable must not blank the page
        log.exception("update_centre_screens_failed")
        screens = {"shipped": None, "total": 0, "behind": 0}
    return {"server": await _server(ctx), "screens": screens, **_devices(request, ctx)}


@router.get("")
async def centre(
    request: Request, ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    return await _centre(request, ctx)


@router.put("/settings")
async def set_settings(
    body: su.UpdateSettings,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    su.updates_of(ctx).set_settings(body)
    ctx.audit.record(
        actor=admin.id,
        action="server.update_policy",
        detail={"policy": body.policy},
        request=request,
    )
    return await _centre(request, ctx)


@router.post("/check")
async def check_now(
    request: Request, ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    service = su.updates_of(ctx)
    if not service.checks():
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This Homeframe does not check for updates (it is off, or Home Assistant updates it).",
        )
    await service.check()
    return await _centre(request, ctx)


class Install(BaseModel):
    version: str = Field(pattern=r"^\d{1,5}\.\d{1,5}\.\d{1,5}$")


def _helper_ready() -> dict[str, Any]:
    if su.install_path() != "docker":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only a Docker install updates from here.")
    helper = su.helper_status()
    if helper is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The updater helper is not running, so the update has to be typed (see the commands).",
        )
    if helper.get("state") == "working":
        raise HTTPException(status.HTTP_409_CONFLICT, "The updater is busy. Wait for it to finish.")
    return helper


@router.post("/install")
async def install(
    body: Install,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    _helper_ready()
    available = su.updates_of(ctx).available()
    if not available or available.get("version") != body.version:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "That is not the newest version. Check again."
        )
    rid = su.ask_helper("update", body.version)
    ctx.audit.record(
        actor=admin.id,
        action="server.update",
        target=body.version,
        detail={"version": body.version},
        request=request,
    )
    return {"request": rid, **await _centre(request, ctx)}


@router.post("/rollback")
async def rollback(
    request: Request, ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin)
) -> dict[str, Any]:
    helper = _helper_ready()
    if not helper.get("can_roll_back"):
        raise HTTPException(status.HTTP_409_CONFLICT, "There is no earlier version to go back to.")
    rid = su.ask_helper("rollback")
    previous = (helper.get("previous") or {}).get("version")
    ctx.audit.record(
        actor=admin.id,
        action="server.rollback",
        target=previous,
        detail={"version": previous},
        request=request,
    )
    return {"request": rid, **await _centre(request, ctx)}
