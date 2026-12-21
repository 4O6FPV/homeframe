"""The automation layer on its own (automation/): scopes, the safety rule, webhook
signatures, and `run`'s order of checks. The HTTP and MCP front doors are in
tests/integration/test_automation_api.py and test_mcp_server.py."""

from __future__ import annotations

import pytest

from homeframe.automation import core, safety, scopes, webhooks
from homeframe.automation.core import ActionError, Caller
from homeframe.models.api_token import AUTOMATION_SCOPE, INTEGRATION_SCOPE, ApiToken

# A key id has the shape of 12 hex digits; one that reads as a placeholder, not a secret.
KEY_ID = "0" * 12


def _token(scope: str = AUTOMATION_SCOPE, granted: list[str] | None = None) -> ApiToken:
    return ApiToken(
        id=KEY_ID, name="Node-RED", scope=scope, token_hash="sha256$x",
        created_at="2026-01-01T00:00:00+00:00", scopes=list(granted or []),
    )


class Trail:
    def __init__(self) -> None:
        self.entries: list[dict] = []

    def record(self, **entry) -> None:
        self.entries.append(entry)


class Ctx:
    def __init__(self) -> None:
        self.audit = Trail()


# --- scopes -----------------------------------------------------------------------


def test_a_new_key_never_holds_delete_or_tv_by_default() -> None:
    assert set(scopes.DEFAULT_SCOPES) == {"read", "screens", "lists"}
    assert "delete" not in scopes.DEFAULT_SCOPES


def test_scopes_are_cleaned_into_catalog_order_and_unknown_ones_refused() -> None:
    assert scopes.clean(["lists", "read"]) == ["read", "lists"]
    with pytest.raises(ValueError, match="service_buttons"):
        scopes.clean(["service_buttons"])
    with pytest.raises(ValueError, match="locks"):
        scopes.clean(["locks"])


def test_the_integration_token_holds_its_fixed_set_and_a_key_only_its_own() -> None:
    assert Caller(_token(INTEGRATION_SCOPE), "integration").scopes == scopes.INTEGRATION_SCOPES
    assert Caller(_token(granted=["read"]), "http").scopes == {"read"}


# --- the safety rule -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("service", "data"),
    [
        ("lock.unlock", {}),
        ("alarm_control_panel.alarm_disarm", {"code": "1234"}),
        ("cover.open_cover", {"entity_id": "cover.blinds"}),
        ("homeassistant.turn_on", {"entity_id": "lock.front_door"}),
        ("homeassistant.turn_off", {"target": {"entity_id": ["light.x", "cover.gate"]}}),
        ("script.open_garage", {}),
        ("button.press", {"entity_id": "button.Garage_Opener"}),
        ("switch.turn_on", {"entity_id": "switch.relay", "note": "garage"}),
    ],
)
def test_a_button_that_touches_a_lock_garage_or_alarm_is_guarded(service, data) -> None:
    assert safety.guarded_button(service, data)


@pytest.mark.parametrize(
    ("service", "data"),
    [("script.snooze_washer", {"room": "tv"}), ("light.turn_off", {"entity_id": "light.den"})],
)
def test_an_ordinary_button_is_not(service, data) -> None:
    assert not safety.guarded_button(service, data)


def test_every_action_calls_home_assistant_only_through_todo() -> None:
    """The rule's structural half: one module reaches Home Assistant, and only
    the to-do services on a `todo.` entity."""
    import inspect

    from homeframe.automation import board_drafts, boards, lists, reads, screens, tv

    for module in (board_drafts, boards, reads, screens, tv):
        source = inspect.getsource(module)
        assert "services.call(" not in source and "send_command(" not in source, module.__name__
    source = inspect.getsource(lists)
    assert source.count("services.call(") == 1 and '"todo", service' in source
    assert source.count("send_command(") == 1 and 'domain="todo"' in source
    assert 'startswith("todo.")' in source


# --- webhook signatures --------------------------------------------------------------


