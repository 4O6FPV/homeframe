"""Sharing boards and themes as `.homeframe` files (ADMIN-UX-PLAN §8.4–8.5, P2-3). Admin only.

  GET    /api/packages/schema/homeframe-board-v1.json  the published JSON Schema
  GET    /api/packages/templates                       built-in and installed templates
  GET    /api/packages/templates/{id}/assets/{name}    an installed preview picture
  DELETE /api/packages/templates/{id}                  uninstall (to the trash: Activity
                                                       puts it back)
  POST   /api/packages/export                          a board or template as a document,
                                                       with the privacy preview
  POST   /api/packages/inspect?name=                   upload a file (raw body): check it, stage it
  GET    /api/packages/staged/{token}/assets/{name}    a staged preview picture
  POST   /api/packages/staged/{token}/bindings         the binding wizard for a room
  POST   /api/packages/staged/{token}/preview          the board for a room, for the device frame
  POST   /api/packages/staged/{token}/install          what it will change (dry_run), or install

An install goes beside what is there: a template with the same id asks
"Keep both / Replace" (409 until answered), a built-in one is never replaced,
and the board made for a room is a new board on no screen.

A theme file goes through the same steps (inspect, then install) without a
room: it becomes a custom theme beside the others, worn by nothing until
someone chooses it, and a shipped theme of the same id is never replaced.
The community gallery (api/gallery.py) stages its files here too.
"""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response, status
from pydantic import BaseModel, Field, ValidationError

from homeframe.api import window
from homeframe.api.dashboards import board_users, publish_dashboard
from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core import board_templates
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.packages import arrangement, export, schema
from homeframe.packages.export import plural
from homeframe.packages.reader import (
    MAX_PACKAGE,
    Package,
    PackageRefused,
    ThemePackage,
    read_package,
    theme_document,
)
from homeframe.packages.staging import Staged, new_preview_id, staging_of
from homeframe.packages.store import installed_of, to_template
from homeframe.storage.trash import trash_of
from homeframe.themes.contrast import check as contrast_check
from homeframe.themes.schema import Theme
from homeframe.themes.store import ThemeError

log = get_logger(__name__)

router = APIRouter(prefix="/api/packages", tags=["packages"])

# One file is read at a time, off the event loop: decoding pictures takes a
# second or two, which on the loop would stall every screen's socket.
_READING = asyncio.Semaphore(1)
# One install at a time: the conflict check, the free ids and the writes are
# one step, so two installs (two tabs, a retry) can't pick the same id.
_INSTALLING = asyncio.Lock()

_ASSET = r"^[a-z0-9][a-z0-9_-]{0,40}\.webp$"
_ID = r"^[a-z0-9][a-z0-9-]{0,31}$"


def _webp(blob: bytes | None) -> Response:
    if blob is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such picture")
    return Response(
        blob,
        media_type="image/webp",
        headers={
            "Cache-Control": "private, max-age=300",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'",
        },
    )


@router.get("/schema/homeframe-board-v1.json")
def board_schema(_admin: User = Depends(require_admin)) -> dict[str, Any]:
    return schema.json_schema()


def _summary(doc: schema.BoardDoc) -> dict[str, Any]:
    return {
        "id": doc.id,
        "name": doc.name,
        "description": doc.description,
        "author": doc.author,
        "license": doc.license,
        "release": doc.release,
        "min_homeframe": doc.min_homeframe,
        "device_classes": list(doc.device_classes),
        "tiles": [
            {
                "widget": tile.widget,
                "role": tile.bind,
                "describe": doc.roles[tile.bind].describe,
                "optional": doc.roles[tile.bind].optional,
                "supported": tile.widget in schema.WIDGETS,
            }
            for tile in doc.layout.tiles
        ],
        "scenes": list(doc.layout.scenes),
    }


