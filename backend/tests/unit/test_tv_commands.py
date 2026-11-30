"""Home Assistant's TV commands reach the TVs over their socket, with HA's id."""

import asyncio

from homeframe.tv import server


def test_a_command_event_goes_to_its_rooms_tvs_with_has_id(monkeypatch) -> None:
    sent: list[tuple[dict, list | None]] = []

    async def broadcast(msg, rooms):
        sent.append((msg, rooms))
        return rooms or ["all"]

    monkeypatch.setattr(server.hub, "broadcast", broadcast)
    runtime = server.TvRuntime()

    async def go() -> None:
        runtime.on_command({"data": {"id": "01ABC", "room": "bedroom", "action": "show_morning",
                                     "data": {"minutes": 200}}})
        runtime.on_command({"data": {"room": "all", "action": ""}})  # nothing to do
        runtime.on_command({"data": {"action": "go_home"}, "context": {"id": "01CTX"}})
        await asyncio.sleep(0)

    asyncio.run(go())
    assert sent == [
        ({"type": "command", "id": "01ABC", "action": "show_morning", "data": {"minutes": 200}},
         ["bedroom"]),
        ({"type": "command", "id": "01CTX", "action": "go_home", "data": {}}, None),
    ]
