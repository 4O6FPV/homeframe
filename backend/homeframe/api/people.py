"""People — FR-W-11's household, with faces.

The list is never authored. Home Assistant already knows who lives here, so
`GET /api/people` is HA's `person.*` entities left-joined onto whatever we have
stored for each of them. A fresh install returns the household immediately,
every row saying "no photo yet", and the admin's whole job is filling those in.

That direction matters. If people were something you created here, the list
would drift out of step with HA the first time somebody was added or removed,
and the panel would show a face belonging to nobody. Records are keyed by
entity id and are pure *decoration* — deleting one loses a photograph, never a
person.

The photo endpoint is `require_viewer` rather than admin: a panel has to be
able to fetch it. Everything that writes is admin-only.
"""

from __future__ import annotations

from typing import Literal

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from pydantic import BaseModel, Field, ValidationError

from homeframe.api.revision import admin_edit
from homeframe.auth.deps import get_context, require_admin, require_viewer
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.models.person import (
    ALLOWED_IMAGE_TYPES,
    MAX_PHOTO_BYTES,
    PERSON_ID_PATTERN,
    Person,
    PersonBrief,
    PersonPush,
    PersonWake,
    PetSpecies,
    PhotoCrop,
    frigate_face_of,
    person_id_for,
    sniff_image_type,
)
from homeframe.models.shift_rotation import ShiftRotation
from homeframe.models.where import PersonWhere
from homeframe.rules.presence import viewer_key
from homeframe.storage.json_store import Edit

log = get_logger(__name__)

router = APIRouter(prefix="/api/people", tags=["people"])


class CropRequest(BaseModel):
    focal_x: float = Field(ge=0.0, le=1.0)
    focal_y: float = Field(ge=0.0, le=1.0)
    zoom: float = Field(ge=1.0, le=4.0)


class PersonUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=64)
    crop: CropRequest | None = None
    # Who's looking (rules/looking.py). "" clears either back to its default:
    # the face name to the entity's own name, the calendar to the house's.
    frigate_face: str | None = Field(default=None, max_length=64)
    calendar: str | None = Field(default=None, pattern=r"^(calendar\.[a-z0-9_]+)?$", max_length=255)
    # Their calendars for their morning brief and greeting; [] clears them
    # (and the single `calendar` they replace) back to the screen's.
    calendars: list[str] | None = Field(default=None, max_length=16)
    # Their morning brief's travel time, sleep and who may see it (brief/):
    # replaces the whole of it.
    brief: PersonBrief | None = None
    # Where is everyone: replaces the whole of it (where/service.py).
    where: PersonWhere | None = None
    # For a person with no record yet (no photo): the entity it belongs to,
    # so their face name can be set before any picture is.
    entity_id: str | None = Field(default=None, pattern=r"^person\.[a-z0-9_]+$", max_length=255)
    # Chores: a child — picked by face on a wall, never an approver.
    kid: bool | None = None
    # Larger text on their own screens; "" clears it back to each screen's.
    text_size: Literal["standard", "large", "larger", ""] | None = None
    # Their color on the screens; "" clears it.
    colour: str | None = Field(default=None, pattern=r"^(#[0-9a-fA-F]{6})?$")
    # Where a message to them goes when it does not say (docs/MESSAGES.md).
    deliver: Literal["auto", "phone", "both"] | None = None
    # Notifications to their phone (messages/push.py): replaces the whole of it.
    push: PersonPush | None = None
    # ntfy's access token, kept in the secret store; "" forgets it. Never sent back.
    ntfy_token: str | None = Field(default=None, max_length=512)
    # Their shift rotation (#129): replaces the whole of it; `clear_rotation`
    # removes it (None here means "not changed").
    rotation: ShiftRotation | None = None
    clear_rotation: bool = False
    # Their ok-to-wake clock (#136): replaces the whole of it; `clear_wake`
    # removes it. The room must be one of the house's rooms.
    wake: PersonWake | None = None
    clear_wake: bool = False


class NewPerson(BaseModel):
    """Someone in the household with no Home Assistant person (docs/STANDALONE.md)."""

    name: str = Field(min_length=1, max_length=64)
    kid: bool = False
    colour: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")