@router.get("/templates")
def templates(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    out: list[dict[str, Any]] = []
    for template in board_templates.TEMPLATES:
        doc = schema.BoardDoc.model_validate(export.from_template(template)[0])
        out.append(
            {**_summary(doc), "id": template.id, "builtin": True, "origin": None, "previews": []}
        )
    for record in installed_of(ctx).records():
        installed: schema.BoardDoc = record["_doc"]
        out.append(
            {
                **_summary(installed),
                "builtin": False,
                "origin": record.get("origin"),
                "boards": [b for b in record.get("boards") or [] if ctx.dashboards.exists(b)],
                "previews": [
                    f"/api/packages/templates/{installed.id}/assets/{p.removeprefix('assets/')}"
                    for p in installed.previews
                ],
                "credits": record.get("credits") or {},
            }
        )
    return {"templates": out}


@router.get("/templates/{template_id}/assets/{name}")
def template_asset(
    template_id: str = Path(pattern=_ID),
    name: str = Path(pattern=_ASSET),
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> Response:
    return _webp(installed_of(ctx).asset(template_id, name))


@router.delete("/templates/{template_id}")
def uninstall(
    template_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    if board_templates.get(template_id) is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Built-in templates stay; they can't be uninstalled."
        )
    installed = installed_of(ctx)
    record = installed.get(template_id)
    if record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That template isn't installed.")
    name = record["_doc"].name
    trash = trash_of(ctx)
    undo = [
        entry["id"] for entry in [trash.keep("template", template_id, name, by=admin.id)] if entry
    ]
    installed.delete(template_id)
    kept: list[str] = []
    for board_id in record.get("boards") or []:
        if not ctx.dashboards.exists(board_id):
            continue
        board = ctx.dashboards.get_draft(board_id) or ctx.dashboards.get_published(board_id)
        board_name = board.name if board else board_id
        if board_users(ctx, board_id):
            kept.append(board_name)
            continue
        entry = trash.keep("board", board_id, board_name, by=admin.id)
        if entry:
            undo.append(entry["id"])
        ctx.dashboards.delete(board_id)
    ctx.audit.record(
        actor=admin.id,
        action="package.uninstall",
        target=template_id,
        detail={"name": name},
        request=request,
    )
    sentence = f"Uninstalled “{name}”. Activity can put it back for 30 days."
    if kept:
        sentence += f" Kept {', '.join(f'“{k}”' for k in kept)}: a screen or room still uses it."
    return {"sentence": sentence, "kept_boards": kept, "undo": undo}


# --- export ------------------------------------------------------------------------


class ExportBody(BaseModel):
    model_config = {"extra": "forbid"}
    template: str | None = Field(default=None, max_length=32)
    board: str | None = Field(default=None, max_length=64)
    theme: str | None = Field(default=None, max_length=48)
    name: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=600)
    author: str | None = Field(default=None, max_length=120)
    #: The license it is shared under; the community gallery takes these two.
    license: Literal["CC0-1.0", "CC-BY-4.0"] | None = None


def _message(error: dict[str, Any]) -> str:
    return str(error.get("msg", "is not allowed")).removeprefix("Value error, ")


def _garages(ctx: AppContext) -> set[str]:
    entities = ctx.registry.snapshot.entities
    return {
        eid
        for eid, entry in entities.items()
        if eid.startswith("cover.") and getattr(entry, "device_class", None) in ("garage", "gate")
    }


@router.post("/export")
def export_one(
    body: ExportBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    if sum(x is not None for x in (body.template, body.board, body.theme)) != 1:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Share a board, a template or a theme, one of them.",
        )
    if body.theme is not None:
        return _export_theme(body, request, ctx, admin)
    left_out: list[str] = []
    pictures = 0
    if body.template is not None:
        builtin = board_templates.get(body.template)
        record = installed_of(ctx).get(body.template) if builtin is None else None
        if builtin is not None:
            raw, left_out = export.from_template(builtin)
        elif record is not None:
            # An installed one is shared again as it came, pictures aside: they
            # were the sharer's, and a plain file carries none.
            raw = record["document"] | {"previews": []}
        else:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such template.")
    else:
        board = ctx.dashboards.get_draft(body.board) or ctx.dashboards.get_published(body.board)
        if board is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such board.")
        config = window._window_of(board)  # noqa: SLF001 - the one reader of a window board
        if config is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Only a room's board, made of tiles, can be shared.",
            )
        job_id = config.get("job")
        job = board_templates.get(job_id) or installed_of(ctx).template(job_id or "")
        raw, left_out = export.from_board(
            config,
            job=job,
            garages=_garages(ctx),
            arrange=board.arrange.model_dump(mode="json") if board.arrange else None,
        )
        if not raw["layout"]["tiles"]:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "This board has no tiles another home could use.",
            )
    if body.name is not None:
        raw = {**raw, "name": body.name, "id": export.slug(body.name)}
    if body.description is not None:
        raw = {**raw, "description": body.description}
    if body.author is not None:
        raw = {**raw, "author": body.author}
    if body.license is not None:
        raw = {**raw, "license": body.license}
    raw = export.floor(raw)
    try:
        doc = schema.BoardDoc.model_validate(raw)
    except ValidationError as error:
        first = error.errors()[0]
        where = ".".join(str(p) for p in first.get("loc", ()))
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"The {where or 'board'} {_message(first)}.",
        ) from error
    ctx.audit.record(
        actor=admin.id,
        action="package.export",
        target=doc.id,
        detail={"name": doc.name},
        request=request,
    )
    return {
        "document": doc.model_dump(mode="json", by_alias=True),
        "file_name": f"{doc.id}.homeframe",
        "privacy": export.privacy(doc, left_out, pictures),
    }


