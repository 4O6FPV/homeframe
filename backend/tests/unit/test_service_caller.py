"""The service-call proxy's own gates — the deny-list and the limiter's place.

`ServiceCaller` is the one path every control takes to Home Assistant, from
a wall panel's tap to a rule's action. Two things it must do regardless of
who is calling: never proxy the services that run code on the HA host or
take the house down, and count a wrong PIN as a spent attempt so a guarded
action cannot be guessed at for free (security-1/2).
"""

from __future__ import annotations

from typing import Any

import pytest

from homeframe.auth.passwords import hash_secret, verify_password
from homeframe.ha.service import (
    PinRequired,
    ServiceCaller,
    ServiceCallError,
    entity_refs,
    service_denied,
)

PIN = "246810"


class StubClient:
    """An HAClient stand-in that records what reached it."""

    def __init__(self) -> None:
        self.commands: list[dict[str, Any]] = []

    async def send_command(self, command: str, **payload: Any) -> dict:
        self.commands.append({"command": command, **payload})
        return {}


def caller(max_calls: int = 60) -> tuple[ServiceCaller, StubClient]:
    client = StubClient()
    return ServiceCaller(client, max_calls=max_calls, window_seconds=60.0), client  # type: ignore[arg-type]


# --- the deny-list ---------------------------------------------------------


@pytest.mark.adversarial
@pytest.mark.parametrize(
    ("domain", "service"),
    [
        ("shell_command", "anything"),
        ("python_script", "anything"),
        ("hassio", "host_reboot"),
        ("homeassistant", "restart"),
        ("homeassistant", "stop"),
        ("homeassistant", "set_location"),
        ("homeassistant", "check_config"),
        ("homeassistant", "reload_all"),
        ("homeassistant", "reload_core_config"),
        ("homeassistant", "reload_config_entry"),
    ],
)
@pytest.mark.parametrize("who", ["panel:kitchen", "user:admin", "rule:goodnight"])
async def test_the_denied_services_are_refused_for_every_caller(
    domain: str, service: str, who: str
) -> None:
    """A device token, an admin cookie carried by a rebound page and a rule
    all funnel through here, and none of them is a way to run code on the
    HA host or restart the house."""
    services, client = caller()
    with pytest.raises(ServiceCallError) as refused:
        await services.call(domain, service, caller=who)
    assert refused.value.code == "not_allowed"
    assert client.commands == []


async def test_the_generic_verbs_are_not_caught_by_the_homeassistant_rule() -> None:
    """`homeassistant.toggle` is what the runtime falls back to for a domain
    without its own toggle; the deny-list names verbs, not the domain."""
    services, client = caller()
    result = await services.call(
        "homeassistant", "toggle", target={"entity_id": "switch.kettle"}, caller="panel:k"
    )
    assert result.ok is True
    assert client.commands[-1]["service"] == "toggle"


def test_service_denied_is_the_single_definition() -> None:
    assert service_denied("shell_command", "x") is True
    assert service_denied("homeassistant", "reload_all") is True
    assert service_denied("homeassistant", "turn_on") is False
    assert service_denied("light", "turn_on") is False


# --- the limiter sits in front of the PIN ---------------------------------


@pytest.mark.adversarial
async def test_wrong_pins_count_toward_the_limiter() -> None:
    """Three wrong PINs are three refusals; the fourth attempt is rate-limited
    before the PIN is even looked at. With the checks the other way round a
    guarded action could be guessed at without ever touching the ceiling."""
    services, client = caller(max_calls=3)
    pin_hash = hash_secret(PIN)

    for _ in range(3):
        with pytest.raises(PinRequired):
            await services.call(
                "lock", "unlock", target={"entity_id": "lock.front_door"},
                caller="panel:kitchen", pin="000000", pin_hash=pin_hash,
            )

    with pytest.raises(ServiceCallError) as refused:
        await services.call(
            "lock", "unlock", target={"entity_id": "lock.front_door"},
            caller="panel:kitchen", pin=PIN, pin_hash=pin_hash,
        )
    assert refused.value.code == "rate_limited"
    assert client.commands == []