def _person_out(person: Person, *, name: str, entity_id: str) -> dict:
    return {
        "id": person.id,
        "revision": person.revision,
        "entity_id": entity_id,
        # What the panel should print. The override wins; otherwise HA's name.
        "name": person.display_name or name,
        "ha_name": name,
        "display_name": person.display_name,
        "has_photo": person.has_photo,
        # Revision in the query string, not a random cache-buster: it changes
        # only when the picture does, so an unchanged photo still caches.
        "photo_url": (
            f"/api/people/{person.id}/photo?v={person.photo.revision}"
            if person.photo
            else None
        ),
        "crop": person.crop.model_dump(),
        # Who's looking: the stored face name (null: the default, said beside
        # it) and their own calendar.
        "frigate_face": person.frigate_face,
        "frigate_face_default": frigate_face_of(entity_id, None),
        "calendar": person.calendar,
        "calendars": person.own_calendars,
        "brief": person.brief.model_dump(mode="json"),
        "where": person.where.model_dump(mode="json"),
        "uploaded_at": person.photo.uploaded_at if person.photo else None,
        # Chores: a child, and whether this is a kid profile (no HA person at all).
        "kid": person.kid,
        "text_size": person.text_size,
        "colour": person.colour,
        "deliver": person.deliver,
        "push": person.push.model_dump(mode="json"),
        # Their shift rotation (#129): the screens work out each day's shift.
        "rotation": person.rotation.model_dump(mode="json") if person.rotation else None,
        # Their ok-to-wake clock (#136), for the screens in their room.
        "wake": person.wake.model_dump(mode="json") if person.wake else None,
        "local": not entity_id,
    }


def _household(ctx: AppContext) -> list[tuple[str, str]]:
    """Every `person.*` HA knows about, as (entity_id, friendly name)."""
    snapshot = ctx.registry.snapshot
    found: list[tuple[str, str]] = []
    for entity_id, info in snapshot.entities.items():
        if info.domain != "person" or info.disabled:
            continue
        found.append((entity_id, info.name or entity_id.split(".", 1)[-1]))

    # The registry is the better source — it carries names and disabled flags —
    # but it needs a synced connection. Falling back to the state store means a
    # first-run admin still sees the household while the registry catches up.
    if not found:
        for entity_id, state in ctx.states.get_many(
            [e for e in ctx.states.subscribed_entities if e.startswith("person.")]
        ).items():
            attrs = state.get("attributes") or {}
            found.append((entity_id, attrs.get("friendly_name") or entity_id))

    found.sort(key=lambda pair: pair[1].lower())
    return found


def _load_or_new(ctx: AppContext, entity_id: str) -> Person:
    person_id = person_id_for(entity_id)
    existing = ctx.people.get(person_id)
    if existing is not None:
        return existing
    return Person(id=person_id, entity_id=entity_id)


@router.get("")
def list_people(
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    """The household, with a photo where one has been uploaded.

    Includes stored records whose entity has since vanished from HA, flagged
    rather than hidden — a person who disappears because somebody renamed an
    entity should be visible and removable, not silently dropped along with
    their photograph.
    """
    people = []
    seen: set[str] = set()
    for entity_id, name in _household(ctx):
        person = _load_or_new(ctx, entity_id)
        seen.add(person.id)
        people.append({**_person_out(person, name=name, entity_id=entity_id), "in_ha": True})

    for orphan in ctx.people.list():
        if orphan.id in seen:
            continue
        people.append({
            **_person_out(orphan, name=orphan.display_name or orphan.entity_id,
                          entity_id=orphan.entity_id),
            "in_ha": False,
        })

    return {"people": people}


@router.post("/{person_id}/photo")
async def upload_photo(
    person_id: str,
    file: UploadFile = File(...),
    entity_id: str = Form(""),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_admin),
) -> dict:
    _validate_id(person_id)
    data = await file.read(MAX_PHOTO_BYTES + 1)
    if not data:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Empty upload")
    if len(data) > MAX_PHOTO_BYTES:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            f"Photo is larger than {MAX_PHOTO_BYTES // 1024}KB. "
            "The uploader normally shrinks it before sending — try a smaller file.",
        )

    # The bytes decide, not the header. A client is free to label a zip
    # `image/png`, and this endpoint hands what it stores straight back out.
    sniffed = sniff_image_type(data)
    if sniffed is None or sniffed not in ALLOWED_IMAGE_TYPES:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "That file is not a JPEG, PNG or WebP image.",
        )

    person = ctx.people.get(person_id) or Person(id=person_id, entity_id=entity_id)
    person.entity_id = entity_id or person.entity_id
    person = ctx.people.set_photo(person, data, sniffed)
    log.info("person_photo_uploaded", person_id=person_id, bytes=len(data), type=sniffed)
    return _person_out(person, name=person.display_name or person.entity_id,
                       entity_id=person.entity_id)


