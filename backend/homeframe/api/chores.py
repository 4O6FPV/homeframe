"""Chores, routines and rewards (chores/) — the walls' and phones' side, and the admin's.

Walls and phones (`require_viewer`: a panel token or any signed-in account)
read today's chart and tick things off. Spending points is different: it
needs an adult. A signed-in adult's own phone is approval enough; a wall has
nobody signed in, so it asks for an adult's PIN — the same per-account PIN
that guards a lock (FR-SEC-5), verified here, rate-limited per wall so a
child cannot sit and guess it.

Everything that writes the setup, adjusts a balance or adds a kid profile is
admin-only.

What the house adds (#145): a chore can name a `trigger` (a sensor makes it)
and a `rotation` (whose turn); `unlocks` turn something on when a person's day
is done, and the entity they name is checked here, when it is saved, against
the permissions' own idea of what is sensitive (never a lock, the alarm or a
garage door); an away person's chore can be claimed by somebody at home; and
pets have a "fed" button. `/suggestions` finds the likely appliances.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from homeframe.auth.deps import get_context, require_admin, require_viewer
from homeframe.auth.users import User
from homeframe.chores import house
from homeframe.chores.household import LOCAL_PREFIX, adult_by_pin, household, is_adult
from homeframe.chores.model import (
    Chore,
    ChoreSetup,
    Pet,
    Reward,
    Routine,
    Unlock,
    slug,
)
from homeframe.chores.publish import PersonChoreTopics
from homeframe.chores.service import Actor, ChoreError, chores_of
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.core.ratelimit import RateLimiter
from homeframe.models.person import Person

log = get_logger(__name__)

router = APIRouter(prefix="/api/chores", tags=["chores"])

# Five wrong PINs per wall in five minutes, then a pause. A right PIN does not
# count, so an adult who fat-fingers it once is not locked out by it.
PIN_LIMITER = RateLimiter(max_events=5, window_seconds=300)


def _refuse(error: ChoreError) -> HTTPException:
    return HTTPException(error.status, detail={"error": error.message, "code": error.code})


def _actor(ctx: AppContext, who) -> Actor:
    from homeframe.panels.personal import owner

    # Someone's own app (#90) acts as its person, as their signed-in phone does.
    who = owner(ctx, who) or who
    if isinstance(who, User):
        return Actor(by=f"user:{who.id}", adult=who.id if is_adult(ctx, who) else None)
    return Actor(by=f"panel:{getattr(who, 'id', 'unknown')}")


# --- walls and phones ------------------------------------------------------------


@router.get("/today")
def today(ctx: AppContext = Depends(get_context), who=Depends(require_viewer)) -> dict:
    view = chores_of(ctx).today()
    # Whether this screen can approve a spend without a PIN: the phone of an adult.
    # Someone's own app (#90, panels/personal.py) is their phone here too.
    from homeframe.panels.personal import owner

    account = owner(ctx, who) or who
    view["adult_here"] = isinstance(account, User) and is_adult(ctx, account)
    return view


class DoneBody(BaseModel):
    done: bool = True


@router.post("/{chore_id}/done")
def mark_done(chore_id: str, body: DoneBody, ctx: AppContext = Depends(get_context),
              who=Depends(require_viewer)) -> dict:
    try:
        return chores_of(ctx).set_done(chore_id, body.done, _actor(ctx, who))
    except ChoreError as error:
        raise _refuse(error) from error


@router.post("/routines/{routine_id}/steps/{index}")
def tick_step(routine_id: str, index: int, body: DoneBody, ctx: AppContext = Depends(get_context),
              who=Depends(require_viewer)) -> dict:
    try:
        return chores_of(ctx).set_step(routine_id, index, body.done, _actor(ctx, who))
    except ChoreError as error:
        raise _refuse(error) from error


class ClaimBody(BaseModel):
    person: str = Field(min_length=1, max_length=100)


@router.post("/{chore_id}/claim")
def claim(chore_id: str, body: ClaimBody, ctx: AppContext = Depends(get_context),
          who=Depends(require_viewer)) -> dict:
    """Do an away person's chore that is up for grabs; `person` gets the points."""
    try:
        return chores_of(ctx).claim(chore_id, body.person, _actor(ctx, who))
    except ChoreError as error:
        raise _refuse(error) from error


class FedBody(BaseModel):
    person: str | None = Field(default=None, max_length=100)
    # Said twice: it was fed a moment ago, and this is on purpose.
    again: bool = False
    undo: bool = False


@router.post("/pets/{pet_id}/fed")
def pet_fed(pet_id: str, body: FedBody, ctx: AppContext = Depends(get_context),
            who=Depends(require_viewer)) -> dict:
    """The "fed" button: who and when, so nobody feeds the dog twice."""
    from homeframe.panels.personal import owner

    person = body.person
    account = owner(ctx, who) or who
    if person is None and isinstance(account, User) and account.person_entity_id:
        # Their own phone: it was them.
        from homeframe.models.person import person_id_for

        person = person_id_for(account.person_entity_id)
        if not any(m.id == person for m in household(ctx)):
            person = None
    try:
        return chores_of(ctx).feed(pet_id, person, _actor(ctx, who), again=body.again,
                                   undo=body.undo)
    except ChoreError as error:
        raise _refuse(error) from error


