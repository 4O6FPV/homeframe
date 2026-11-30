"""Standalone mock Home Assistant for end-to-end tests.

Wraps the same `MockHA` the backend's pytest suite uses, so the e2e run and the
integration run are driving an identical fake house — a divergence between the
two doubles would be a source of tests that pass in one layer and fail in the
other for no real reason.

Adds a small HTTP control plane on its own ephemeral port so the Node test runner can drive
state changes and read back the service calls the backend forwarded.

Seeding, and why it is not `set_state`: the panel WebSocket derives its chrome
scope — the speakers the dock may show, the people and weather the resting
screen needs — from the *entity registry* (`_chrome_ids` in panel_ws.py), and
`set_state` only writes the state table. A media player seeded by state alone
never reaches a panel unless the board happens to name it. So a seed row goes
into the registry as well as the state table, either before the backend
connects (the `HOMEFRAME_E2E_SEED` file, read at start) or afterwards through
`POST /seed`, which also fires `entity_registry_updated` so the backend
re-pulls the registry. The dock census carried this as a private copy of the
server; this is the one.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

# Import the shared double from the backend's test tree.
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "backend"))

from aiohttp import web  # noqa: E402  - optional dep, imported lazily below

from tests.doubles.mock_frigate import MockFrigate  # noqa: E402
from tests.doubles.mock_ha import MockHA, MockHAState, build_default_state  # noqa: E402

# A JSON file of seed rows (`[{entity_id, state, attributes, area_id?}, …]`)
# placed in the house before the backend connects. `MockHaProcess.start({seed})`
# writes it; nothing else needs to know the name.
SEED_ENV = "HOMEFRAME_E2E_SEED"

# Seeded rows carry a fixed timestamp so two runs produce the same house.
SEED_STAMP = "2026-01-15T12:00:00+00:00"


def register(state: MockHAState, rows: list[dict]) -> list[str]:
    """Put every row's entity in the registry, if it is not already there.

    Returns the ids newly registered. The row shape matches what HA's own
    `config/entity_registry/list` returns for a plain platform entity, which
    is what `build_default_state` writes for the default house.
    """
    known = {entry["entity_id"] for entry in state.entity_registry}
    added: list[str] = []
    for row in rows:
        entity_id = row["entity_id"]
        if entity_id in known:
            continue
        attrs = dict(row.get("attributes") or {})
        state.entity_registry.append(
            {
                "entity_id": entity_id,
                "unique_id": f"uid_{entity_id}",
                "platform": entity_id.split(".")[0],
                "name": None,
                "original_name": attrs.get("friendly_name") or entity_id,
                "device_id": None,
                "area_id": row.get("area_id"),
                "device_class": None,
                "original_device_class": attrs.get("device_class"),
                "unit_of_measurement": attrs.get("unit_of_measurement"),
                "icon": None,
                "original_icon": None,
                "disabled_by": None,
                "hidden_by": None,
                "entity_category": None,
            }
        )
        known.add(entity_id)
        added.append(entity_id)
    return added


def place(state: MockHAState, rows: list[dict]) -> None:
    """Write every row's state straight into the table — before the mock is
    serving, so there is nobody to broadcast to yet."""
    for row in rows:
        state.states[row["entity_id"]] = {
            "entity_id": row["entity_id"],
            "state": row["state"],
            "attributes": dict(row.get("attributes") or {}),
            "last_changed": SEED_STAMP,
            "last_updated": SEED_STAMP,
            "context": {"id": "01", "parent_id": None, "user_id": None},
        }


def seeded_state() -> MockHAState:
    """The default house, plus whatever the seed file adds."""
    state = build_default_state()
    seed_path = os.environ.get(SEED_ENV)
    if seed_path:
        rows = json.loads(Path(seed_path).read_text())
        register(state, rows)
        place(state, rows)
    return state


async def main() -> None:
    state = seeded_state()
    mock = MockHA(state=state)
    await mock.start()

    # Snapshot the pristine house so `/reset` can restore it between tests.
    # Restoring by *pushing state changes* rather than swapping the dict
    # matters: the backend holds its own state store, and silently rewriting
    # the mock's copy would leave the backend serving the mutated values.
    # Taken from the seeded state, so an entity the seed file added resets to
    # what the seed said rather than being left wherever a test put it.
    pristine = {
        entity_id: (entry["state"], dict(entry["attributes"]))
        for entity_id, entry in state.states.items()
    }
    ws_port = int(mock.ws_url.rsplit(":", 1)[1].split("/")[0])

    async def set_state(request: web.Request) -> web.Response:
        body = await request.json()
        await mock.set_state(
            body["entity_id"], body["state"], body.get("attributes")
        )
        return web.json_response({"ok": True})

    async def service_calls(_request: web.Request) -> web.Response:
        return web.json_response(
            [
                {
                    "domain": call.domain,
                    "service": call.service,
                    "service_data": call.service_data,
                    "target": call.target,
                }
                for call in mock.service_calls
            ]
        )

    async def seed(request: web.Request) -> web.Response:
        """Registry and state for every row, then a registry event so the
        backend re-pulls. The backend coalesces registry events for a second
        before it resyncs, and a panel takes its chrome scope at connect time
        — so a spec seeds before it opens the page, and gives the resync its
        second."""
        body = await request.json()
        rows = body.get("entities", body) if isinstance(body, dict) else body
        added = register(mock.state, rows)
        for row in rows:
            # A row seeded after start is part of the house from now on, so
            # `/reset` restores it to what the seed said rather than leaving
            # it wherever the last test put it. An entity the house already
            # had keeps its original pristine value.
            pristine.setdefault(
                row["entity_id"], (row["state"], dict(row.get("attributes") or {}))
            )
            await mock.set_state(row["entity_id"], row["state"], dict(row.get("attributes") or {}))
        if added:
            await mock.emit_event(
                "entity_registry_updated", {"action": "create", "entity_id": added[-1]}
            )
        return web.json_response({"ok": True, "registered": added})

    async def reset(_request: web.Request) -> web.Response:
        mock.service_calls.clear()
        mock.commands_received.clear()
        frigate.reset()
        for entity_id, (state, attributes) in pristine.items():
            current = mock.state.states.get(entity_id, {})
            if current.get("state") != state or current.get("attributes") != attributes:
                await mock.set_state(entity_id, state, dict(attributes))
        return web.json_response({"ok": True})

    # Frigate runs on its own thread so the e2e stack has a camera source.
    frigate = MockFrigate().start()

    async def frigate_url(_request: web.Request) -> web.Response:
        return web.json_response({"base_url": frigate.base_url})

    async def frigate_state(_request: web.Request) -> web.Response:
        return web.json_response(
            {
                "peak_concurrent_streams": frigate.peak_concurrent_streams,
                "active_streams": frigate.active_streams,
                "webrtc_offers": [offer["src"] for offer in frigate.webrtc_offers],
            }
        )

    async def frigate_fault(request: web.Request) -> web.Response:
        body = await request.json()
        if "reject_webrtc" in body:
            frigate.reject_webrtc = bool(body["reject_webrtc"])
        if "dead_cameras" in body:
            frigate.dead_cameras = set(body["dead_cameras"])
        return web.json_response({"ok": True})

    app = web.Application()
    app.add_routes(
        [
            web.post("/set_state", set_state),
            web.post("/seed", seed),
            web.get("/service_calls", service_calls),
            web.post("/reset", reset),
            web.get("/frigate_url", frigate_url),
            web.get("/frigate_state", frigate_state),
            web.post("/frigate_fault", frigate_fault),
        ]
    )
    runner = web.AppRunner(app)
    await runner.setup()
    # Port 0, and report what the kernel gave us.
    #
    # This used to be `ws_port + 1`, which is free *most* of the time and is
    # exactly the kind of assumption that makes a suite flaky rather than
    # broken: with seven spec files each booting one of these, the collision
    # shows up as a different unrelated test failing on each run.
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    control_port = site._server.sockets[0].getsockname()[1]

    print(f"HA_PORT={ws_port} CONTROL_PORT={control_port}", flush=True)
    await asyncio.Event().wait()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
