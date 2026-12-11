"""A TV draws a temporarily granted control until the grant ends (#150).

Server side: the TV's config gains the control while the grant is live, the
check allows the press, and from the grant's time the server refuses it and
tells the TV, whether or not anyone pressed anything. The TV app draws its
config's quick controls as it always has.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

import pytest

from homeframe.permissions import expiry
from homeframe.permissions import service as permissions_service
from homeframe.permissions.grants import Grant
from homeframe.tv import access as tv_access
from tests.integration import test_permissions_enforcement as enforcement
from tests.integration.test_permissions_enforcement import assign, ctx_of
from tests.integration.test_permissions_grants import funnel

ha = enforcement.ha
house = enforcement.house

TV = {"id": "den", "room": "den"}
LAMP = "light.kitchen_main"


def _now() -> datetime:
    return datetime.now().astimezone()


def drawn(admin) -> list[str]:
    permissions = ctx_of(admin).permissions
    return tv_access.shape_config(permissions, TV, {"quick_controls": []})["quick_controls"]


@pytest.mark.adversarial
def test_a_tv_draws_a_granted_control_until_the_grant_ends(house, ha, monkeypatch) -> None:
    admin, _ = house
    assign(admin, screens={"tv:den": {"profile": "guest"}})
    permissions = ctx_of(admin).permissions
    assert drawn(admin) == []
    assert funnel(admin, "tv:den", "light", "turn_on", LAMP) == "not_here"
    # No TV is set up in this house, so the den's grant is kept directly.
    permissions.grant(Grant(to="tv:den", capability="things", entities=[LAMP],
                            until=_now() + timedelta(hours=2)), actor="test")
    assert drawn(admin) == [LAMP]
    said = tv_access.access_for(permissions, ctx_of(admin), TV, {})
    assert [g["entities"] for g in said["granted"]] == [[LAMP]]
    assert funnel(admin, "tv:den", "light", "turn_on", LAMP) == "ok"

    pushed: list[list[str]] = []

    async def push(tv_ids: list[str]) -> None:
        pushed.append(list(tv_ids))

    monkeypatch.setattr(expiry, "push_tvs", push)
    # Still live: a look pushes nobody.
    assert asyncio.run(expiry.look(ctx_of(admin))) == []

    later = _now() + timedelta(hours=3)
    monkeypatch.setattr(permissions_service, "_now", lambda: later)
    # Refused by the server from its time on, before the TV is told anything.
    assert funnel(admin, "tv:den", "light", "turn_on", LAMP) == "not_here"
    assert drawn(admin) == []
    assert "granted" not in tv_access.access_for(permissions, ctx_of(admin), TV, {})
    # The TV is told once, on the clock, and the expiry is written down once.
    assert asyncio.run(expiry.look(ctx_of(admin))) == ["den"]
    assert asyncio.run(expiry.look(ctx_of(admin))) == []
    assert [ids for ids in pushed if ids] == [["den"]]
    expired = [e for e in ctx_of(admin).audit.tail(200)
               if e["action"] == "permissions.grant_expired"]
    assert len(expired) == 1 and expired[0]["target"] == "tv:den"
    assert [c.service for c in ha.service_calls] == ["turn_on"]


@pytest.mark.adversarial
@pytest.mark.parametrize("to", ["tv:den", "visitors"])
def test_a_lock_grant_stored_by_hand_for_a_tv_or_the_visitors_opens_nothing(
        house, ha, to) -> None:
    """Given through the API it is refused (422). Written into the record by
    hand, marked confirmed, it is dropped when the check reads the grants."""
    admin, _ = house
    assign(admin, screens={to: {"profile": "guest"}})
    permissions = ctx_of(admin).permissions
    forged = Grant(to=to, capability="things", entities=["lock.front_door"], sensitive=True,
                   until=_now() + timedelta(hours=2))
    permissions._put_grants([forged])  # noqa: SLF001 - the record, by hand
    assert [g.id for g in permissions.live_grants(to)] == [forged.id]
    caller = "guest" if to == "visitors" else to
    assert funnel(admin, caller, "lock", "unlock", "lock.front_door") == "not_here"
    assert funnel(admin, caller, "homeassistant", "toggle", "lock.front_door") == "not_here"
    assert ha.service_calls == []
    if to.startswith("tv:"):
        assert drawn(admin) == []
