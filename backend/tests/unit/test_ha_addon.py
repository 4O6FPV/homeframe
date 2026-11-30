"""As a Home Assistant add-on, Homeframe connects to its own Home Assistant with no
token to paste."""

from homeframe.ha.config import HAConfigStore
from homeframe.ha.urls import rest_url, websocket_url
from homeframe.storage.json_store import JsonStore
from homeframe.storage.secrets import SecretStore


def _store(tmp_path):
    secrets = SecretStore(tmp_path / "secrets.enc", tmp_path / "secret.key")
    return HAConfigStore(JsonStore(tmp_path / "store").collection("config"), secrets)


def test_the_supervisor_connection_is_adopted_and_its_token_never_stored(
    tmp_path, monkeypatch
) -> None:
    store = _store(tmp_path)
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    assert store.adopt_supervisor() is False, "not an add-on: nothing happens"

    monkeypatch.setenv("SUPERVISOR_TOKEN", "from-supervisor")
    assert store.adopt_supervisor() is True
    assert store.get().base_url == "http://supervisor"
    assert store.get_token() == "from-supervisor"
    assert store.is_configured
    monkeypatch.setenv("SUPERVISOR_TOKEN", "rotated")
    assert store.get_token() == "rotated", "always the add-on's current token"
    assert store.adopt_supervisor() is False, "once"


def test_a_house_that_set_up_home_assistant_itself_is_left_alone(tmp_path, monkeypatch) -> None:
    store = _store(tmp_path)
    store.save("http://ha.local:8123", "mine", verified=True)
    monkeypatch.setenv("SUPERVISOR_TOKEN", "from-supervisor")

    assert store.adopt_supervisor() is False
    assert store.get_token() == "mine"


def test_supervisor_addresses() -> None:
    assert websocket_url("http://supervisor") == "ws://supervisor/core/websocket"
    assert rest_url("http://supervisor", "/api/image_proxy/x") == "http://supervisor/core/api/image_proxy/x"
    assert websocket_url("http://ha.local:8123") == "ws://ha.local:8123/api/websocket"
    assert rest_url("http://ha.local:8123/", "/api/x") == "http://ha.local:8123/api/x"


# --- the ports Home Assistant set (homeframe/addon.py) ---------------------------


def _settings(port: int = 8080, tv_port: int = 8520):
    from types import SimpleNamespace

    return SimpleNamespace(port=port, tv_port=tv_port)


def _supervised(monkeypatch) -> None:
    monkeypatch.setenv("SUPERVISOR_TOKEN", "test-token")
    # apply() sets these for the announcer; monkeypatch puts them back.
    monkeypatch.setenv("HOMEFRAME_ANNOUNCE_PORT", "")
    monkeypatch.setenv("HOMEFRAME_ANNOUNCE_TV_PORT", "")


def _info(network: dict) -> dict:
    return {"result": "ok", "data": {"network": network}}


def test_the_addon_listens_where_home_assistant_says(tmp_path, monkeypatch) -> None:
    from homeframe import addon

    _supervised(monkeypatch)
    asked = []
    settings = _settings()
    addon.apply(settings, fetch=lambda token: asked.append(token) or _info(
        {"8080/tcp": 8095, "8520/tcp": 8521}), port_file=tmp_path / "port")
    assert asked == ["test-token"]
    assert (settings.port, settings.tv_port) == (8095, 8521)
    assert (tmp_path / "port").read_text() == "8095"
    import os

    assert os.environ["HOMEFRAME_ANNOUNCE_PORT"] == "8095"
    assert os.environ["HOMEFRAME_ANNOUNCE_TV_PORT"] == "8521"


def test_a_cleared_tv_port_closes_the_tv_listener(tmp_path, monkeypatch) -> None:
    from homeframe import addon

    _supervised(monkeypatch)
    settings = _settings()
    addon.apply(settings, fetch=lambda _t: _info({"8080/tcp": 8095, "8520/tcp": None}),
                port_file=tmp_path / "port")
    assert (settings.port, settings.tv_port) == (8095, 0)


def test_no_supervisor_answer_keeps_the_defaults(tmp_path, monkeypatch) -> None:
    from homeframe import addon

    _supervised(monkeypatch)

    def down(_token):
        raise OSError("supervisor restarting")

    settings = _settings()
    addon.apply(settings, fetch=down, port_file=tmp_path / "port")
    assert (settings.port, settings.tv_port) == (8080, 8520)
    assert (tmp_path / "port").read_text() == "8080"


def test_outside_the_addon_nothing_is_asked(tmp_path, monkeypatch) -> None:
    from homeframe import addon

    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    settings = _settings()
    addon.apply(settings, fetch=lambda _t: 1 / 0, port_file=tmp_path / "port")
    assert settings.port == 8080 and not (tmp_path / "port").exists()


def test_the_addon_does_not_claim_port_8080() -> None:
    from pathlib import Path

    import yaml

    config = yaml.safe_load(
        (Path(__file__).resolve().parents[3] / "addon" / "config.yaml").read_text())
    assert config["hassio_api"] is True
    assert config["ports"]["8080/tcp"] != 8080
    # Health comes from the image's HEALTHCHECK, not the obsolete watchdog key.
    assert "watchdog" not in config and "boot" not in config and "startup" not in config
    # The admin opens inside Home Assistant (ingress), on a port of its own.
    assert config["ingress"] is True and config["ingress_port"] == 0


def test_the_addon_image_is_the_dockerfiles_root_started_stage() -> None:
    """The Supervisor's /data is root-owned: the add-on image starts as root and
    the entrypoint hands /data over; every other build is the runtime stage."""
    from pathlib import Path

    import yaml

    root = Path(__file__).resolve().parents[3]
    config = yaml.safe_load((root / "addon" / "config.yaml").read_text())
    assert config["image"].endswith("/homeframe-addon")
    dockerfile = (root / "deploy" / "Dockerfile").read_text()
    stages = [line.split()[-1] for line in dockerfile.splitlines() if line.startswith("FROM ")]
    assert stages[-1] == "addon" and dockerfile.rstrip().endswith("USER root")
    release = (root / ".github" / "workflows" / "release.yml").read_text()
    assert "target: runtime" in release and "target: addon" in release
    assert "-addon:${{ steps.name.outputs.version }}" in release
    assert "target: runtime" in (root / "docker-compose.yml").read_text()
