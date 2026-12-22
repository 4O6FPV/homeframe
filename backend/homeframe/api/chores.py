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

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from homeframe.auth.deps import get_context, require_admin, require_viewer
from homeframe.auth.users import User
from homeframe.chores import house
from homeframe.chores.household import LOCAL_PREFIX, adult_by_pin, household, is_adult
from homeframe.chores.model import (
    ANYONE,
    Chore,
    ChoreSetup,
    Pet,
    Reward,
    Routine,
    StreakBonus,
    Unlock,
    Wallet,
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

#: The feature a pet belongs to (features/registry.yaml): adding one switches it on.
PETS_FEATURE = "pets_fed"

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
    """Do a chore that is up for grabs (an away person's, or one for anyone);
    `person` gets the points."""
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


def _approver(ctx: AppContext, who, pin: str | None) -> User:
    """The adult who says yes: a grown-up on their own phone, else whoever's
    PIN this is. A wall, a child's phone or an unlinked one must send an
    adult's PIN; a child's own PIN is not one. Wrong PINs count against this
    screen (five in five minutes); a right one does not."""
    from homeframe.panels.personal import owner

    mine = owner(ctx, who) or who
    if isinstance(mine, User) and is_adult(ctx, mine):
        return mine
    key = f"chores-pin:{getattr(who, 'id', 'unknown')}"
    if not pin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={
            "error": "A grown-up's PIN is needed for this", "code": "pin_required"})
    if not PIN_LIMITER.allows(key):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, detail={
            "error": "Too many wrong PINs. Try again in a few minutes", "code": "rate_limited"})
    approver = adult_by_pin(ctx, pin)
    if approver is None:
        PIN_LIMITER.check(key)
        log.warning("chores_pin_rejected", by=key)
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={
            "error": "That PIN is not a grown-up's", "code": "pin_wrong"})
    return approver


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
    approver = _approver(ctx, who, body.pin)
    try:
        view = chores_of(ctx).redeem(reward_id, body.person, approver.id, _actor(ctx, who).by)
    except ChoreError as error:
        raise _refuse(error) from error
    ctx.audit.record(actor=approver.id, action="chores.redeem", target=reward_id,
                     detail={"person": body.person}, request=request)
    return view


class CheckBody(BaseModel):
    pin: str | None = Field(default=None, max_length=12)


@router.post("/routines/{routine_id}/check")
def check_routine(
    routine_id: str,
    body: CheckBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    who=Depends(require_viewer),
) -> dict:
    """A grown-up checked a child's homework (#136): it is done, and pays."""
    approver = _approver(ctx, who, body.pin)
    try:
        view = chores_of(ctx).check_routine(routine_id, approver.id, _actor(ctx, who).by)
    except ChoreError as error:
        raise _refuse(error) from error
    ctx.audit.record(actor=approver.id, action="chores.check", target=routine_id,
                     request=request)
    return view


def _only_for(ctx: AppContext, who) -> str | None:
    """Whose data this screen is limited to: a child signed in on their own
    phone or app speaks for themselves alone. None: a wall, which is the
    family's, or a grown-up."""
    from homeframe.models.person import person_id_for
    from homeframe.panels.personal import owner

    account = owner(ctx, who) or who
    if (isinstance(account, User) and account.person_entity_id
            and not is_adult(ctx, account)):
        return person_id_for(account.person_entity_id)
    return None


@router.get("/wallets")
def wallets(ctx: AppContext = Depends(get_context), who=Depends(require_viewer)) -> dict:
    """What each wallet holds (#136), for a screen that may see it: a
    grown-up's phone sees every child's, a child's own phone their own, and a
    wall (which cannot tell who is looking) none unless the parents allow it."""
    from homeframe.panels.personal import owner

    service = chores_of(ctx)
    account = owner(ctx, who) or who
    if isinstance(account, User) and is_adult(ctx, account):
        return service.wallets()
    mine = _only_for(ctx, who)
    if mine is not None:
        return service.wallets(only=mine)
    if service.store.setup().wallets_on_walls:
        return service.wallets()
    return {"currency": service.currency(), "wallets": {}}


class TradeBody(BaseModel):
    points: int = Field(ge=1, le=100_000)
    pin: str | None = Field(default=None, max_length=12)