@router.get("/{person_id}/photo")
def get_photo(
    person_id: str,
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> Response:
    _validate_id(person_id)
    person = ctx.people.get(person_id)
    data = ctx.people.read_photo(person) if person else None
    if person is None or person.photo is None or data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No photo for that person")
    return Response(
        content=data,
        media_type=person.photo.content_type,
        headers={
            # Safe to cache hard because the URL carries the revision: a new
            # upload is a new URL, and an unchanged one never re-downloads to
            # a panel that may be on the far end of a slow link.
            "Cache-Control": "public, max-age=31536000, immutable",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/{person_id}/photo")
def delete_photo(
    person_id: str,
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_admin),
) -> dict:
    _validate_id(person_id)
    person = ctx.people.get(person_id)
    if person is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such person")
    person = ctx.people.clear_photo(person)
    return _person_out(person, name=person.display_name or person.entity_id,
                       entity_id=person.entity_id)


@router.post("", status_code=status.HTTP_201_CREATED)
def add_person(
    body: NewPerson,
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_admin),
) -> dict:
    """A household member kept by Homeframe: a name, a color, a photo later.

    For a house without Home Assistant, or someone it does not track (a
    grandparent who visits, a child). Their calendars, chores and photo work
    like anyone's; only home or away needs Home Assistant.
    """
    from homeframe.chores.household import LOCAL_PREFIX
    from homeframe.chores.service import chores_of
    from homeframe.standalone.model import PALETTE
    from homeframe.standalone.model import slug as make_slug

    name = body.name.strip()
    if not name:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "A person needs a name")
    taken = {p.id for p in ctx.people.everyone()}
    locals_taken = {t[len(LOCAL_PREFIX):] for t in taken if t.startswith(LOCAL_PREFIX)}
    candidate = make_slug(name, locals_taken)
    colour = body.colour or PALETTE[len(taken) % len(PALETTE)]
    person = ctx.people.save(Person(
        id=f"{LOCAL_PREFIX}{candidate}", entity_id="", display_name=name, kid=body.kid,
        colour=colour.lower(),
    ))
    chores_of(ctx).refresh()
    return {**_person_out(person, name=name, entity_id=""), "in_ha": False}


# --- pets (#157) ----------------------------------------------------------------------
#
# A pet is a People record with no person behind it: a name, a kind, meal
# times and (through the photo routes above) a picture. Never in the list of
# people: no presence, no sign-in, no chores of its own.


class NewPet(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    species: PetSpecies = "other"
    meals: list[str] = Field(default_factory=list, max_length=6)


class PetUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=40)
    species: PetSpecies | None = None
    meals: list[str] | None = Field(default=None, max_length=6)


def _pet_or_422(pet_id: str, name: str, species: str, meals: list[str]):
    from homeframe.chores.model import Pet

    try:
        return Pet(id=pet_id, name=name, species=species, meals=meals)
    except ValidationError as error:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "A pet needs a name, and its meal times are times of day (HH:MM).",
        ) from error


@router.get("/pets")
def list_pets(
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    from homeframe.chores.service import chores_of

    return {"pets": chores_of(ctx).pets()}


@router.post("/pets", status_code=status.HTTP_201_CREATED)
def add_pet(
    body: NewPet,
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_admin),
) -> dict:
    """A pet in the household. Adding one switches the Pets feature on."""
    from homeframe.chores.model import slug
    from homeframe.chores.service import ChoreError, chores_of
    from homeframe.features.gates import switch_on_use

    service = chores_of(ctx)
    setup = service.store.setup()
    used = {p.id for p in ctx.people.everyone()} | {
        item.id for item in (*setup.chores, *setup.routines, *setup.rewards, *setup.unlocks)
    }
    base = slug(body.name.strip(), "pet")
    candidate, n = base, 2
    while candidate in used:
        candidate, n = f"{base[:44]}-{n}", n + 1
    try:
        saved = service.save_pet(_pet_or_422(candidate, body.name, body.species, body.meals))
    except ChoreError as error:
        raise HTTPException(error.status, error.message) from error
    switch_on_use(ctx, "pets_fed")
    return saved


@router.patch("/pets/{pet_id}")
def update_pet(
    pet_id: str,
    body: PetUpdate,
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_admin),
) -> dict:
    from homeframe.chores.service import chores_of

    _validate_id(pet_id)
    service = chores_of(ctx)
    current = next((pet for pet in service.pets() if pet["id"] == pet_id), None)
    if current is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such pet")
    pet = _pet_or_422(
        pet_id,
        body.name if body.name is not None else current["name"],
        body.species or current["species"],
        body.meals if body.meals is not None else current["meals"],
    )
    return service.save_pet(pet)


