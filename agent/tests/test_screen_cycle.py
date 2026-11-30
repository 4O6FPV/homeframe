"""The admin's "Restart screen": the agent only ever writes a USB port shape."""

from hadash_agent import screen_cycle
from hadash_agent.config import AgentConfig


def test_a_configured_port_is_written_for_roots_watcher(tmp_path) -> None:
    request = tmp_path / "screen-cycle"

    assert screen_cycle.request_cycle("1-1.2", request) is True
    assert request.read_text() == "1-1.2\n"


def test_nothing_is_written_without_a_proper_port_or_a_watcher(tmp_path) -> None:
    request = tmp_path / "screen-cycle"
    for port in ("", "1-1", "1-1.2; reboot", "../x"):
        assert screen_cycle.request_cycle(port, request) is False
    assert not request.exists()
    assert screen_cycle.request_cycle("1-1.2", tmp_path / "missing" / "screen-cycle") is False


def test_the_port_comes_from_the_screen_section(tmp_path) -> None:
    path = tmp_path / "agent.toml"
    path.write_text('[server]\nurl = "http://s:8080"\ndevice_token = "t"\n[screen]\nusb_port = "1-1.2"\n')

    assert AgentConfig.load(path).screen_usb_port == "1-1.2"
