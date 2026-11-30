"""The TV set's power, as its box saw it over HDMI-CEC."""

from homeframe.tv import screen_watch

# Lines as the bedroom Shield logged them on 2026-10-28 (sorted; the dump is not).
B = "    [{}] time=2026-10-28 {} {}\n"


def dump(now, *events):
    return now + "\n" + "".join(B.format(*e) for e in events)


def test_the_tvs_own_standby_is_off_at_once_though_hot_plug_lags():
    out = dump(
        "2026-10-28 13:31:00",
        ("R", "13:29:43.498", "message=<Give Device Power Status> 0B:8F"),
        ("R", "13:29:40.477", "message=<Standby> BF:36"),  # the Shield's: the TCL ignored it
        ("R", "13:30:31.143", "message=<Standby> 0F:36"),
    )
    assert screen_watch.parse(out) is False


def test_the_tv_asking_for_power_status_each_minute_is_on():
    out = dump(
        "2026-10-28 09:06:30",
        ("H", "09:00:02.562", "hotplug port=1 connected=true"),
        ("R", "09:05:06.865", "message=<Give Device Power Status> 0B:8F"),
    )
    assert screen_watch.parse(out) is True


def test_a_stale_on_is_unknown_and_off_stands():
    on = dump(
        "2026-10-28 10:00:00", ("R", "09:05:06.865", "message=<Give Device Power Status> 0B:8F")
    )
    assert screen_watch.parse(on) is None
    off = dump("2026-10-28 13:00:00", ("H", "09:20:09.143", "hotplug port=1 connected=false"))
    assert screen_watch.parse(off) is False


def test_an_lg_announcing_its_vendor_id_in_standby_is_not_on():
    out = dump(
        "2026-10-28 13:35:41",
        ("R", "13:35:32.312", "message=<Device Vendor Id> 0F:87:00:E0:91"),
    )
    assert screen_watch.parse(out) is None


def test_nothing_in_the_ring_keeps_an_off_but_not_an_on():
    assert screen_watch.parse("2026-10-28 13:00:00\n", previous=False) is False
    assert screen_watch.parse("2026-10-28 13:00:00\n", previous=True) is None


def test_an_lg_that_accepts_but_never_answers_is_not_on(monkeypatch):
    """The living-room B3 in standby: the port takes the connection and says nothing."""
    import asyncio

    monkeypatch.setattr(screen_watch, "ANSWER_S", 0.3)

    async def go():
        async def silent(reader, writer):
            await asyncio.sleep(2)
            writer.close()

        async def replies(reader, writer):
            await reader.read(10)
            writer.write(b"HTTP/1.1 101 Switching Protocols\r\n\r\n")
            await writer.drain()
            await asyncio.sleep(2)  # on: holds the socket, waiting to be registered
            writer.close()

        quiet = await asyncio.start_server(silent, "127.0.0.1", 0)
        awake = await asyncio.start_server(replies, "127.0.0.1", 0)
        async with quiet, awake:
            q = quiet.sockets[0].getsockname()[1]
            a = awake.sockets[0].getsockname()[1]
            ask = screen_watch._answers
            return await ask("127.0.0.1", q), await ask("127.0.0.1", a)

    assert asyncio.run(go()) == (False, True)


def test_an_lg_that_answers_101_and_closes_at_once_is_in_standby(monkeypatch):
    """The office set in standby (2026-11-27): 101 on 3001, then a close frame
    "Try Again Later (EWS)" within 20 ms. A bare end of stream, or a reply that is
    not a 101, is not on either."""
    import asyncio

    monkeypatch.setattr(screen_watch, "ANSWER_S", 0.3)
    monkeypatch.setattr(screen_watch, "SETTLE_S", 0.3)
    head = b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n\r\n"

    def server(reply, then_close):
        async def handle(reader, writer):
            await reader.read(10)
            writer.write(reply)
            await writer.drain()
            if not then_close:
                await asyncio.sleep(1)
            writer.close()
        return handle

    async def go():
        cases = [
            server(head + b"\x88\x17\x03\xf0Try Again Later (EWS)", True),
            server(head, True),
            server(b"HTTP/1.1 400 Bad Request\r\n\r\n", False),
        ]
        seen = []
        for handle in cases:
            srv = await asyncio.start_server(handle, "127.0.0.1", 0)
            async with srv:
                port = srv.sockets[0].getsockname()[1]
                seen.append(await screen_watch._answers("127.0.0.1", port))
        return seen

    assert asyncio.run(go()) == [False, False, False]


