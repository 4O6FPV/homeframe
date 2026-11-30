"""A group's members, for the entity picker to open it (GET /api/ha/groups).

A Home Assistant group can hold groups — an "upstairs" group of room groups, a
light group of light groups — and the picker listed each one as a bare row with
no way to see what it switches. The members are live state, not registry data.
"""

from __future__ import annotations

import time

import pytest

from homeframe.api.ha import group_members
from tests.conftest import AdminClient
from tests.doubles.mock_ha import VALID_TOKEN, MockHA, threaded_mock_ha


def state(entity_id: str, members: object = None) -> dict:
    attributes = {} if members is None else {"entity_id": members}
    return {"entity_id": entity_id, "state": "on", "attributes": attributes}


def test_groups_list_their_direct_members_and_nest_through_their_own_entries() -> None:
    groups = group_members([
        state("group.upstairs", ["group.bedroom", "light.landing"]),
        state("group.bedroom", ["light.bed_left", "light.bed_right"]),
        state("light.kitchen", ["light.kitchen_a", "light.kitchen_b"]),  # a light group
        state("light.landing"),
    ])
    assert groups == {
        "group.upstairs": ["group.bedroom", "light.landing"],
        "group.bedroom": ["light.bed_left", "light.bed_right"],
        "light.kitchen": ["light.kitchen_a", "light.kitchen_b"],
    }


def test_odd_member_lists_are_cleaned_not_trusted() -> None:
    groups = group_members([
        state("group.loop", ["group.loop", "light.a", "light.a", 7]),
        state("group.text", "light.a"),  # not a list: not a group
        state("group.empty", []),
        "not a state",
    ])
    assert groups == {"group.loop": ["light.a"]}


@pytest.fixture
def ha() -> MockHA:
    with threaded_mock_ha() as runner:
        yield runner.mock


def test_the_admin_reads_them_from_home_assistant(admin_client: AdminClient, ha: MockHA) -> None:
    ha.state.states["group.upstairs"] = state("group.upstairs", ["group.bedroom", "light.landing"])
    ha.state.states["group.bedroom"] = state("group.bedroom", ["light.bed_left"])
    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    for _ in range(100):
        if admin_client.get("/api/ha/status").json().get("connected"):
            break
        time.sleep(0.05)

    groups = admin_client.get("/api/ha/groups").json()["groups"]
    assert groups["group.upstairs"] == ["group.bedroom", "light.landing"]
    assert groups["group.bedroom"] == ["light.bed_left"]


def test_without_home_assistant_there_are_simply_none(admin_client: AdminClient) -> None:
    response = admin_client.get("/api/ha/groups")
    assert response.status_code == 200
    assert response.json() == {"groups": {}}
