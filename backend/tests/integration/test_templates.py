"""Server-side templates — FR-HA-7, FR-SEC-6.

The focused adversarial item here is "XSS via template widget": the template
widget is an injection surface. Two distinct concerns are tested here:

1. **Injection into the panel.** A template that renders `<script>` must not
   execute. That guarantee lives at the point of insertion (the runtime uses
   `textContent`), and is asserted end-to-end in the browser suite; here we
   assert the backend does not *pre-mangle* the string, because silently
   corrupting output would look like a rendering bug and would also create the
   false impression that the result is safe to inject as HTML.

2. **Injection into Home Assistant.** A template runs Jinja inside HA with
   access to all state. A panel must not be able to supply an arbitrary one, or
   a compromised kiosk becomes a read-anything oracle.
"""

from __future__ import annotations

import time

import pytest

from homeframe.ha.templates import (
    MAX_RESULT_LENGTH,
    MAX_TEMPLATE_LENGTH,
    sanitize_result,
    template_key,
)
from tests.conftest import AdminClient, without_session
from tests.doubles.boards import seed_legacy
from tests.doubles.mock_ha import VALID_TOKEN, MockHA, threaded_mock_ha

TEMPLATE = "{{ states('sensor.bedroom_temperature') }}"


@pytest.fixture
def ha() -> MockHA:
    with threaded_mock_ha() as runner:
        yield runner.mock


def board(template: str = TEMPLATE) -> dict:
    return {
        "id": "kitchen",
        "name": "Kitchen",
        "profile_id": "pi-15in-1080p",
        "pages": [
            {
                "id": "home",
                "name": "Home",
                "widgets": [
                    {
                        "id": "tpl1",
                        "type": "template",
                        "x": 0,
                        "y": 0,
                        "w": 4,
                        "h": 2,
                        "config": {"template": template},
                    }
                ],
            }
        ],
    }


@pytest.fixture
def connected(admin_client: AdminClient, ha: MockHA, app):
    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    # Template widgets live on grid boards, which are retired: no screen can be
    # given a new one, but the records on disk are still served until deleted,
    # so the server's guard is still the thing between a panel and HA's Jinja.
    # They are written to the store the way they got there.
    admin_client.ctx = app.state.ctx
    return admin_client


def open_panel(admin: AdminClient, dashboard_id: str = "kitchen"):
    return admin.raw.websocket_connect(f"/ws/panel?dashboard_id={dashboard_id}")


def next_template_result(ws, limit: int = 15) -> dict:
    for _ in range(limit):
        message = ws.receive_json()
        if message.get("type") == "template_result":
            return message
    raise AssertionError("no template_result received")


# --- rendering (FR-HA-7) ---------------------------------------------------


def test_template_renders_and_is_pushed_to_the_panel(connected: AdminClient) -> None:
    seed_legacy(connected.ctx, board())

    with open_panel(connected) as ws:
        ws.receive_json()  # hello
        ws.receive_json()  # states
        ws.send_json({"type": "subscribe_template", "widget_id": "tpl1", "template": TEMPLATE})

        result = next_template_result(ws)
        assert result["widget_id"] == "tpl1"
        assert result["result"] == "68.4"
        assert result["error"] is None


def test_template_re_renders_when_a_referenced_entity_changes(
    connected: AdminClient, ha: MockHA
) -> None:
    """FR-HA-7: "re-renders on change"."""
    seed_legacy(connected.ctx, board())

    with open_panel(connected) as ws:
        ws.receive_json()
        ws.receive_json()
        ws.send_json({"type": "subscribe_template", "widget_id": "tpl1", "template": TEMPLATE})
        assert next_template_result(ws)["result"] == "68.4"

        import asyncio

        loop = ha._server.get_loop()  # noqa: SLF001
        asyncio.run_coroutine_threadsafe(
            ha.set_state("sensor.bedroom_temperature", "71.9"), loop
        ).result(timeout=5)

        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            message = next_template_result(ws)
            if message["result"] == "71.9":
                break
        else:
            pytest.fail("template did not re-render on state change")