def _export_theme(
    body: ExportBody, request: Request, ctx: AppContext, admin: User
) -> dict[str, Any]:
    """A theme as a `homeframe-theme` file. A theme is tokens and closed
    choices, so the only words in it are its name, description, author and
    gallery notes; the file is read back through the importer's own rules
    before it is offered, so what downloads is what another Homeframe takes."""
    theme = ctx.themes.get(body.theme or "")
    if theme is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such theme.")
    raw = theme.dump()
    raw.pop("$schema", None)
    # The theme format's floor, not this server's version (as a board's).
    raw["min_homeframe"] = THEME_FLOOR
    if body.name is not None:
        raw["name"] = body.name
        raw["id"] = export.slug(body.name)
    if body.description is not None:
        raw["description"] = body.description
    if body.author is not None:
        raw["author"] = body.author
    if body.license is not None:
        raw["license"] = body.license
    try:
        shared = theme_document(raw)
    except PackageRefused as refusal:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(refusal)) from refusal
    ctx.audit.record(
        actor=admin.id,
        action="package.export",
        target=shared.id,
        detail={"name": shared.name, "kind": "theme"},
        request=request,
    )
    return {
        "document": shared.dump(),
        "file_name": f"{shared.id}.homeframe",
        "privacy": theme_privacy(shared),
    }


#: The first Homeframe that reads a theme file.
THEME_FLOOR = schema.FORMAT_FLOOR


def theme_privacy(theme: Theme) -> dict[str, list[str]]:
    """What a theme file holds, said in full, and what it never does."""
    typed = [
        part
        for part, there in (
            ("its description", theme.description),
            ("the author’s name", theme.author),
        )
        if there
    ]
    included = [
        "The name “" + theme.name + "”" + ((", " + " and ".join(typed)) if typed else ""),
        "Its colors for the day, evening, night and resting, and the six device colors",
        "Its typefaces, shapes, spacing and motion, chosen from the ones Homeframe has",
    ]
    if any(theme.notes.model_dump().values()):
        included.append("Its notes for the gallery")
    if theme.photo:
        included.append("The name of one of Homeframe’s own pictures, not the picture")
    return {"included": included, "never": list(export.NEVER), "left_out": []}


# --- import --------------------------------------------------------------------------


def _conflict(ctx: AppContext, template_id: str) -> dict[str, Any] | None:
    builtin = board_templates.get(template_id)
    if builtin is not None:
        return {"id": builtin.id, "name": builtin.name, "builtin": True}
    doc = installed_of(ctx).doc(template_id)
    return {"id": doc.id, "name": doc.name, "builtin": False} if doc else None


def _theme_conflict(ctx: AppContext, theme_id: str) -> dict[str, Any] | None:
    theme = ctx.themes.get(theme_id)
    if theme is None:
        return None
    return {"id": theme.id, "name": theme.name, "builtin": ctx.themes.is_shipped(theme_id)}