def test_home_assistants_webos_entity_decides_before_the_port(monkeypatch):
    """HA tracks the set's power over its own session: its off wins over a port that
    answers (the office set's standby), its on wins at once, and only a state that
    says nothing (unknown, no entity) falls back to the port."""
    import asyncio

    asked = []

    async def port_open(host, port):
        asked.append(host)
        return True

    ha = {"media_player.den_tv": "off"}

    async def ha_state(entity_id):
        return ha.get(entity_id)

    monkeypatch.setattr(screen_watch, "_set_answers", port_open)
    screen_watch.bind(ha_state=ha_state)
    tv = {"id": "den", "config": '{"tv_set": {"kind": "webos", "host": "192.0.2.128",'
                                 ' "ha_entity": "media_player.den_tv"}}'}
    try:
        seen = []
        for state in ("off", "unavailable", "on", "unknown", None):
            ha["media_player.den_tv"] = state
            seen.append(asyncio.run(screen_watch._read(tv, {})))
    finally:
        screen_watch.bind()
    assert seen == [False, False, True, True, True]
    assert len(asked) == 2, "the port is asked only when HA does not say"


def test_the_ha_entity_is_found_by_the_sets_mac_only_when_one_matches(monkeypatch):
    from homeframe.ha.registry import build_snapshot

    devices = [
        {"id": "d1", "name": "Den TV", "connections": [["mac", "02:00:5E:10:00:A2"]]},
        {"id": "d2", "name": "Loft TV", "connections": [["mac", "04:09:86:00:00:01"]]},
        {"id": "d3", "name": "Loft TV again", "connections": [["mac", "04:09:86:00:00:01"]]},
    ]
    entities = [
        {"entity_id": "media_player.den_tv", "device_id": "d1", "platform": "webostv"},
        {"entity_id": "switch.den_tv_screen", "device_id": "d1", "platform": "webostv"},
        {"entity_id": "media_player.loft_a", "device_id": "d2", "platform": "webostv"},
        {"entity_id": "media_player.loft_b", "device_id": "d3", "platform": "webostv"},
    ]

    class Registry:
        is_synced = True
        snapshot = build_snapshot(entities, devices, [])

    reg = Registry()
    assert reg.snapshot.devices["d1"].macs == ("02:00:5e:10:00:a2",)
    assert screen_watch.find_ha_entity(reg, "02:00:5e:10:00:a2") == "media_player.den_tv"
    assert screen_watch.find_ha_entity(reg, "04:09:86:00:00:01") is None, "two match"
    assert screen_watch.find_ha_entity(reg, "00:00:00:00:00:00") is None
    assert screen_watch.find_ha_entity(None, "02:00:5e:10:00:a2") is None


def test_an_lg_set_is_on_while_its_port_answers_and_off_after_two_misses(monkeypatch):
    import asyncio

    answers = iter([True, False, False])

    async def port_open(host, port):
        return next(answers)

    monkeypatch.setattr(screen_watch, "_set_answers", port_open)
    tv = {"id": "office", "config": '{"tv_set": {"kind": "webos", "host": "192.0.2.128"}}'}
    screen_watch.current["office"] = None

    async def go():
        seen = []
        for _ in range(3):
            on = await screen_watch._read(tv, {})
            screen_watch.current["office"] = on
            seen.append(on)
        return seen

    assert asyncio.run(go()) == [True, True, False], "one miss is not an off"


def test_the_set_is_found_by_its_mac_in_the_rooms_box_neighbour_table():
    table = (
        "192.0.2.20 dev eth0 lladdr 02:00:5e:10:00:3e REACHABLE\n"
        "192.0.2.150 dev eth0 lladdr 02:00:5E:10:00:A2 STALE\n"
        "fe80::1 dev eth0 lladdr 02:00:5e:10:00:a2 router STALE\n"
    )
    assert screen_watch.neighbour_ip(table, "02:00:5e:10:00:a2") == "192.0.2.150"
    assert screen_watch.neighbour_ip(table, "00:00:00:00:00:00") is None


class FakeTransport:
    def __init__(self):
        self.sent = {}

    def publish(self, topic, payload, retain=False):
        self.sent[topic] = payload

    def subscribe(self, topic):
        pass


def test_the_screen_sensor_is_announced_and_comes_back_after_a_reconnect():
    from homeframe.mqtt.bridge import MqttBridge

    panels = type("P", (), {"list": lambda self: []})()
    bridge = MqttBridge(panels, None, transport=FakeTransport())
    bridge.connected = True
    bridge.publish_tv_screen("bedroom", "Bedroom", False)
    t = bridge._transport.sent
    assert t["hadash/tv/bedroom/screen/state"] == "OFF"
    config = t["homeassistant/binary_sensor/hadash_tv_bedroom/screen/config"]
    assert '"name":"Screen"' in config and '"name":"Bedroom TV"' in config
    bridge._transport.sent = {}
    bridge.on_connect()
    assert bridge._transport.sent["hadash/tv/bedroom/screen/state"] == "OFF"
