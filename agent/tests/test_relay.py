"""An adopted screen announcing its server on its own network (relay.py).

What is under test is restraint: one long-lived child, started only when the
address changes or the child died (and then not in a hurry), stopped when the
server is lost or the pairing revoked, never announcing this machine or
something that is not a plain http(s) address.
"""

from __future__ import annotations

from hadash_agent import relay
from hadash_agent.discovery import parse_records
from hadash_agent.relay import Relay, command, relay_url
from tests.test_service import build


class Child:
    def __init__(self, argv):
        self.argv = argv
        self.alive = True
        self.terminated = False

    def poll(self):
        return None if self.alive else 1

    def terminate(self):
        self.terminated = True
        self.alive = False

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.alive = False


class Rig:
    def __init__(self, *, have_avahi=True, table=None):
        self.children: list[Child] = []
        self.now = 1000.0
        self.resolved: list[str] = []
        table = table or {}

        def spawn(argv, **_kwargs):
            self.children.append(Child(argv))
            return self.children[-1]

        def resolve(host):
            self.resolved.append(host)
            return table.get(host)

        self.relay = Relay(
            spawn=spawn,
            which=lambda _name: "/usr/bin/avahi-publish" if have_avahi else None,
            hostname=lambda: "kitchen.lan",
            resolve=resolve,
            monotonic=lambda: self.now,
        )


def test_the_announcement_carries_the_servers_url_and_says_it_is_a_relay() -> None:
    argv = command("http://192.0.2.20:8080", "kitchen")
    assert argv[:5] == ["avahi-publish", "--service", "Homeframe via kitchen", "_homeframe._tcp", "8080"]
    assert {"relay=1", "url=http://192.0.2.20:8080", "name=Homeframe"} <= set(argv)
    assert command("https://home.example.net", "k")[4] == "443"
    # What a browsing screen makes of it: the server, not this screen.
    txt = " ".join(f'"{entry}"' for entry in argv[5:])
    line = f"=;wlan0;IPv4;Homeframe\\032via\\032kitchen;_homeframe._tcp;local;kitchen.local;198.51.100.7;8080;{txt}\n"
    assert parse_records(line) == [{"name": "Homeframe", "url": "http://192.0.2.20:8080", "relay": True}]


def test_one_child_for_as_long_as_nothing_changes() -> None:
    rig = Rig()
    for _ in range(50):
        rig.relay.want("http://192.0.2.20:8080")
        rig.now += 10
    assert len(rig.children) == 1
    assert rig.relay.announcing == "http://192.0.2.20:8080"
    # And the name was looked up once, not on every tick.
    assert rig.resolved == ["192.0.2.20"]


def test_a_new_address_replaces_the_announcement_and_none_takes_it_down() -> None:
    rig = Rig()
    rig.relay.want("http://192.0.2.20:8080")
    rig.relay.want("http://192.0.2.21:8080")
    assert rig.children[0].terminated and not rig.children[1].terminated
    assert rig.children[1].argv[6] == "url=http://192.0.2.21:8080"
    rig.relay.want(None)
    assert rig.children[1].terminated and rig.relay.announcing is None
    assert len(rig.children) == 2


def test_a_child_that_died_is_not_started_again_in_a_hurry() -> None:
    rig = Rig()
    rig.relay.want("http://192.0.2.20:8080")
    rig.children[0].alive = False
    for _ in range(5):
        rig.now += 10
        rig.relay.want("http://192.0.2.20:8080")
    assert len(rig.children) == 1 and rig.relay.announcing is None
    rig.now += relay.RESTART_AFTER_S
    rig.relay.want("http://192.0.2.20:8080")
    assert len(rig.children) == 2 and rig.relay.announcing == "http://192.0.2.20:8080"


def test_no_avahi_publish_no_relay() -> None:
    rig = Rig(have_avahi=False)
    rig.relay.want("http://192.0.2.20:8080")
    rig.relay.want("http://192.0.2.20:8080")
    assert rig.children == [] and rig.relay.announcing is None


def test_what_is_announced_for_each_kind_of_address() -> None:
    table = {"homeframe.local": "192.0.2.20", "home.example.net": "192.0.2.20",
             "me.example.net": "127.0.0.1", "gone.local": None}
    resolve = table.get
    # An address: itself.
    assert relay_url("http://192.0.2.20:8080/", resolve) == "http://192.0.2.20:8080"
    # A .local name is mDNS, which is what does not reach the listener: its address.
    assert relay_url("http://homeframe.local:8080", resolve) == "http://192.0.2.20:8080"
    assert relay_url("http://gone.local:8080", resolve) is None
    # A DNS name stays a name (https needs it).
    assert relay_url("https://home.example.net", resolve) == "https://home.example.net"
    # Never this machine, never something that is not a plain address.
    assert relay_url("http://127.0.0.1:8080", resolve) is None
    assert relay_url("http://localhost:8080", resolve) is None
    assert relay_url("http://me.example.net:8080", resolve) is None
    assert relay_url("http://user:pw@192.0.2.20:8080", resolve) is None
    assert relay_url("", resolve) is None and relay_url(None, resolve) is None


# --- the agent decides when --------------------------------------------------------


class SpyRelay:
    def __init__(self):
        self.wanted: list[str | None] = []
        self.stopped = 0

    def want(self, url):
        self.wanted.append(url)

    def stop(self):
        self.stopped += 1


def _agent(tmp_path, sysfs, config: dict):
    agent, server, _clock = build(tmp_path, sysfs, server_config=config)
    server.base_url = "http://192.0.2.20:8080"
    agent.relay = spy = SpyRelay()
    return agent, server, spy


def test_an_adopted_screen_relays_only_when_the_house_wants_it(tmp_path, sysfs) -> None:
    agent, _server, spy = _agent(tmp_path, sysfs, {"panel": {"id": "kitchen"}, "discovery": {"relay": True}})
    agent.tick()
    assert spy.wanted == [None], "not before the server has answered this screen"
    assert agent.sync()
    agent.tick()
    assert spy.wanted[-1] == "http://192.0.2.20:8080"
    # A reply that does not mention it changes nothing; one that says no stops it.
    agent._apply_server_config({"screen": {}})
    agent.tick()
    assert spy.wanted[-1] == "http://192.0.2.20:8080"
    agent._apply_server_config({"discovery": {"relay": False}})
    agent.tick()
    assert spy.wanted[-1] is None


def test_a_server_that_never_said_so_is_not_relayed(tmp_path, sysfs) -> None:
    agent, _server, spy = _agent(tmp_path, sysfs, {"panel": {"id": "kitchen"}})
    assert agent.sync()
    agent.tick()
    assert spy.wanted == [None]


def test_the_relay_stops_when_the_server_is_lost_revoked_or_the_agent_stops(tmp_path, sysfs) -> None:
    agent, server, spy = _agent(tmp_path, sysfs, {"panel": {"id": "kitchen"}, "discovery": {"relay": True}})
    assert agent.sync()
    server.unreachable_streak = relay.LOST_AFTER - 1
    agent.tick()
    assert spy.wanted[-1] == "http://192.0.2.20:8080", "one blip is not a goodbye"
    server.unreachable_streak = relay.LOST_AFTER
    agent.tick()
    assert spy.wanted[-1] is None
    server.unreachable_streak = 0
    agent.tick()
    assert spy.wanted[-1] == "http://192.0.2.20:8080"
    server.rejected_streak = 1  # the server no longer knows this screen's key
    agent.tick()
    assert spy.wanted[-1] is None
    agent.stop()
    assert spy.stopped == 1
