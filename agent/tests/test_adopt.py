"""Adoption mode (adopt.py) and the update beacons (software.py): a Pi with no
token shows a pairing code and keeps what it is handed; updates pass to the root
helpers through files, only with a version and hash the server gave."""

from __future__ import annotations

import json
import stat

from hadash_agent import adopt
from hadash_agent.config import AgentConfig, ConfigError
from hadash_agent.software import Software


class FakeServer:
    def __init__(self, waits):
        self.calls = []
        self.waits = list(waits)
        self.starts = 0

    def __call__(self, url, body, timeout):
        self.calls.append((url.rsplit("/", 1)[-1], body))
        if url.endswith("/start"):
            self.starts += 1
            return {
                "pair_id": f"p{self.starts}",
                "secret": "s",
                "code": "K7P-4QX",
                "expires_in": 600,
            }
        return self.waits.pop(0) if self.waits else {"status": "waiting"}


class Ads:
    def __init__(self):
        self.started = self.stopped = 0

    def start(self, name, model):
        self.started += 1

    def stop(self):
        self.stopped += 1


def _adoption(server, shown, *, works=lambda url: True):
    return adopt.Adoption(
        "http://homeframe.local:8080/",
        show=lambda url: shown.append(url) or works(url),
        notify=lambda _s: None,
        post=server,
        advertiser=Ads(),
        sleep=lambda _s: None,
        name="Raspberry Pi 5 · hall-pi",
    )


def test_it_shows_the_code_and_returns_what_it_is_handed() -> None:
    server = FakeServer(
        [
            {"status": "waiting"},
            {
                "status": "paired",
                "token": "tok",
                "panel_id": "hall",
                "discovery_secret": "sec",
            },
        ]
    )
    shown: list[str] = []
    delivered = _adoption(server, shown).run()
    assert delivered == {
        "device_token": "tok",
        "discovery_secret": "sec",
        "panel_id": "hall",
        "server_url": "http://homeframe.local:8080",
    }
    assert server.calls[0] == (
        "start",
        {"kind": "agent", "label": "Raspberry Pi 5 · hall-pi"},
    )
    # A page the kiosk will open (http, the server's own), the code after the
    # '#': drawn by the page, never sent to the server in a request line.
    assert shown[0] == "http://homeframe.local:8080/agent/code#K7P-4QX"
    assert server.calls[1] == ("wait", {"pair_id": "p1", "secret": "s", "shown": True})


def test_a_kiosk_that_cannot_show_the_code_yet_is_asked_again() -> None:
    """Right after the first boot's restart the browser is not up: showing the
    code fails, and the agent keeps trying and tells the server meanwhile."""
    attempts = {"n": 0}

    def works(_url):
        attempts["n"] += 1
        return attempts["n"] >= 7

    server = FakeServer([{"status": "waiting"}, {"status": "paired", "token": "t"}])
    shown: list[str] = []
    assert _adoption(server, shown, works=works).run()
    assert len(shown) == 7  # five quick tries, a wait, then two more
    waits = [body for name, body in server.calls if name == "wait"]
    assert [w["shown"] for w in waits] == [False, True]


def test_the_kiosk_would_open_the_code_page() -> None:
    """The real controller refuses anything but http(s): the page must pass."""
    from hadash_agent.kiosk import KioskController

    opened = []

    def opener(url, timeout, method="GET"):
        opened.append(url)
        return b"[]" if url.endswith("/json/list") else b"{}"

    kiosk = KioskController(cdp_port=9222, opener=opener)
    assert kiosk.navigate(adopt.code_url("http://homeframe.local:8080", "K7P-4QX"))
    assert any(u.endswith("/json/new?http://homeframe.local:8080/agent/code%23K7P-4QX") for u in opened)


def test_an_expired_code_starts_again() -> None:
    server = FakeServer(
        [{"status": "expired"}, {"status": "paired", "token": "t", "panel_id": "x"}]
    )
    assert _adoption(server, []).run()
    assert server.starts == 2


def test_only_a_code_goes_in_the_page_address() -> None:
    assert adopt.code_url("http://h:8080/", "<b>K7P-4QX</b>") == "http://h:8080/agent/code#bK7P-4QXb"


def test_the_token_is_kept_private(tmp_path) -> None:
    adopt.save_paired(
        tmp_path, {"device_token": "tok", "panel_id": "hall", "extra": "x"}
    )
    path = tmp_path / adopt.PAIRED_FILE
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert json.loads(path.read_text()) == {"device_token": "tok", "panel_id": "hall"}
    assert adopt.load_paired(tmp_path)["device_token"] == "tok"


def test_a_pairing_config_needs_no_token_but_others_do() -> None:
    config = AgentConfig.from_dict({"server": {"url": "http://h:8080", "pair": True}})
    assert config.pairing and config.device_token == ""
    try:
        AgentConfig.from_dict({"server": {"url": "http://h:8080"}})
    except ConfigError:
        pass
    else:
        raise AssertionError("a token is required without pair = true")


# --- software.py ----------------------------------------------------------------------


RID = "0123456789abcdef0123456789abcdef"