def _theme_summary(ctx: AppContext, theme: Theme) -> dict[str, Any]:
    report = contrast_check(theme)
    stages = theme.tokens.stages
    return {
        "kind": "theme",
        "id": theme.id,
        "name": theme.name,
        "description": theme.description,
        "author": theme.author,
        "license": theme.license,
        "min_homeframe": theme.min_homeframe,
        "line": theme.notes.line,
        "swatch": {
            stage: {
                "paper": getattr(stages, stage).paper,
                "card": getattr(stages, stage).card,
                "ink": getattr(stages, stage).ink,
                "accent": getattr(stages, stage).accent,
            }
            for stage in ("day", "evening", "night", "resting")
        },
        "contrast": {
            "ok": report.ok,
            "failing": [f"{p.stage}: {p.name}" for p in report.failures][:12],
        },
        "conflict": _theme_conflict(ctx, theme.id),
        "privacy": theme_privacy(theme),
    }


def stage_package(
    ctx: AppContext,
    package: Package | ThemePackage,
    file_name: str,
    admin: User,
    *,
    source: str = "file",
    entry: str | None = None,
) -> dict[str, Any]:
    """Hold a checked file for the next steps, and say what it is."""
    token = staging_of(ctx).stage(package, file_name, admin.id, source=source, entry=entry)
    if isinstance(package, ThemePackage):
        return {
            "token": token,
            "summary": {
                **_theme_summary(ctx, package.theme),
                "sha256": package.sha256,
                "file_name": file_name,
                "notes": package.notes,
                "source": source,
            },
        }
    doc = package.doc
    return {
        "token": token,
        "summary": {
            **_summary(doc),
            "kind": "board",
            "sha256": package.sha256,
            "file_name": file_name,
            "notes": package.notes,
            "conflict": _conflict(ctx, doc.id),
            "previews": [
                f"/api/packages/staged/{token}/assets/{p.removeprefix('assets/')}"
                for p in doc.previews
            ],
            "credits": package.credits,
            "privacy": export.privacy(doc, [], len(package.assets)),
            "source": source,
        },
    }


async def read_checked(data: bytes) -> Package | ThemePackage:
    """The reader, one file at a time and off the loop; a refusal is a 422."""
    try:
        async with _READING:
            return await asyncio.to_thread(read_package, data)
    except PackageRefused as refusal:
        log.info("package_refused", reason=str(refusal)[:200])
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(refusal)) from refusal


def _file_name(name: str | None) -> str:
    base = (name or "").replace("\\", "/").rsplit("/", 1)[-1][:80]
    try:
        return schema.clean_text(base) or "a file"
    except ValueError:
        return "a file"


async def _body(request: Request) -> bytes:
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_PACKAGE:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "This file is bigger than 5 MB, the most a .homeframe file can be.",
        )
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_PACKAGE:
            raise HTTPException(
                status.HTTP_413_CONTENT_TOO_LARGE,
                "This file is bigger than 5 MB, the most a .homeframe file can be.",
            )
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("/inspect")
async def inspect(
    request: Request,
    name: str | None = None,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    data = await _body(request)
    package = await read_checked(data)
    return stage_package(ctx, package, _file_name(name), admin)


def _staged(ctx: AppContext, token: str, admin: User) -> Staged:
    staged = staging_of(ctx).get(token, admin.id)
    if staged is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "That file is no longer waiting; choose it again."
        )
    return staged


def _board_staged(ctx: AppContext, token: str, admin: User) -> tuple[Staged, Package]:
    """A staged board; a theme has no room or tiles to bind."""
    staged = _staged(ctx, token, admin)
    if not isinstance(staged.package, Package):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "This file is a theme; it has no tiles to place."
        )
    return staged, staged.package