async def test_the_right_pin_still_goes_through_inside_the_limit() -> None:
    services, client = caller(max_calls=3)
    result = await services.call(
        "lock", "unlock", target={"entity_id": "lock.front_door"},
        caller="panel:kitchen", pin=PIN, pin_hash=hash_secret(PIN),
    )
    assert result.ok is True
    assert client.commands[-1]["service"] == "unlock"


# --- whose PIN it was (#239) ---------------------------------------------


@pytest.mark.adversarial
async def test_each_adults_pin_is_theirs_and_wrong_ones_still_spend_the_limit() -> None:
    """`pin_owner` names whose PIN it is; a PIN nobody has (or none) is refused
    and counts against the caller like any wrong PIN."""
    hashes = {"alex": hash_secret("1357"), "jo": hash_secret("2468")}
    told: list[dict] = []

    def owner(pin: str) -> str | None:
        return next((who for who, h in hashes.items() if verify_password(h, pin)), None)

    services, client = caller(max_calls=3)
    services.witness = lambda *args, **kwargs: told.append(kwargs)
    result = await services.call(
        "lock", "unlock", target={"entity_id": "lock.front_door"},
        caller="panel:kitchen", pin="2468", pin_owner=owner,
    )
    assert result.ok is True and len(client.commands) == 1
    for pin in (None, "0000"):
        with pytest.raises(PinRequired):
            await services.call(
                "lock", "unlock", target={"entity_id": "lock.front_door"},
                caller="panel:kitchen", pin=pin, pin_owner=owner,
            )
    with pytest.raises(ServiceCallError) as refused:
        await services.call(
            "lock", "unlock", target={"entity_id": "lock.front_door"},
            caller="panel:kitchen", pin="1357", pin_owner=owner,
        )
    assert refused.value.code == "rate_limited" and len(client.commands) == 1
    # Written down: Jo's call, then the wrong PIN as nobody's; never a PIN.
    assert [(t["pin_user"], t["ok"]) for t in told] == [("jo", True), (None, False)]


# --- entity_refs: what a call aims at --------------------------------------


def test_entity_refs_reads_the_target_in_every_shape() -> None:
    assert entity_refs({}, {"entity_id": "light.a"}) == {"light.a"}
    assert entity_refs({}, {"entity_id": ["light.a", "light.b"]}) == {"light.a", "light.b"}
    # Area and device targets name no entity; the scope check refuses them.
    assert entity_refs({}, {"area_id": "kitchen", "device_id": "abc123"}) == set()


def test_entity_refs_reads_the_entity_keys_of_the_data() -> None:
    """`media_player.join` names the rooms joining as `group_members`; the
    legacy call shape put `entity_id` in data rather than in `target`."""
    assert entity_refs({"group_members": ["media_player.kitchen"]}, {}) == {
        "media_player.kitchen"
    }
    assert entity_refs({"entity_id": "light.a"}, {}) == {"light.a"}
    assert entity_refs({"nested": {"entity_ids": ["light.a"]}}, {}) == {"light.a"}


def test_entity_refs_does_not_mistake_a_dotted_value_for_an_entity() -> None:
    """`media_content_id` and friends carry dotted strings that are not
    entities; treating them as refs would refuse a legitimate play."""
    refs = entity_refs(
        {"media_content_id": "library.music", "media_content_type": "music"},
        {"entity_id": "media_player.kitchen"},
    )
    assert refs == {"media_player.kitchen"}


def test_entity_refs_is_bounded_against_pathological_nesting() -> None:
    deep: dict = {"entity_id": "light.deep"}
    for _ in range(40):
        deep = {"wrap": deep}
    assert entity_refs(deep, {}) == set()