def test_an_update_is_requested_once_and_only_with_the_servers_request_id(tmp_path) -> None:
    run = tmp_path / "run"
    software = Software(tmp_path, run_dir=run)
    software.apply({"update": {"version": "0.4.0", "request": "nope"}}, running="0.3.2")
    assert not (run / "update-request").exists()
    software.apply({"update": {"version": "0.4.0", "request": RID}}, running="0.3.2")
    assert json.loads((run / "update-request").read_text()) == {
        "version": "0.4.0",
        "request": RID,
    }
    (run / "update-request").unlink()
    software.apply({"update": {"version": "0.4.0", "request": RID}}, running="0.3.2")
    assert not (run / "update-request").exists(), "asked once"
    software.apply({"update": {"version": "0.4.0", "request": "f" * 32}}, running="0.4.0")
    assert not (run / "update-request").exists(), "already running it"


def test_safe_to_restart_needs_rest_idle_and_no_alarm(tmp_path) -> None:
    run = tmp_path / "run"
    software = Software(tmp_path, run_dir=run, clock=lambda: 1000)
    beacon = run / "safe-to-restart"
    software.beacons(
        running="0.4.0", healthy=True, resting=True, idle_s=900, restart_ok=True
    )
    assert beacon.exists() and (run / "healthy").read_text() == "0.4.0"
    software.beacons(
        running="0.4.0", healthy=True, resting=True, idle_s=60, restart_ok=True
    )
    assert not beacon.exists(), "touched in the last 10 minutes"
    software.beacons(
        running="0.4.0", healthy=True, resting=True, idle_s=900, restart_ok=False
    )
    assert not beacon.exists(), "an alarm is due"
    software.beacons(
        running="0.4.0", healthy=True, resting=False, idle_s=900, restart_ok=True
    )
    assert not beacon.exists(), "in use"


def test_it_reports_what_root_wrote_and_keeps_the_schedule(tmp_path) -> None:
    root = tmp_path / "root-state"
    root.mkdir()
    (root / "os-updates.json").write_text('{"count": 14}')
    (root / "update-result.json").write_text(
        json.dumps({"request": RID, "version": "0.4.0", "ok": False, "kept": "0.3.2",
                    "reason": "no page", "junk": 1})
    )
    # What the agent's own directory says is not root's word.
    (tmp_path / "os-updates.json").write_text('{"count": 99}')
    software = Software(tmp_path, run_dir=tmp_path / "run", root_dir=root)
    fields = software.report_fields()
    assert fields["os_updates"] == 14
    assert fields["update_result"] == {
        "request": RID,
        "version": "0.4.0",
        "ok": False,
        "kept": "0.3.2",
        "reason": "no page",
    }
    software.apply(
        {"os_updates_policy": {"enabled": True, "at": "03:30"}}, running="0.4.0"
    )
    assert json.loads((tmp_path / "os-policy.json").read_text()) == {
        "enabled": True,
        "at": "03:30",
    }


def test_it_says_whether_it_can_update_itself(tmp_path) -> None:
    helper, key = tmp_path / "hadash-helper", tmp_path / "update-key.pem"
    software = Software(tmp_path, run_dir=tmp_path / "run", helper=helper, key=key)
    assert software.report_fields()["ota"] is False
    helper.write_text("x")
    assert software.report_fields()["ota"] is False, "no pinned key: reinstall"
    key.write_text("k")
    assert software.report_fields()["ota"] is True


def test_a_screen_from_an_image_says_so(tmp_path) -> None:
    marker = tmp_path / "image"
    software = Software(tmp_path, run_dir=tmp_path / "run", image_marker=marker)
    assert "image" not in software.report_fields()
    marker.write_text("")
    assert software.report_fields()["image"] is True


def test_a_test_build_request_names_its_channel_and_the_servers_address(tmp_path) -> None:
    run = tmp_path / "run"
    software = Software(tmp_path, run_dir=run)
    software.apply(
        {"update": {"version": "0.4.0+test.1796030663", "request": RID, "channel": "test"}},
        running="0.4.0", server="http://192.0.2.20:8080",
    )
    assert json.loads((run / "update-request").read_text()) == {
        "version": "0.4.0+test.1796030663", "request": RID, "channel": "test",
        "server": "http://192.0.2.20:8080",
    }
    (run / "update-request").unlink()
    software.apply(
        {"update": {"version": "0.4.1", "request": "e" * 32, "channel": "beta"}}, running="0.4.0"
    )
    assert "channel" not in json.loads((run / "update-request").read_text()), "only test is a channel"


def test_root_is_asked_to_locate_the_server_once_per_address(tmp_path) -> None:
    run, helper, key = tmp_path / "run", tmp_path / "hadash-helper", tmp_path / "update-key.pem"
    software = Software(tmp_path, run_dir=run, helper=helper, key=key)
    software.apply({}, running="0.4.2", server="http://192.0.2.10:8080")
    assert not (run / "locate-request").exists(), "no helper or key: nothing to locate"
    helper.write_text("x")
    key.write_text("k")
    software.apply({}, running="0.4.2", server="http://192.0.2.10:8080")
    assert json.loads((run / "locate-request").read_text()) == {"server": "http://192.0.2.10:8080"}
    (run / "locate-request").unlink()
    software.apply({}, running="0.4.2", server="http://192.0.2.10:8080")
    assert not (run / "locate-request").exists(), "once per address"
    software.apply({}, running="0.4.2", server="http://192.0.2.20:8080")
    assert json.loads((run / "locate-request").read_text()) == {"server": "http://192.0.2.20:8080"}