@router.get("/staged/{token}/assets/{name}")
def staged_asset(
    token: str = Path(max_length=64),
    name: str = Path(pattern=_ASSET),
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> Response:
    return _webp(_board_staged(ctx, token, admin)[1].assets.get(name))


class RoomBody(BaseModel):
    model_config = {"extra": "forbid"}
    room: str = Field(max_length=64)


def _options(doc: schema.BoardDoc, plan: dict[str, Any]) -> list[dict[str, Any]]:
    """Each role, the room's candidates of its kind, and the one suggested:
    the n-th of a kind for the n-th role of it, the room's own (default) first."""
    seen: dict[str, int] = {}
    out = []
    for tile in doc.layout.tiles:
        role = doc.roles[tile.bind]
        nth = seen.get(tile.widget, 0)
        seen[tile.widget] = nth + 1
        kind_of = [c for c in plan["candidates"] if str(c["key"]).split(":", 1)[0] == tile.widget]
        ordered = [c for c in kind_of if c.get("default", True)] + [
            c for c in kind_of if not c.get("default", True)
        ]
        suggested = (
            ordered[nth]["key"]
            if nth < len(ordered) and ordered[nth].get("default", True)
            else None
        )
        out.append(
            {
                "role": tile.bind,
                "widget": tile.widget,
                "describe": role.describe,
                "optional": role.optional,
                "supported": tile.widget in schema.WIDGETS,
                "options": [{"key": c["key"], "label": c["label"]} for c in ordered],
                "suggested": suggested,
            }
        )
    return out


@router.post("/staged/{token}/bindings")
async def bindings(
    token: str,
    body: RoomBody,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    _staged_file, package = _board_staged(ctx, token, admin)
    inputs = await window._inputs(ctx, body.room)  # noqa: SLF001
    return {
        "room": {"id": body.room, "name": inputs["name"]},
        "roles": _options(package.doc, inputs["plan"]),
    }


class BindBody(BaseModel):
    model_config = {"extra": "forbid"}
    room: str | None = Field(default=None, max_length=64)
    #: role → candidate key; a role left out takes the suggestion, null leaves it empty.
    bindings: dict[str, str | None] = Field(default_factory=dict, max_length=schema.MAX_TILES)
    on_conflict: Literal["keep_both", "replace"] | None = None
    dry_run: bool = False


async def _built(
    ctx: AppContext,
    package: Package,
    room_id: str,
    chosen: dict[str, str | None],
    *,
    board_id: str,
    template_id: str,
    name: str,
) -> tuple[Any, dict[str, Any], list[str]]:
    """The board an install would make for the room, and its tiles' labels."""
    inputs = await window._inputs(ctx, room_id)  # noqa: SLF001
    plan = inputs["plan"]
    labels = {c["key"]: c["label"] for c in plan["candidates"]}
    picks: list[window.TilePick] = []
    picked_roles: dict[int, str] = {}
    for option in _options(package.doc, plan):
        key = chosen[option["role"]] if option["role"] in chosen else option["suggested"]
        if key is None:
            continue
        if key not in [o["key"] for o in option["options"]] or key in [p.key for p in picks]:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                f"{option['describe']}: choose one of the room's own, or leave it empty.",
            )
        picked_roles[len(picks)] = option["role"]
        picks.append(window.TilePick(key=key))
    if not picks:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Choose at least one of the room's own for a tile.",
        )
    template = to_template(package.doc.model_copy(update={"id": template_id}))
    scenes = board_templates.pick(template, [], plan["scenes"])["scenes"]
    dashboard, config = await window.compose_board(
        ctx,
        room_id,
        inputs,
        board_id=board_id,
        tiles=picks,
        scenes=scenes,
        chosen=template,
        name=f"{name} · {inputs['name']}",
    )
    # The shared arrangement (#149), on the tiles this room was bound to.
    shared = package.doc.layout.arrange
    if shared is not None and len(config.get("tiles") or []) == len(picks):
        arranged = arrangement.adopt(
            shared.model_dump(mode="json", exclude_defaults=True), config["tiles"], picked_roles
        )
        if arranged is not None:
            dashboard = dashboard.model_copy(update={"arrange": arranged})
    return dashboard, config, [labels.get(p.key, p.key) for p in picks]


