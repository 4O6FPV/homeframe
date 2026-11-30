"""The ESPHome config the admin hands out for an e-paper board."""

from __future__ import annotations

import pytest
import yaml

from homeframe.eink.esphome import BOARDS, config_yaml, device_name, secret_name, valid_server
from homeframe.eink.models import EinkDisplay


class _Tagged(str):
    pass


class Loader(yaml.SafeLoader):
    """ESPHome's own tags (`!secret`, `!lambda`), kept as tagged strings."""


def _tag(tag: str):
    def construct(loader, node):
        value = _Tagged(loader.construct_scalar(node))
        value.tag = tag  # type: ignore[attr-defined]
        return value

    return construct


for _name in ("!secret", "!lambda"):
    Loader.add_constructor(_name, _tag(_name))


def display(model: str = "reterminal_e1001") -> EinkDisplay:
    return EinkDisplay(id="kitchen-eink", name="Kitchen e-ink", protocol="esphome", model=model,
                       width=800, height=480, room_id="kitchen")


@pytest.mark.parametrize("model", sorted(BOARDS))
def test_the_config_is_valid_yaml_with_the_right_shape(model: str) -> None:
    text = config_yaml(display(model), "http://192.0.2.10:8080")
    config = yaml.load(text, Loader=Loader)  # noqa: S506 - a SafeLoader subclass
    assert config["substitutions"]["homeframe_url"] == "http://192.0.2.10:8080"
    assert config["substitutions"]["display_id"] == "kitchen-eink"
    assert config["esphome"]["name"] == "${name}"
    assert config["substitutions"]["name"] == "homeframe-kitchen-eink"
    image = config["online_image"][0]
    assert image["url"] == "${homeframe_url}/api/eink/device/${display_id}/image.png"
    assert (image["format"], image["type"]) == ("PNG", "BINARY")
    key = image["request_headers"]["X-Homeframe-Key"]
    assert key.tag == "!secret" and str(key) == "homeframe_eink_key_kitchen_eink"
    assert config["display"][0]["platform"] == "waveshare_epaper"
    assert config["display"][0]["model"] == "7.50inv2"
    assert config["display"][0]["update_interval"] == "never"
    assert config["deep_sleep"]["id"] == "deep_sleep_1"
    fetch = next(s for s in config["script"] if s["id"] == "fetch")
    get = next(step["http_request.get"] for step in fetch["then"] if "http_request.get" in step)
    assert get["url"].endswith("/api/eink/device/${display_id}/next")
    assert get["capture_response"] is True
    sleep = next(s for s in config["script"] if s["id"] == "sleep_now")
    # Not while it is awake for an update (maintenance_window sleeps when that ends).
    gated = sleep["then"][-1]["if"]
    assert "!id(maintenance)" in gated["condition"]["lambda"]
    enter = gated["then"][-1]["deep_sleep.enter"]
    assert enter["sleep_duration"].tag == "!lambda"
    assert "sleep_seconds" in enter["sleep_duration"]
    assert config["wifi"]["ssid"].tag == "!secret"


def test_the_reterminal_has_its_pins_and_battery_on_arduino_without_psram() -> None:
    config = yaml.load(config_yaml(display(), "http://homeframe.local:8080"), Loader=Loader)  # noqa: S506
    assert config["esp32"]["board"] == "esp32-s3-devkitc-1"
    # Arduino and no PSRAM block: what these units already run, so the first update can
    # go over Wi-Fi; a framework or PSRAM change there can need a USB cable.
    assert config["esp32"]["framework"]["type"] == "arduino"
    assert "psram" not in config
    assert config["spi"] == {"clk_pin": "GPIO7", "mosi_pin": "GPIO9"}
    panel = config["display"][0]
    assert (panel["cs_pin"], panel["dc_pin"]) == ("GPIO10", "GPIO11")
    assert panel["busy_pin"] == {"number": "GPIO13", "inverted": True}
    adc = next(s for s in config["sensor"] if s["platform"] == "adc")
    assert adc["pin"] == "GPIO1"
    assert config["output"][0]["pin"] == "GPIO21"
    assert config["deep_sleep"]["wakeup_pin"] == "GPIO4"
    headers = config["online_image"][0]["request_headers"]
    assert "X-Battery-Voltage" in headers


def test_the_waveshare_board_has_no_psram_or_battery() -> None:
    config = yaml.load(config_yaml(display("waveshare_75_esp32"), "http://homeframe.local:8080"),
                       Loader=Loader)  # noqa: S506
    assert "psram" not in config
    assert config["esp32"]["board"] == "esp32dev"
    assert "X-Battery-Voltage" not in config["online_image"][0]["request_headers"]
    assert config["online_image"][0]["buffer_size"] == 4096


def test_https_servers_skip_certificate_checks() -> None:
    config = yaml.load(config_yaml(display(), "https://homeframe.example:8443"), Loader=Loader)  # noqa: S506
    assert config["http_request"]["verify_ssl"] is False
    plain = yaml.load(config_yaml(display(), "http://homeframe.local:8080"), Loader=Loader)  # noqa: S506
    assert "verify_ssl" not in plain["http_request"]


def test_no_key_is_ever_in_the_config() -> None:
    text = config_yaml(display(), "http://homeframe.local:8080")
    assert "hfe_" not in text


@pytest.mark.parametrize(
    "bad",
    ["ftp://host", "http://", "http://host/path", "http://user:pw@host", "http://host?x=1",
     "javascript:alert(1)", "http://ho st"],
)
def test_server_addresses_are_checked(bad: str) -> None:
    with pytest.raises(ValueError):
        valid_server(bad)


def test_server_address_is_normalised() -> None:
    assert valid_server(" http://192.0.2.10:8080/ ") == "http://192.0.2.10:8080"


def test_names_are_esphome_safe() -> None:
    odd = EinkDisplay(id="hall_eink-2", name='The "hall"', protocol="esphome",
                      model="reterminal_e1001", width=800, height=480)
    assert device_name(odd) == "homeframe-hall-eink-2"
    assert secret_name(odd) == "homeframe_eink_key_hall_eink_2"
    config = yaml.load(config_yaml(odd, "http://h.local:8080"), Loader=Loader)  # noqa: S506
    assert config["substitutions"]["friendly_name"] == 'The "hall"'


def test_a_trmnl_model_has_no_esphome_config() -> None:
    trmnl = EinkDisplay(id="t", name="T", protocol="trmnl", model="trmnl_og", width=800,
                        height=480)
    with pytest.raises(ValueError):
        config_yaml(trmnl, "http://h.local:8080")


def test_a_device_can_always_be_updated_over_wifi() -> None:
    text = config_yaml(display(), "http://192.0.2.10:8080")
    config = yaml.load(text, Loader=Loader)  # noqa: S506 - the test's own SafeLoader subclass
    # An update in progress blocks sleep, and a wake that was not its own timer
    # (power on, a reflash, the button) stays up five minutes for one.
    on_begin = config["ota"][0]["on_begin"]["then"]
    assert {"deep_sleep.prevent": "deep_sleep_1"} in on_begin
    assert "esp_sleep_get_wakeup_cause() != ESP_SLEEP_WAKEUP_TIMER" in text
    scripts = {s["id"]: s for s in config["script"]}
    assert "maintenance_window" in scripts
    assert "!id(maintenance)" in text