@router.patch("/{person_id}")
def update_person(
    person_id: str,
    payload: PersonUpdate,
    edit: Edit = Depends(admin_edit),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_admin),
) -> dict:
    """Reframe or rename. Reframing is metadata, so it costs no upload."""
    _validate_id(person_id)
    person = ctx.people.get(person_id)
    if person is None and payload.entity_id and person_id_for(payload.entity_id) == person_id:
        person = Person(id=person_id, entity_id=payload.entity_id)
    if person is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such person")
    if payload.frigate_face is not None:
        person.frigate_face = payload.frigate_face.strip() or None
    if payload.calendar is not None:
        person.calendar = payload.calendar or None
    if payload.calendars is not None:
        try:
            person.calendars = Person.model_validate(
                {"id": person.id, "entity_id": person.entity_id, "calendars": payload.calendars}
            ).calendars
        except ValidationError as error:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Calendars must be calendar.* entities"
            ) from error
        person.calendar = None
    if payload.brief is not None:
        person.brief = payload.brief
    if payload.display_name is not None:
        person.display_name = payload.display_name.strip()
    if payload.crop is not None:
        person.crop = PhotoCrop(**payload.crop.model_dump())
    if payload.where is not None:
        person.where = payload.where
    if payload.kid is not None:
        person.kid = payload.kid
    if payload.colour is not None:
        person.colour = payload.colour.lower() or None
    if payload.deliver is not None:
        person.deliver = payload.deliver
    if payload.clear_rotation:
        person.rotation = None
    elif payload.rotation is not None:
        person.rotation = payload.rotation
    if payload.clear_wake:
        person.wake = None
    elif payload.wake is not None:
        if ctx.panels.get_room(payload.wake.room_id) is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Pick one of the house's rooms"
            )
        person.wake = payload.wake
    if payload.push is not None:
        push = payload.push
        if "when" not in push.model_fields_set:
            # Not said: the choice they have (the default for a new setup).
            push = push.model_copy(update={"when": person.push.when})
        person.push = push
    if payload.ntfy_token is not None:
        from homeframe.messages.push import ntfy_token_key

        if payload.ntfy_token.strip():
            ctx.secrets.set(ntfy_token_key(person.id), payload.ntfy_token.strip())
        else:
            ctx.secrets.delete(ntfy_token_key(person.id))
    wanted = payload.text_size or None
    text_size_moved = payload.text_size is not None and wanted != person.text_size
    if payload.text_size is not None:
        person.text_size = payload.text_size or None
    person = ctx.people.save(person, edit=edit)
    if text_size_moved:
        _reload_their_screens(ctx, person.entity_id, person.text_size)
    if payload.where is not None and ctx.where is not None:
        ctx.where.reload()
    return _person_out(person, name=person.display_name or person.entity_id,
                       entity_id=person.entity_id)


def _reload_their_screens(ctx: AppContext, entity_id: str, text_size: str | None) -> None:
    """Their signed-in phones and browsers fit again at their new text size."""
    if not entity_id:
        return
    for user_id in ctx.users.list_ids():
        account = ctx.users.get(user_id)
        if account is not None and account.person_entity_id == entity_id:
            ctx.directives.reload(
                viewer_key(account.id), text_size={"person": text_size}, by="person"
            )


@router.delete("/{person_id}")
def forget_person(
    person_id: str,
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_admin),
) -> dict:
    """Drop the record and the picture. HA keeps the person."""
    _validate_id(person_id)
    record = ctx.people.get(person_id)
    if record is not None and record.pet is not None:
        # A pet (#157): a chore that was for it is an ordinary chore again.
        from homeframe.chores.service import chores_of

        chores_of(ctx).remove_pet(person_id)
    ctx.people.delete(person_id)
    from homeframe.messages.push import ntfy_token_key

    ctx.secrets.delete(ntfy_token_key(person_id))
    return {"deleted": person_id}


@router.get("/{person_id}/push")
def push_choices(
    person_id: str,
    entity_id: str | None = Query(default=None, pattern=r"^person\.[a-z0-9_]+$", max_length=255),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_admin),
) -> dict:
    """For People → the person → Notifications to their phone: the Home
    Assistant app's notify services, the one that looks like theirs, and
    whether an ntfy token is kept (never the token)."""
    from homeframe.messages.push import ntfy_token_key, suggest_ha_notify

    _validate_id(person_id)
    person = ctx.people.get(person_id)
    entity = (person.entity_id if person is not None else "") or entity_id or ""
    out = suggest_ha_notify(ctx, entity) if entity else {"services": [], "suggested": None}
    return {**out, "ntfy_token_set": bool(ctx.secrets.get(ntfy_token_key(person_id)))}


def _validate_id(person_id: str) -> None:
    import re

    if not re.match(PERSON_ID_PATTERN, person_id):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Invalid person id")