class RedeemBody(BaseModel):
    person: str = Field(min_length=1, max_length=100)
    pin: str | None = Field(default=None, max_length=12)


@router.post("/rewards/{reward_id}/redeem")
def redeem(
    reward_id: str,
    body: RedeemBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    who=Depends(require_viewer),
) -> dict:
    """Spend points on a reward, approved by an adult."""
    from homeframe.panels.personal import owner

    mine = owner(ctx, who) or who
    if isinstance(mine, User) and is_adult(ctx, mine):
        approver = mine
    else:
        key = f"chores-pin:{getattr(who, 'id', 'unknown')}"
        if not body.pin:
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail={
                "error": "A grown-up's PIN is needed for this", "code": "pin_required"})
        if not PIN_LIMITER.allows(key):
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, detail={
                "error": "Too many wrong PINs. Try again in a few minutes", "code": "rate_limited"})
        approver = adult_by_pin(ctx, body.pin)
        if approver is None:
            PIN_LIMITER.check(key)
            log.warning("chores_pin_rejected", by=key)
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail={
                "error": "That PIN is not a grown-up's", "code": "pin_wrong"})
    try:
        view = chores_of(ctx).redeem(reward_id, body.person, approver.id, _actor(ctx, who).by)
    except ChoreError as error:
        raise _refuse(error) from error
    ctx.audit.record(actor=approver.id, action="chores.redeem", target=reward_id,
                     detail={"person": body.person}, request=request)
    return view


# --- the admin -------------------------------------------------------------------


@router.get("/setup")
def get_setup(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict:
    service = chores_of(ctx)
    balances = service.balances()
    return {
        **service.store.setup().model_dump(mode="json"),
        "people": [
            {
                **m.public(),
                "points": balances.get(m.id, 0),
                "sensor": PersonChoreTopics(m.slug, "hadash").points_entity,
            }
            for m in household(ctx)
        ],
    }


def _check_people(ctx: AppContext, ids: list[str]) -> None:
    known = {m.id for m in household(ctx)}
    unknown = [i for i in ids if i not in known]
    if unknown:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            f"No such person: {', '.join(unknown)}. Add them under People first.")


def _put(ctx: AppContext, kind: str, item) -> dict:
    service = chores_of(ctx)
    setup = service.store.setup()
    items = getattr(setup, kind)
    replaced = [item if existing.id == item.id else existing for existing in items]
    if not any(existing.id == item.id for existing in items):
        replaced.append(item)
    setattr(setup, kind, replaced)
    service.save_setup(setup)
    return item.model_dump(mode="json")


def _delete(ctx: AppContext, kind: str, item_id: str) -> dict:
    service = chores_of(ctx)
    setup = service.store.setup()
    items = getattr(setup, kind)
    if not any(item.id == item_id for item in items):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    setattr(setup, kind, [item for item in items if item.id != item_id])
    service.save_setup(setup)
    return {"deleted": item_id}


def _same_id(path_id: str, body_id: str) -> None:
    if path_id != body_id:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "The id in the address and the body differ"
        )


@router.put("/setup/chores/{item_id}")
def put_chore(item_id: str, body: Chore, ctx: AppContext = Depends(get_context),
              _admin: User = Depends(require_admin)) -> dict:
    _same_id(item_id, body.id)
    _check_people(ctx, [body.assignee, *body.rotation])
    if body.pet and not any(p.id == body.pet for p in chores_of(ctx).store.setup().pets):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            "No such pet. Add them under Pets first.")
    return _put(ctx, "chores", body)


@router.put("/setup/unlocks/{item_id}")
def put_unlock(item_id: str, body: Unlock, request: Request,
               ctx: AppContext = Depends(get_context),
               admin: User = Depends(require_admin)) -> dict:
    """ "When all of today's chores are done, turn on …" for one person."""
    _same_id(item_id, body.id)
    _check_people(ctx, [body.person])
    refusal = house.unlock_refusal(ctx, body.entity_id)
    if refusal is not None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            detail={"error": refusal, "code": "not_a_reward"})
    saved = _put(ctx, "unlocks", body)
    ctx.audit.record(actor=admin.id, action="chores.unlock.set", target=body.entity_id,
                     detail={"person": body.person, "off_at": body.off_at}, request=request)
    return saved


@router.put("/setup/pets/{item_id}")
def put_pet(item_id: str, body: Pet, ctx: AppContext = Depends(get_context),
            _admin: User = Depends(require_admin)) -> dict:
    _same_id(item_id, body.id)
    return _put(ctx, "pets", body)


class OptionsBody(BaseModel):
    offer_away: bool


@router.put("/setup/options")
def put_options(body: OptionsBody, ctx: AppContext = Depends(get_context),
                _admin: User = Depends(require_admin)) -> dict:
    service = chores_of(ctx)
    setup = service.store.setup()
    setup.offer_away = body.offer_away
    service.save_setup(setup)
    return {"offer_away": setup.offer_away}