def test_two_widgets_share_one_upstream_subscription(connected: AdminClient, app) -> None:
    """Identical templates are keyed by content, so six tiles showing the same
    clock cost one upstream render."""
    document = board()
    document["pages"][0]["widgets"].append(
        {
            "id": "tpl2",
            "type": "template",
            "x": 4,
            "y": 0,
            "w": 4,
            "h": 2,
            "config": {"template": TEMPLATE},
        }
    )
    seed_legacy(connected.ctx, document)

    with open_panel(connected) as ws:
        ws.receive_json()
        ws.receive_json()
        ws.send_json({"type": "subscribe_template", "widget_id": "tpl1", "template": TEMPLATE})
        next_template_result(ws)
        ws.send_json({"type": "subscribe_template", "widget_id": "tpl2", "template": TEMPLATE})
        next_template_result(ws)

        assert app.state.ctx.templates.active_count == 1


def test_template_error_is_reported_not_swallowed(connected: AdminClient, ha: MockHA) -> None:
    """A template with a typo should show its error on the panel rather than
    render nothing forever."""
    ha.template_error = "UndefinedError: 'states' is undefined"
    seed_legacy(connected.ctx, board())

    with open_panel(connected) as ws:
        ws.receive_json()
        ws.receive_json()
        ws.send_json({"type": "subscribe_template", "widget_id": "tpl1", "template": TEMPLATE})

        result = next_template_result(ws)
        assert result["error"] and "UndefinedError" in result["error"]


def test_unsubscribing_releases_the_upstream_subscription(
    connected: AdminClient, app
) -> None:
    seed_legacy(connected.ctx, board())

    with open_panel(connected) as ws:
        ws.receive_json()
        ws.receive_json()
        ws.send_json({"type": "subscribe_template", "widget_id": "tpl1", "template": TEMPLATE})
        next_template_result(ws)
        assert app.state.ctx.templates.active_count == 1

        ws.send_json({"type": "unsubscribe_template", "widget_id": "tpl1"})
        deadline = time.monotonic() + 3
        while app.state.ctx.templates.active_count and time.monotonic() < deadline:
            time.sleep(0.05)
        assert app.state.ctx.templates.active_count == 0


def test_disconnecting_releases_subscriptions(connected: AdminClient, app) -> None:
    seed_legacy(connected.ctx, board())

    with open_panel(connected) as ws:
        ws.receive_json()
        ws.receive_json()
        ws.send_json({"type": "subscribe_template", "widget_id": "tpl1", "template": TEMPLATE})
        next_template_result(ws)

    deadline = time.monotonic() + 3
    while app.state.ctx.templates.active_count and time.monotonic() < deadline:
        time.sleep(0.05)
    assert app.state.ctx.templates.active_count == 0


# --- FR-SEC-6: injection into the panel ------------------------------------

XSS_TEMPLATES = [
    "<script>window.__pwned=1</script>",
    "<img src=x onerror=window.__pwned=1>",
    "</div><script>alert(1)</script>",
    "<svg/onload=alert(1)>",
    "javascript:alert(1)",
]


@pytest.mark.adversarial
@pytest.mark.parametrize("payload", XSS_TEMPLATES)
def test_template_output_is_delivered_verbatim_not_mangled(
    connected: AdminClient, payload: str
) -> None:
    """The backend must not strip markup.

    Stripping would corrupt legitimate output (`{{ x }} < 20` is not a tag) and
    would imply the result is safe to inject as HTML — which is the assumption
    that causes XSS. The result is delivered exactly as HA rendered it, and the
    runtime inserts it with `textContent`, which is asserted in the browser
    suite.
    """
    seed_legacy(connected.ctx, board(payload))

    with open_panel(connected) as ws:
        ws.receive_json()
        ws.receive_json()
        ws.send_json({"type": "subscribe_template", "widget_id": "tpl1", "template": payload})

        result = next_template_result(ws)
        assert result["result"] == payload