def test_a_signed_call_passes_once_and_a_replay_or_stale_one_does_not() -> None:
    verifier = webhooks.Verifier()
    body = b'{"action":"show_message"}'
    secret = webhooks.new_secret()
    signature = webhooks.sign(secret, "1000", body)
    assert verifier.check(secret, "1000", signature, body, now=1010) is None
    assert "already" in verifier.check(secret, "1000", signature, body, now=1011)
    assert "five minutes" in verifier.check(secret, "1000", signature, body, now=2000)
    assert "does not match" in verifier.check(secret, "1001", signature, body, now=1010)
    assert "does not match" in verifier.check(secret, "1000", signature, body + b" ", now=1010)
    assert "signed" in verifier.check(secret, None, None, body, now=1010)
    assert "number" in verifier.check(secret, "soon", signature, body, now=1010)


# --- run -------------------------------------------------------------------------------


async def test_a_missing_scope_is_refused_and_written_down_before_any_input_is_read() -> None:
    ctx = Ctx()
    caller = Caller(_token(granted=["read"]), "http")
    with pytest.raises(ActionError) as refused:
        await core.run(ctx, "show_message", {"nonsense": True}, caller)
    assert refused.value.status == 403 and "screens" in refused.value.message
    (entry,) = ctx.audit.entries
    assert entry["action"] == "automation.show_message"
    assert entry["outcome"] == "refused 403" and entry["actor"] == f"apikey:{KEY_ID}"
    assert entry["detail"]["via"] == "http"


async def test_bad_input_is_a_422_in_words_and_an_unknown_action_a_404() -> None:
    ctx = Ctx()
    caller = Caller(_token(granted=["screens"]), "http")
    with pytest.raises(ActionError) as bad:
        await core.run(ctx, "show_message", {"message": "", "seconds": 1}, caller)
    assert bad.value.status == 422 and "message" in bad.value.message
    with pytest.raises(ActionError) as missing:
        await core.run(ctx, "unlock_front_door", {}, caller)
    assert missing.value.status == 404


def test_every_action_is_described_and_needs_a_known_scope() -> None:
    import homeframe.automation.catalog  # noqa: F401

    known = scopes.KEY_SCOPES
    assert len(core.ACTIONS) >= 25
    for act in core.ACTIONS.values():
        # ANYONE: asking what it holds and asking for more (automation/access.py).
        assert act.scope in known or act.scope == scopes.ANYONE, act.name
        assert len(act.description) > 30, act.name
        assert act.write == bool(act.said), f"{act.name}: a write says itself in Activity"
        if act.destructive:
            assert act.scope in ("delete", "lists"), act.name
    # Deleting what a person made needs the scope no key has by default.
    assert core.ACTIONS["delete_board"].scope == "delete"
    assert core.ACTIONS["remove_countdown"].scope == "delete"
    # A board change is a proposal, behind a scope of its own; nothing publishes (#71).
    proposing = [act for name, act in core.ACTIONS.items() if name.startswith("propose_")]
    assert len(proposing) == 7
    # A rule is a proposal too (#239), behind its own scope; the rest are a board's.
    assert all(act.scope == ("rules" if act.name == "propose_rule" else "boards")
               for act in proposing)
    assert "rules" not in scopes.DEFAULT_SCOPES and "rules" not in scopes.INTEGRATION_SCOPES
    # Every key may ask, and asking is never an approval: no action grants or approves.
    for word in ("approve", "grant"):
        assert not any(word in name.split("_") for name in core.ACTIONS), word
    assert core.ACTIONS["get_tile_catalog"].scope == "boards"
    assert "boards" not in scopes.DEFAULT_SCOPES and "boards" not in scopes.INTEGRATION_SCOPES
    assert not any("publish" in name for name in core.ACTIONS)
    for word in ("lock", "unlock", "garage", "alarm", "arm", "disarm"):
        assert not any(word in name.split("_") for name in core.ACTIONS), word