@router.get("/suggestions")
async def suggestions(ctx: AppContext = Depends(get_context),
                      _admin: User = Depends(require_admin)) -> dict:
    """What the admin's forms offer: likely appliances for a chore's trigger
    (with the states that mean "finished"), and what finishing chores may switch."""
    states: dict[str, dict] = {}
    if getattr(ctx.ha, "is_connected", False):
        try:
            found = await ctx.ha.send_command("get_states")
            states = {s["entity_id"]: s for s in found or [] if isinstance(s, dict)
                      and "entity_id" in s}
        except Exception as exc:  # noqa: BLE001 - the names alone still suggest
            log.info("chores_suggestions_no_states", error=str(exc))
    switchable = []
    for entity_id, info in ctx.registry.snapshot.entities.items():
        if (entity_id.startswith(("switch.", "input_boolean.")) and not info.disabled
                and house.unlock_refusal(ctx, entity_id) is None):
            switchable.append({"entity_id": entity_id, "name": info.name or entity_id})
    switchable.sort(key=lambda item: item["name"].lower())
    return {"triggers": house.suggest_triggers(ctx, states), "unlockable": switchable[:500]}


@router.put("/setup/routines/{item_id}")
def put_routine(item_id: str, body: Routine, ctx: AppContext = Depends(get_context),
                _admin: User = Depends(require_admin)) -> dict:
    _same_id(item_id, body.id)
    _check_people(ctx, [body.person])
    return _put(ctx, "routines", body)


@router.put("/setup/rewards/{item_id}")
def put_reward(item_id: str, body: Reward, ctx: AppContext = Depends(get_context),
               _admin: User = Depends(require_admin)) -> dict:
    _same_id(item_id, body.id)
    _check_people(ctx, body.people)
    return _put(ctx, "rewards", body)


@router.delete("/setup/{kind}/{item_id}")
def delete_item(kind: str, item_id: str, ctx: AppContext = Depends(get_context),
                _admin: User = Depends(require_admin)) -> dict:
    if kind not in ("chores", "routines", "rewards", "unlocks", "pets"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    if kind == "pets":
        # A chore for a pet that is gone is an ordinary chore again.
        service = chores_of(ctx)
        setup = service.store.setup()
        for chore in setup.chores:
            if chore.pet == item_id:
                chore.pet, chore.feeds = None, False
        service.store.save_setup(setup)
    return _delete(ctx, kind, item_id)


@router.get("/ledger")
def ledger(person: str | None = None, limit: int = 200, ctx: AppContext = Depends(get_context),
           _admin: User = Depends(require_admin)) -> dict:
    return {"entries": chores_of(ctx).ledger(person, min(max(limit, 1), 1000))}


class AdjustBody(BaseModel):
    person: str = Field(min_length=1, max_length=100)
    points: int = Field(ge=-100_000, le=100_000)
    note: str = Field(default="", max_length=80)


@router.post("/adjust")
def adjust(
    body: AdjustBody, ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin)
) -> dict:
    if body.points == 0:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "An adjustment of nothing changes nothing"
        )
    _check_people(ctx, [body.person])
    entry = chores_of(ctx).adjust(body.person, body.points, body.note.strip(), admin.id)
    return entry.model_dump(mode="json")


class ProfileBody(BaseModel):
    name: str = Field(min_length=1, max_length=64)


@router.post("/profiles", status_code=status.HTTP_201_CREATED)
def add_kid_profile(body: ProfileBody, ctx: AppContext = Depends(get_context),
                    _admin: User = Depends(require_admin)) -> dict:
    """A child with no `person.*` in Home Assistant: a People record of their own.

    Photo, name and removal are then People's (api/people.py), like anyone's.
    """
    name = body.name.strip()
    if not name:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "A kid profile needs a name")
    base = slug(name, "kid").replace("-", "_")
    # The HA sensors are named from this, so it must not collide with a person's.
    taken = {m.slug for m in household(ctx)} | {m.id for m in household(ctx)}
    candidate, n = base, 2
    while candidate in taken or ctx.people.get(f"{LOCAL_PREFIX}{candidate}") is not None:
        candidate, n = f"{base}_{n}", n + 1
    person = ctx.people.save(
        Person(id=f"{LOCAL_PREFIX}{candidate}", entity_id="", display_name=name, kid=True)
    )
    chores_of(ctx).refresh()
    return {"id": person.id, "name": name, "kid": True}


@router.post("/setup/new-id")
def new_id(
    body: ProfileBody, ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict:
    """An unused id for a new chore, routine or reward named `name`."""
    setup: ChoreSetup = chores_of(ctx).store.setup()
    used = {item.id for item in (*setup.chores, *setup.routines, *setup.rewards,
                                 *setup.unlocks, *setup.pets)}
    base = slug(body.name)
    candidate, n = base, 2
    while candidate in used:
        candidate, n = f"{base[:44]}-{n}", n + 1
    return {"id": candidate}