@router.post("/staged/{token}/preview")
async def preview(
    token: str,
    body: BindBody,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    _staged_file, package = _board_staged(ctx, token, admin)
    if not body.room:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Choose a room to preview it in."
        )
    doc = package.doc
    dashboard, _config, labels = await _built(
        ctx,
        package,
        body.room,
        body.bindings,
        board_id=new_preview_id(),
        template_id=doc.id,
        name=doc.name,
    )
    return {"board_id": staging_of(ctx).preview(dashboard), "tiles": labels}


def _free_id(taken: Any, base: str, limit: int) -> str:
    for n in range(2, 100):
        suffix = f"-{n}"
        candidate = f"{base[: limit - len(suffix)]}{suffix}"
        if not taken(candidate):
            return candidate
    raise HTTPException(status.HTTP_409_CONFLICT, "Too many copies of this one already.")


@router.post("/staged/{token}/install")
async def install(
    token: str,
    body: BindBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    if body.dry_run:
        return await _install(token, body, request, ctx, admin)
    async with _INSTALLING:
        return await _install(token, body, request, ctx, admin)


async def _install(
    token: str, body: BindBody, request: Request, ctx: AppContext, admin: User
) -> dict[str, Any]:
    # Read again under the lock: a second install from the same file finds it gone.
    staged = _staged(ctx, token, admin)
    if isinstance(staged.package, ThemePackage):
        return await _install_theme(token, staged, staged.package, body, request, ctx, admin)
    package = staged.package
    doc = package.doc
    installed = installed_of(ctx)
    conflict = _conflict(ctx, doc.id)
    if conflict and body.on_conflict is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "message": f"You already have “{conflict['name']}”. Keep both, or replace it?",
                "conflict": conflict,
            },
        )
    if conflict and conflict["builtin"] and body.on_conflict == "replace":
        raise HTTPException(
            status.HTTP_409_CONFLICT, "A built-in template can't be replaced; keep both instead."
        )
    template_id, name = doc.id, doc.name
    changes: list[str] = []
    if conflict and body.on_conflict == "keep_both":
        template_id = _free_id(
            lambda i: board_templates.get(i) is not None or installed.exists(i), doc.id, 32
        )
        name = f"{doc.name} ({template_id.rsplit('-', 1)[-1]})"[:60]
        changes.append(f"Adds the template “{name}” beside the one you have.")
    elif conflict:
        changes.append(
            f"Replaces the template “{conflict['name']}”. "
            "The one it replaces stays in Activity for 30 days."
        )
    else:
        changes.append(f"Adds the template “{name}”.")
    final = doc.model_copy(update={"id": template_id, "name": name})

    board_id = None
    dashboard = None
    if body.room:
        board_id = f"{template_id}-{body.room.replace('_', '')}"[:64]
        if ctx.dashboards.exists(board_id):
            board_id = _free_id(ctx.dashboards.exists, board_id, 64)
        dashboard, _config, labels = await _built(
            ctx,
            package,
            body.room,
            body.bindings,
            board_id=board_id,
            template_id=template_id,
            name=name,
        )
        count = len(labels)
        changes.append(
            f"Adds the board “{dashboard.name}”, with {plural(count, 'tile')}: {', '.join(labels)}."
        )
        changes.append("No screen changes until you choose this board for one.")
    else:
        changes.append("Changes nothing until you use it for a room.")
    changes += package.notes
    if body.dry_run:
        return {"changes": changes, "conflict": conflict}

    action = "package.install"
    boards = [board_id] if board_id else []
    if conflict and body.on_conflict == "replace":
        old = installed.get(doc.id) or {}
        # The boards the replaced install made stay this template's, so
        # uninstalling the new one tidies them up too.
        boards += [b for b in old.get("boards") or [] if b not in boards]
        trash_of(ctx).keep("template", doc.id, conflict["name"], by=admin.id)
        installed.delete(doc.id)
        action = "package.replace"
    installed.put(
        final,
        assets=package.assets,
        credits=package.credits,
        origin={
            "source": staged.source,
            **({"entry": staged.entry} if staged.entry else {}),
            "file_name": staged.file_name,
            "sha256": package.sha256,
            "release": doc.release,
            "installed_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "by": admin.id,
        },
        boards=boards,
    )
    if dashboard is not None and board_id is not None:
        ctx.dashboards.save_draft(dashboard)
        await publish_dashboard(board_id, ctx=ctx, _admin=admin, force=False)
    staging_of(ctx).drop(token)
    ctx.audit.record(
        actor=admin.id,
        action=action,
        target=template_id,
        detail={
            "name": name,
            "release": doc.release,
            "board": board_id,
            "sha256": package.sha256,
            "source": staged.source,
        },
        request=request,
    )
    log.info("package_installed", template=template_id, board=board_id, at=time.time())
    return {
        "template": {"id": template_id, "name": name},
        "board_id": board_id,
        "changes": changes,
    }