@pytest.mark.adversarial
def test_control_characters_are_removed(connected: AdminClient) -> None:
    assert sanitize_result("a\x00b\x07c") == "abc"
    assert sanitize_result("keep\ttabs\nand newlines") == "keep\ttabs\nand newlines"


@pytest.mark.adversarial
def test_oversized_results_are_truncated() -> None:
    result = sanitize_result("x" * (MAX_RESULT_LENGTH + 5000))
    assert len(result) <= MAX_RESULT_LENGTH + 32
    assert result.endswith("(truncated)")


@pytest.mark.adversarial
def test_non_string_results_are_coerced() -> None:
    assert sanitize_result(42) == "42"
    assert sanitize_result(None) == ""
    assert sanitize_result(True) == "True"


# --- FR-SEC-6: injection into Home Assistant -------------------------------


@pytest.mark.adversarial
def test_a_panel_cannot_render_an_arbitrary_template(connected: AdminClient) -> None:
    """A template runs Jinja inside HA with access to all state. A compromised
    kiosk supplying its own would be a read-anything oracle."""
    seed_legacy(connected.ctx, board())

    with open_panel(connected) as ws:
        ws.receive_json()
        ws.receive_json()
        ws.send_json(
            {
                "type": "subscribe_template",
                "widget_id": "evil",
                "template": "{{ states | list }}",
            }
        )

        result = next_template_result(ws)
        assert result["error"] == "Template is not part of this dashboard"
        assert result.get("result") is None


@pytest.mark.adversarial
def test_a_template_from_another_dashboard_is_refused(connected: AdminClient) -> None:
    seed_legacy(connected.ctx, board())
    other = board("{{ states('sensor.secret') }}")
    other["id"] = "bedroom"
    seed_legacy(connected.ctx, other)

    with open_panel(connected, "kitchen") as ws:
        ws.receive_json()
        ws.receive_json()
        ws.send_json(
            {
                "type": "subscribe_template",
                "widget_id": "tpl1",
                "template": "{{ states('sensor.secret') }}",
            }
        )
        assert next_template_result(ws)["error"]


@pytest.mark.adversarial
def test_oversized_templates_are_refused(connected: AdminClient) -> None:
    huge = "{{ 1 }}" + "x" * MAX_TEMPLATE_LENGTH
    seed_legacy(connected.ctx, board(huge))

    with open_panel(connected) as ws:
        ws.receive_json()
        ws.receive_json()
        ws.send_json({"type": "subscribe_template", "widget_id": "tpl1", "template": huge})
        assert next_template_result(ws)["error"]


@pytest.mark.adversarial
@pytest.mark.parametrize("bad", ["", "   ", None, 42, {"nested": "object"}])
def test_malformed_subscribe_requests_do_not_drop_the_panel(
    connected: AdminClient, bad
) -> None:
    seed_legacy(connected.ctx, board())

    with open_panel(connected) as ws:
        ws.receive_json()
        ws.receive_json()
        ws.send_json({"type": "subscribe_template", "widget_id": "tpl1", "template": bad})
        assert next_template_result(ws)["error"]

        # Still alive.
        ws.send_json({"type": "ping", "id": 1})
        for _ in range(10):
            if ws.receive_json().get("type") == "pong":
                break
        else:
            pytest.fail("panel stopped responding")


@pytest.mark.adversarial
def test_template_subscription_requires_authentication(connected: AdminClient) -> None:
    from starlette.websockets import WebSocketDisconnect

    seed_legacy(connected.ctx, board())

    with without_session(connected) as anon, pytest.raises(WebSocketDisconnect):
        with anon.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
            ws.receive_json()


def test_template_key_is_content_addressed() -> None:
    assert template_key("{{ 1 }}") == template_key("{{ 1 }}")
    assert template_key("{{ 1 }}") != template_key("{{ 2 }}")