@router.post("/wallets/{person_id}/trade")
def wallet_trade(person_id: str, body: TradeBody, request: Request,
                 ctx: AppContext = Depends(get_context), who=Depends(require_viewer)) -> dict:
    """Trade points for money from a wall or a phone (#136), approved as a
    spend is: a grown-up's own phone, or an adult's PIN. A child's own phone
    trades only their own points. The answer is the chart as it stands now,
    with `traded`: the wallet's new line."""
    mine = _only_for(ctx, who)
    if mine is not None and mine != person_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={
            "error": "You can trade your own points", "code": "not_yours"})
    approver = _approver(ctx, who, body.pin)
    service = chores_of(ctx)
    try:
        entry = service.wallet_convert(person_id, body.points, approver.id,
                                       by=_actor(ctx, who).by)
    except ChoreError as error:
        raise _refuse(error) from error
    ctx.audit.record(actor=approver.id, action="chores.wallet.convert", target=person_id,
                     detail={"points": body.points, "amount": entry.amount,
                             "by": _actor(ctx, who).by}, request=request)
    return {**service.today(), "traded": entry.model_dump(mode="json")}


class GoalBody(BaseModel):
    # A reward's id, or null for no goal.
    reward: str | None = Field(default=None, max_length=48)


@router.put("/goals/{person_id}")
def set_goal(person_id: str, body: GoalBody, ctx: AppContext = Depends(get_context),
             who=Depends(require_viewer)) -> dict:
    """What a person is saving for (#136). Picking spends nothing, so a child
    may do it at a wall; on their own phone, only for themselves."""
    mine = _only_for(ctx, who)
    if mine is not None and mine != person_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={
            "error": "You can pick your own goal", "code": "not_yours"})
    try:
        return chores_of(ctx).set_goal(person_id, body.reward)
    except ChoreError as error:
        raise _refuse(error) from error


# --- the admin -------------------------------------------------------------------