async def _install_theme(
    token: str,
    staged: Staged,
    package: ThemePackage,
    body: BindBody,
    request: Request,
    ctx: AppContext,
    admin: User,
) -> dict[str, Any]:
    """A theme file becomes a custom theme beside the others, worn by nothing
    until someone chooses it. Replacing one the house wears changes those
    screens at once, and says so first."""
    from homeframe.api.themes import _tell, _worn  # the themes page's own: who wears it

    theme = package.theme
    if body.room:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "A theme isn't installed for a room."
        )
    conflict = _theme_conflict(ctx, theme.id)
    if conflict and body.on_conflict is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "message": f"You already have “{conflict['name']}”. Keep both, or replace it?",
                "conflict": conflict,
            },
        )
    if conflict and conflict["builtin"] and body.on_conflict == "replace":
        raise HTTPException(
            status.HTTP_409_CONFLICT, "A built-in theme can't be replaced; keep both instead."
        )
    theme_id, name = theme.id, theme.name
    changes: list[str] = []
    replacing = bool(conflict and body.on_conflict == "replace")
    worn = _worn(ctx, theme.id) if replacing else (False, False)
    if conflict and not replacing:
        theme_id = _free_id(lambda i: ctx.themes.get(i) is not None, theme.id, 48)
        name = f"{theme.name} ({theme_id.rsplit('-', 1)[-1]})"[:60]
        changes.append(f"Adds the theme “{name}” beside the one you have.")
    elif replacing:
        changes.append(
            f"Replaces the theme “{conflict['name']}”. "
            "The one it replaces stays in Activity for 30 days."
        )
        if any(worn):
            changes.append("Screens wearing it change to the new one at once.")
    else:
        changes.append(f"Adds the theme “{name}”.")
    if not replacing or not any(worn):
        changes.append("No screen changes until you choose it under Design → Themes.")
    if not contrast_check(theme).ok:
        changes.append(
            "Some of its colors are hard to read against each other. "
            "The theme editor shows which, and Fix contrast mends them."
        )
    changes += package.notes
    if body.dry_run:
        return {"changes": changes, "conflict": conflict}

    final = theme.model_copy(update={"id": theme_id, "name": name})
    origin = {
        "kind": "import",
        "source": staged.source,
        **({"entry": staged.entry} if staged.entry else {}),
        "file_name": staged.file_name,
        "sha256": package.sha256,
        "installed_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "by": admin.id,
    }
    action = "package.install_theme"
    kept = None
    try:
        if replacing:
            kept = trash_of(ctx).keep("theme", theme.id, conflict["name"], by=admin.id)
            action = "package.replace_theme"
        ctx.themes.install(final, origin=origin, replace=replacing)
    except ThemeError as error:
        if kept:  # nothing was replaced: nothing to put back
            trash_of(ctx)._drop(kept["id"])  # noqa: SLF001
        raise HTTPException(error.status, str(error)) from error
    staging_of(ctx).drop(token)
    reloaded = await _tell(ctx, panels=worn[0], tvs=worn[1]) if any(worn) else 0
    ctx.audit.record(
        actor=admin.id,
        action=action,
        target=theme_id,
        detail={"name": name, "sha256": package.sha256, "source": staged.source},
        request=request,
    )
    log.info("theme_package_installed", theme=theme_id, at=time.time())
    return {
        "theme": {"id": theme_id, "name": name},
        "board_id": None,
        "changes": changes,
        "panels_reloaded": reloaded,
    }
