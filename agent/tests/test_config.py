"""Config loading. Two required values; a typo means a panel that never checks in."""

from __future__ import annotations

import tomllib

import pytest

from hadash_agent.config import AgentConfig, ConfigError

MINIMAL = """
[server]
url = "https://homeframe.lan"
device_token = "tok-123"
"""


def write(tmp_path, text: str):
    path = tmp_path / "agent.toml"
    path.write_text(text)
    return path


def test_minimal_config_loads(tmp_path) -> None:
    config = AgentConfig.load(write(tmp_path, MINIMAL))
    assert config.server_url == "https://homeframe.lan"
    assert config.device_token == "tok-123"
    # Sensible defaults for the rest — a browser is a user unit.
    assert config.kiosk_user_service is True
    assert config.kiosk_service == "kiosk.service"


def test_a_trailing_slash_is_stripped(tmp_path) -> None:
    """Or every request URL ends up with a double slash."""
    config = AgentConfig.load(
        write(tmp_path, MINIMAL.replace("https://homeframe.lan", "https://homeframe.lan/"))
    )
    assert config.server_url == "https://homeframe.lan"


def test_missing_file_says_which_file(tmp_path) -> None:
    with pytest.raises(ConfigError, match="No config at"):
        AgentConfig.load(tmp_path / "absent.toml")


def test_invalid_toml_says_so(tmp_path) -> None:
    with pytest.raises(ConfigError, match="not valid TOML"):
        AgentConfig.load(write(tmp_path, "this is not toml ["))


def test_the_server_url_is_required(tmp_path) -> None:
    with pytest.raises(ConfigError, match="server.url"):
        AgentConfig.load(write(tmp_path, '[server]\ndevice_token = "t"\n'))


def test_the_device_token_is_required(tmp_path) -> None:
    with pytest.raises(ConfigError, match="device_token"):
        AgentConfig.load(write(tmp_path, '[server]\nurl = "https://x"\n'))


@pytest.mark.adversarial
def test_a_non_http_server_url_is_refused(tmp_path) -> None:
    """This is fed to urlopen, which will happily read a file:// URL."""
    text = '[server]\nurl = "file:///etc/shadow"\ndevice_token = "t"\n'
    with pytest.raises(ConfigError, match="http"):
        AgentConfig.load(write(tmp_path, text))


def test_optional_sections_round_trip(tmp_path) -> None:
    text = MINIMAL + """
[kiosk]
service = "other.service"
user_service = false
cdp_port = 9333

[screen]
touch_devices = ["/dev/input/by-path/x-event"]
dpms_command = ["wlopm", "--{state}", "HDMI-A-1"]
"""
    config = AgentConfig.load(write(tmp_path, text))
    assert config.kiosk_service == "other.service"
    assert config.kiosk_user_service is False
    assert config.cdp_port == 9333
    assert config.touch_devices == ["/dev/input/by-path/x-event"]
    assert config.dpms_command == ["wlopm", "--{state}", "HDMI-A-1"]


def test_redacted_hides_the_token() -> None:
    config = AgentConfig(server_url="https://x", device_token="tok-secret")
    rendered = str(config.redacted())
    assert "tok-secret" not in rendered
    assert "***" in rendered


def test_the_shipped_example_config_is_valid() -> None:
    """A broken example is worse than none — it is what everyone copies."""
    from pathlib import Path

    example = Path(__file__).resolve().parents[1] / "hadash-agent.example.toml"
    config = AgentConfig.load(example)
    assert config.server_url
    assert config.device_token


# --- kiosk.restart ------------------------------------------------------------


def _minimal(extra: str = "") -> str:
    return (
        '[server]\nurl = "http://panel.lan:8080"\ndevice_token = "t"\n' + extra
    )


def test_the_restart_strategy_defaults_to_restarting_the_unit() -> None:
    assert AgentConfig.from_dict(tomllib.loads(_minimal())).kiosk_restart == "unit"


def test_the_restart_strategy_can_be_set_to_signal() -> None:
    cfg = AgentConfig.from_dict(
        tomllib.loads(_minimal('[kiosk]\nrestart = "signal"\n'))
    )
    assert cfg.kiosk_restart == "signal"


def test_the_restart_strategy_is_case_and_space_insensitive() -> None:
    """Hand-edited over SSH at 11pm — ` Signal ` is the same intent."""
    cfg = AgentConfig.from_dict(
        tomllib.loads(_minimal('[kiosk]\nrestart = "  Signal  "\n'))
    )
    assert cfg.kiosk_restart == "signal"


@pytest.mark.adversarial
def test_an_unknown_restart_strategy_falls_back_rather_than_killing_the_agent(
    caplog,
) -> None:
    """A typo in a recovery setting must not leave the panel with no agent. It
    must also not be silent: a watchdog quietly not doing what the file says is
    only discovered the next time a browser hangs."""
    with caplog.at_level("WARNING"):
        cfg = AgentConfig.from_dict(
            tomllib.loads(_minimal('[kiosk]\nrestart = "kilbrowser"\n'))
        )
    assert cfg.kiosk_restart == "unit"
    assert "kiosk_restart_unknown" in caplog.text


def test_the_restart_strategy_is_reported_at_startup() -> None:
    """redacted() is what lands in the journal, and it is the only way to tell
    from a log which strategy a panel actually resolved to."""
    cfg = AgentConfig.from_dict(
        tomllib.loads(_minimal('[kiosk]\nrestart = "signal"\n'))
    )
    assert cfg.redacted()["kiosk_restart"] == "signal"
    assert cfg.redacted()["device_token"] == "***"


# --- cache_dir: the knob stays, the warning is new -----------------------------


def test_a_configured_cache_dir_is_warned_about(caplog) -> None:
    """The kitchen's toml pointed the cache under another user's home; the
    unit runs as `hadash` under ProtectSystem=strict, so the offline policy
    cache the design rests on had never been written once. The knob is
    honoured (odd boards, tests) but it is a warning, not a setting."""
    with caplog.at_level("WARNING"):
        cfg = AgentConfig.from_dict(
            tomllib.loads('cache_dir = "/home/piuser/hadash"\n' + _minimal())
        )
    assert str(cfg.cache_dir) == "/home/piuser/hadash"
    assert "cache_dir_overridden" in caplog.text
    assert cfg.redacted()["cache_dir"] == "/home/piuser/hadash"


def test_the_default_cache_dir_draws_no_warning(caplog) -> None:
    from hadash_agent.config import DEFAULT_CACHE_DIR

    with caplog.at_level("WARNING"):
        cfg = AgentConfig.from_dict(tomllib.loads(_minimal()))
    assert cfg.cache_dir == DEFAULT_CACHE_DIR
    assert "cache_dir_overridden" not in caplog.text


# --- discovery_secret ----------------------------------------------------------


def test_discovery_secret_round_trips_and_is_redacted() -> None:
    """The proof a discovered server must give before adoption. It is a
    credential, so the startup line says only whether it is there."""
    cfg = AgentConfig.from_dict(
        tomllib.loads(_minimal('discovery_secret = "shh-shared-secret"\n'))
    )
    assert cfg.discovery_secret == "shh-shared-secret"
    rendered = str(cfg.redacted())
    assert "shh-shared-secret" not in rendered
    assert cfg.redacted()["discovery_secret"] == "***"

    # Absent is a state the journal must be able to tell from present: an
    # agent without it never adopts a discovered server.
    bare = AgentConfig.from_dict(tomllib.loads(_minimal()))
    assert bare.discovery_secret is None
    assert bare.redacted()["discovery_secret"] is None