@router.get("/setup")
def get_setup(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict:
    service = chores_of(ctx)
    balances = service.balances()
    streaks = service.streaks()
    pets = service.pets()
    away = service.away_days()
    return {
        **service.store.setup().model_dump(mode="json"),
        # Pets are People records (#157); here in the shape they always had.
        "pets": pets,
        # Whose turn each chore that goes round is, and who is next (#136).
        "turns": service.turns(),
        "people": [
            {
                **m.public(),
                "points": balances.get(m.id, 0),
                "sensor": PersonChoreTopics(m.slug, "hadash").points_entity,
                "streak": streaks.get(m.id) or {"days": 0, "best": 0},
                # The days a parent marked them away, from today on (#136).
                **({"away": away[m.id]} if m.id in away else {}),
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
    # "anyone" is nobody in People: a chore that is up for grabs (#157).
    _check_people(ctx, [p for p in (body.assignee, *body.rotation) if p != ANYONE])
    if body.pet and not any(p["id"] == body.pet for p in chores_of(ctx).pets()):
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
    """Add a pet or change one. A pet is a People record (#157); a body
    without `meals` keeps the meal times the pet has."""
    _same_id(item_id, body.id)
    try:
        saved = chores_of(ctx).save_pet(body, meals="meals" in body.model_fields_set)
    except ChoreError as error:
        raise _refuse(error) from error
    from homeframe.features.gates import switch_on_use

    switch_on_use(ctx, PETS_FEATURE)
    return saved


class OptionsBody(BaseModel):
    # Each is changed only when sent.
    offer_away: bool | None = None
    pick_goals: bool | None = None
    streaks: bool | None = None
    streak_bonuses: list[StreakBonus] | None = Field(default=None, max_length=6)
    wallets_on_walls: bool | None = None
    # An ISO 4217 code; "" goes back to the house's language.
    currency: str | None = Field(default=None, pattern=r"^([A-Z]{3})?$")


@router.put("/setup/options")
def put_options(body: OptionsBody, ctx: AppContext = Depends(get_context),
                _admin: User = Depends(require_admin)) -> dict:
    service = chores_of(ctx)
    sent = body.model_dump(mode="json", exclude_none=True)
    if sent.get("currency") == "":
        sent["currency"] = None
    try:
        # Read again as a whole, so what a list must be (one bonus per length
        # of streak) is checked here as it is when the record is loaded.
        setup = ChoreSetup.model_validate(
            {**service.store.setup().model_dump(mode="json"), **sent})
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    service.save_setup(setup)
    return {name: value for name, value in setup.model_dump(mode="json").items() if name in sent}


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


@router.put("/setup/wallets/{person_id}")
def put_wallet(person_id: str, body: Wallet, request: Request,
               ctx: AppContext = Depends(get_context),
               admin: User = Depends(require_admin)) -> dict:
    """A person's allowance wallet (#136): what a point is worth, and the
    allowance that lands by itself. Record keeping only."""
    _same_id(person_id, body.person)
    _check_people(ctx, [body.person])
    chores_of(ctx).save_wallet(body, person_id)
    ctx.audit.record(actor=admin.id, action="chores.wallet.set", target=person_id,
                     detail=body.model_dump(mode="json", exclude={"person"}), request=request)
    return body.model_dump(mode="json")


@router.delete("/setup/wallets/{person_id}")
def delete_wallet(person_id: str, request: Request, ctx: AppContext = Depends(get_context),
                  admin: User = Depends(require_admin)) -> dict:
    service = chores_of(ctx)
    if not any(w.person == person_id for w in service.store.setup().wallets):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    service.save_wallet(None, person_id)
    ctx.audit.record(actor=admin.id, action="chores.wallet.remove", target=person_id,
                     request=request)
    return {"deleted": person_id}


@router.get("/wallets/ledger")
def wallet_ledger(person: str | None = None, limit: int = 200,
                  ctx: AppContext = Depends(get_context),
                  _admin: User = Depends(require_admin)) -> dict:
    return chores_of(ctx).wallet_ledger(person, min(max(limit, 1), 1000))


class PayoutBody(BaseModel):
    note: str = Field(default="", max_length=80)


@router.post("/wallets/{person_id}/payout")
def wallet_payout(person_id: str, body: PayoutBody, request: Request,
                  ctx: AppContext = Depends(get_context),
                  admin: User = Depends(require_admin)) -> dict:
    """The parent handed over what was owed: the balance goes to nothing, with a record."""
    try:
        entry = chores_of(ctx).wallet_payout(person_id, body.note.strip(), admin.id)
    except ChoreError as error:
        raise _refuse(error) from error
    ctx.audit.record(actor=admin.id, action="chores.wallet.payout", target=person_id,
                     detail={"amount": -entry.amount}, request=request)
    return entry.model_dump(mode="json")


class WalletAdjustBody(BaseModel):
    amount: int = Field(ge=-100_000_000, le=100_000_000)
    # An adjustment always says why.
    note: str = Field(min_length=1, max_length=80)


@router.post("/wallets/{person_id}/adjust")
def wallet_adjust(person_id: str, body: WalletAdjustBody, request: Request,
                  ctx: AppContext = Depends(get_context),
                  admin: User = Depends(require_admin)) -> dict:
    note = body.note.strip()
    if body.amount == 0 or not note:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            "An adjustment needs an amount and a note")
    try:
        entry = chores_of(ctx).wallet_adjust(person_id, body.amount, note, admin.id)
    except ChoreError as error:
        raise _refuse(error) from error
    ctx.audit.record(actor=admin.id, action="chores.wallet.adjust", target=person_id,
                     detail={"amount": body.amount, "note": note}, request=request)
    return entry.model_dump(mode="json")


class ConvertBody(BaseModel):
    points: int = Field(ge=1, le=100_000)


@router.post("/wallets/{person_id}/convert")
def wallet_convert(person_id: str, body: ConvertBody, request: Request,
                   ctx: AppContext = Depends(get_context),
                   admin: User = Depends(require_admin)) -> dict:
    """Trade a person's points for money at their wallet's rate."""
    try:
        entry = chores_of(ctx).wallet_convert(person_id, body.points, admin.id)
    except ChoreError as error:
        raise _refuse(error) from error
    ctx.audit.record(actor=admin.id, action="chores.wallet.convert", target=person_id,
                     detail={"points": body.points, "amount": entry.amount}, request=request)
    return entry.model_dump(mode="json")


@router.delete("/setup/{kind}/{item_id}")
def delete_item(kind: str, item_id: str, ctx: AppContext = Depends(get_context),
                _admin: User = Depends(require_admin)) -> dict:
    if kind not in ("chores", "routines", "rewards", "unlocks", "pets"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    if kind == "pets":
        # A chore for a pet that is gone is an ordinary chore again.
        if not chores_of(ctx).remove_pet(item_id):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
        return {"deleted": item_id}
    return _delete(ctx, kind, item_id)


class TurnBody(BaseModel):
    # Who takes this turn; null puts the usual order back.
    person: str | None = Field(default=None, max_length=100)
    # They swap: the person relieved takes the other's next turn, once.
    trade: bool = True


@router.put("/{chore_id}/turn")
def set_turn(chore_id: str, body: TurnBody, request: Request,
             ctx: AppContext = Depends(get_context),
             admin: User = Depends(require_admin)) -> dict:
    """A parent gives one turn of a chore that goes round to somebody else (#136)."""
    try:
        turn = chores_of(ctx).set_turn(chore_id, body.person, trade=body.trade)
    except ChoreError as error:
        raise _refuse(error) from error
    ctx.audit.record(actor=admin.id, action="chores.turn.set", target=chore_id,
                     detail={"person": body.person, "trade": body.trade}, request=request)
    return turn


class SwapBody(BaseModel):
    # Who takes this turn: one of the people the chore goes round.
    person: str = Field(min_length=1, max_length=100)
    pin: str | None = Field(default=None, max_length=12)


@router.post("/{chore_id}/swap")
def swap_turn(chore_id: str, body: SwapBody, request: Request,
              ctx: AppContext = Depends(get_context), who=Depends(require_viewer)) -> dict:
    """Two people swap a turn from a wall or a phone (#136): `person` takes
    this one, and whoever had it takes their next. Approved as a spend is: a
    grown-up's own phone, or a grown-up's PIN on a wall."""
    approver = _approver(ctx, who, body.pin)
    service = chores_of(ctx)
    try:
        service.set_turn(chore_id, body.person, trade=True)
    except ChoreError as error:
        raise _refuse(error) from error
    ctx.audit.record(actor=approver.id, action="chores.turn.swap", target=chore_id,
                     detail={"person": body.person, "by": _actor(ctx, who).by}, request=request)
    return service.today()


class AwayBody(BaseModel):
    # The days they will be away, YYYY-MM-DD, from today on: these and no others.
    days: list[str] = Field(default_factory=list, max_length=366)


@router.get("/away")
def away_days(ctx: AppContext = Depends(get_context),
              _admin: User = Depends(require_admin)) -> dict:
    """The days each person is marked away, from today on (#136)."""
    return {"away": chores_of(ctx).away_days()}


@router.put("/away/{person_id}")
def set_away(person_id: str, body: AwayBody, request: Request,
             ctx: AppContext = Depends(get_context),
             admin: User = Depends(require_admin)) -> dict:
    """A parent marks the days a person will be away: their turns pass to the
    next person on those days, and their streak does not break (#136)."""
    try:
        days = chores_of(ctx).set_away(person_id, body.days)
    except ChoreError as error:
        raise _refuse(error) from error
    ctx.audit.record(actor=admin.id, action="chores.away.set", target=person_id,
                     detail={"days": len(days)}, request=request)
    return {"person": person_id, "days": days}


class SkipBody(BaseModel):
    when: Literal["yesterday", "today", "tomorrow"] = "today"
    # False takes a day off back (today's or tomorrow's).
    on: bool = True


@router.post("/streaks/{person_id}/skip")
def streak_skip(person_id: str, body: SkipBody, request: Request,
                ctx: AppContext = Depends(get_context),
                admin: User = Depends(require_admin)) -> dict:
    """A parent gives a day off, so illness or travel does not break a streak (#136)."""
    try:
        streak = chores_of(ctx).grant_skip(person_id, body.when, body.on)
    except ChoreError as error:
        raise _refuse(error) from error
    ctx.audit.record(actor=admin.id, action="chores.streak.skip", target=person_id,
                     detail={"when": body.when, "on": body.on}, request=request)
    return streak


class StreakBody(BaseModel):
    days: int = Field(ge=0, le=3650)


@router.put("/streaks/{person_id}")
def set_streak(person_id: str, body: StreakBody, request: Request,
               ctx: AppContext = Depends(get_context),
               admin: User = Depends(require_admin)) -> dict:
    """Set a streak by hand: a family moving over from a paper chart."""
    try:
        streak = chores_of(ctx).set_streak(person_id, body.days)
    except ChoreError as error:
        raise _refuse(error) from error
    ctx.audit.record(actor=admin.id, action="chores.streak.set", target=person_id,
                     detail={"days": body.days}, request=request)
    return streak


@router.get("/ledger")
def ledger(person: str | None = None, limit: int = 200, ctx: AppContext = Depends(get_context),
           _admin: User = Depends(require_admin)) -> dict:
    return {"entries": chores_of(ctx).ledger(person, min(max(limit, 1), 1000))}


@router.get("/history")
def history(chore: str | None = None, person: str | None = None, limit: int = 100,
            ctx: AppContext = Depends(get_context),
            _admin: User = Depends(require_admin)) -> dict:
    """Who did which chore when (#136), newest first: one chore's, one person's, or all."""
    return {"entries": chores_of(ctx).history(chore=chore, person=person,
                                              limit=min(max(limit, 1), 500))}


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
    # A pet is a People record under its id (#157): never one a record has.
    used |= {person.id for person in ctx.people.everyone()}
    base = slug(body.name)
    candidate, n = base, 2
    while candidate in used:
        candidate, n = f"{base[:44]}-{n}", n + 1
    return {"id": candidate}
