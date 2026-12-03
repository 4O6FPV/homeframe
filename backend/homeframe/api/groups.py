"""Groups API.

Read is `require_viewer` — a panel resolves group membership to know which
entities to subscribe to and which to operate. Everything that writes is admin.

The endpoint worth reading is `/suggested`: it turns Home Assistant's area
registry into the groups somebody would have built by hand, so the builder opens
with "Kitchen lights" already offered rather than an empty list and a long
afternoon.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from homeframe.auth.deps import get_context, require_admin, require_viewer
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.models.group import (
    GROUP_ID_PATTERN,
    Group,
    is_group_ref,
    ref_target,
    would_cycle,
)

log = get_logger(__name__)

router = APIRouter(prefix="/api/groups", tags=["groups"])

MAX_MEMBERS = 128


class GroupBody(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    members: list[str] = Field(default_factory=list, max_length=MAX_MEMBERS)
    domain: str | None = Field(default=None, max_length=32)
    icon: str | None = Field(default=None, max_length=128)


class GroupPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    members: list[str] | None = Field(default=None, max_length=MAX_MEMBERS)
    domain: str | None = Field(default=None, max_length=32)
    icon: str | None = Field(default=None, max_length=128)


class AcceptBody(BaseModel):
    group_ids: list[str] = Field(default_factory=list, max_length=64)


def _validate_members(ctx: AppContext, group_id: str, members: list[str]) -> None:
    for member in members:
        if is_group_ref(member):
            target = ref_target(member)
            if target == group_id:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "A group cannot contain itself.",
                )
            if ctx.groups.get(target) is None:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    f"No group called {target!r}.",
                )
        elif "." not in member:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                f"{member!r} is neither an entity id nor a group reference.",
            )

    if would_cycle(group_id, members, ctx.groups.by_id()):
        # Refused rather than merely survived. Resolution is cycle-safe, so this
        # would not hang anything — but a group whose contents nobody can reason
        # about is a support call six months from now.
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Those members would make a loop: this group would end up inside itself.",
        )


def _registry_for_suggestions(ctx: AppContext) -> tuple[list[dict], list[dict]]:
    """The registry, minus anything the house has asked the panel to ignore.

    A suggestion is a surface that derives its own contents, so the ignore list
    applies — otherwise the Tesla comes back as a group every time somebody
    opens the builder.
    """
    snapshot = ctx.registry.snapshot
    hidden = set(ctx.ignored.get().entity_ids)
    areas = [area.to_dict() for area in snapshot.areas.values()]
    entities = [
        entity.to_dict()
        for entity_id, entity in snapshot.entities.items()
        if entity_id not in hidden
    ]
    return areas, entities


@router.get("")
def list_groups(
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    return {"groups": [ctx.groups.describe(group) for group in ctx.groups.list()]}


@router.get("/suggested")
def suggested_groups(
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_admin),
) -> dict:
    """What Home Assistant's areas imply, minus what already exists here."""
    areas, entities = _registry_for_suggestions(ctx)
    return {
        "synced": ctx.registry.snapshot.is_synced,
        "suggestions": [
            group.model_dump(mode="json") for group in ctx.groups.suggest(areas, entities)
        ],
    }


@router.post("/suggested")
def accept_suggestions(
    body: AcceptBody,
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_admin),
) -> dict:
    areas, entities = _registry_for_suggestions(ctx)
    offered = {group.id: group for group in ctx.groups.suggest(areas, entities)}

    wanted = body.group_ids or list(offered)
    chosen = [offered[group_id] for group_id in wanted if group_id in offered]
    saved = ctx.groups.accept(chosen)
    return {"created": [ctx.groups.describe(group) for group in saved]}


@router.get("/{group_id}")
def get_group(
    group_id: str,
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    group = ctx.groups.get(group_id)
    if group is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such group")
    return ctx.groups.describe(group)


@router.put("/{group_id}")
def create_group(
    group_id: str,
    body: GroupBody,
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_admin),
) -> dict:
    _validate_id(group_id)
    _validate_members(ctx, group_id, body.members)
    existing = ctx.groups.get(group_id)
    group = Group(
        id=group_id,
        name=body.name,
        members=body.members,
        domain=body.domain,
        icon=body.icon,
        # Editing a suggested group makes it the user's. A later sync must not
        # put the hallway lamp back into "kitchen lights" after they took it out.
        source="manual" if existing is None else "manual",
        area_id=existing.area_id if existing else None,
    )
    ctx.groups.save(group)
    log.info("group_saved", group_id=group_id, members=len(body.members))
    return ctx.groups.describe(group)


@router.patch("/{group_id}")
def update_group(
    group_id: str,
    body: GroupPatch,
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_admin),
) -> dict:
    group = ctx.groups.get(group_id)
    if group is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such group")
    sent = body.model_fields_set
    if body.members is not None:
        _validate_members(ctx, group_id, body.members)
        group.members = body.members
    if body.name is not None:
        group.name = body.name
    # Sent as null, these go back to automatic: the domain inferred from the
    # members, the icon that domain has.
    if "domain" in sent:
        group.domain = body.domain or None
    if "icon" in sent:
        group.icon = body.icon or None
    group.source = "manual"
    ctx.groups.save(group)
    return ctx.groups.describe(group)


@router.delete("/{group_id}")
def delete_group(
    group_id: str,
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_admin),
) -> dict:
    ctx.groups.delete(group_id)
    return {"deleted": group_id}


def _validate_id(group_id: str) -> None:
    import re

    if not re.match(GROUP_ID_PATTERN, group_id):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Invalid group id")
