"""The Fully Kiosk REST client against a fake tablet — the pinned command set.

Every command the driver relies on is exercised over real HTTP against
`tests/doubles/mock_fully.py`, asserting the *command name on the wire* and the
device state it mutates. The names are the contract with a real tablet, so a
rename in the client must fail here rather than silently talk past the device.

The other half of this file is the password. Fully's API puts it in every URL,
which makes "never log the password" a property of error handling, not of
logging discipline — an httpx exception interpolated into a message would carry
the URL and the password with it.
"""

from __future__ import annotations

import pytest

from homeframe.fully.client import (
    FullyClient,
    FullyError,
    app_in_foreground,
    app_version,
    battery_level,
    fully_to_percent,
    is_plugged_in,
    normalize_host,
    page_matches,
    percent_to_fully,
    screen_is_on,
)
from tests.doubles.mock_fully import DEFAULT_PASSWORD, MockFully, mock_fully

PASSWORD = DEFAULT_PASSWORD


@pytest.fixture
def device():
    with mock_fully() as server:
        yield server


def client_for(device: MockFully, password: str = PASSWORD) -> FullyClient:
    return FullyClient(device.host, password, timeout=2.0)


# --- the pinned commands, name by name -------------------------------------


async def test_device_info_is_getDeviceInfo(device) -> None:
    info = await client_for(device).device_info()
    assert device.commands == ["getDeviceInfo"]
    assert info["deviceName"] == "Lenovo Tab M10"
    assert info["appVersionName"] == "1.57.2"


async def test_screen_power_commands(device) -> None:
    client = client_for(device)
    await client.screen_off()
    assert device.state.screen_on is False
    await client.screen_on()
    assert device.state.screen_on is True
    assert device.commands == ["screenOff", "screenOn"]


async def test_brightness_is_the_screenBrightness_setting_in_fully_units(device) -> None:
    """Brightness is `setStringSetting key=screenBrightness`, not a command of
    its own — the shape python-fullykiosk uses against real tablets."""
    client = client_for(device)
    await client.set_screen_brightness(51)
    assert device.state.brightness == 51
    await client.set_screen_brightness(9000)
    assert device.state.brightness == 255
    await client.set_screen_brightness(-4)
    assert device.state.brightness == 0
    assert device.commands == ["setStringSetting"] * 3
    assert device.requests[0][1] == {"key": "screenBrightness", "value": "51"}


async def test_start_url_is_a_setting_then_a_load(device) -> None:
    """`setStringSetting startURL` persists across an app restart; `loadUrl`
    alone would be the boot-URL mistake ENDPOINT-CONTRACT.md exists to stop."""
    client = client_for(device)
    await client.set_start_url("http://server/panel?token=abc")
    await client.load_start_url()
    assert device.state.start_url == "http://server/panel?token=abc"
    assert device.state.current_page == "http://server/panel?token=abc"
    assert device.commands == ["setStringSetting", "loadStartUrl"]
    assert device.requests[0][1] == {
        "key": "startURL",
        "value": "http://server/panel?token=abc",
    }


async def test_load_url_navigates_now(device) -> None:
    await client_for(device).load_url("http://server/panel")
    assert device.state.current_page == "http://server/panel"
    assert device.commands == ["loadUrl"]


async def test_screensaver_commands(device) -> None:
    client = client_for(device)
    await client.screensaver_start()
    assert device.state.screensaver_on is True
    await client.screensaver_stop()
    assert device.state.screensaver_on is False
    assert device.commands == ["startScreensaver", "stopScreensaver"]


async def test_restart_and_foreground(device) -> None:
    client = client_for(device)
    device.state.app_in_foreground = False
    await client.to_foreground()
    assert device.state.app_in_foreground is True
    await client.restart_app()
    assert device.state.restarts == 1
    assert device.commands == ["toForeground", "restartApp"]


# --- honest errors ----------------------------------------------------------


async def test_wrong_password_is_an_error_despite_the_200(device) -> None:
    """Fully answers a wrong password with HTTP 200 and a JSON error body.
    A client that only checked status codes would call that success."""
    with pytest.raises(FullyError, match="refused the command"):
        await client_for(device, password="wrong").device_info()


async def test_html_answer_means_remote_admin_is_off(device) -> None:
    device.respond_html = True
    with pytest.raises(FullyError, match="remote admin"):
        await client_for(device).device_info()


async def test_http_500_is_an_error(device) -> None:
    device.respond_500 = True
    with pytest.raises(FullyError, match="HTTP 500"):
        await client_for(device).device_info()


async def test_unreachable_device_is_an_error_not_a_hang() -> None:
    with pytest.raises(FullyError, match="Could not reach"):
        await FullyClient("127.0.0.1:1", "pw", timeout=1.0).device_info()


async def test_test_summarises_a_healthy_device(device) -> None:
    result = await client_for(device).test()
    assert result["ok"] is True
    assert result["device_name"] == "Lenovo Tab M10"
    assert result["app_version"] == "1.57.2"
    assert result["screen_on"] is True


async def test_test_never_raises(device) -> None:
    result = await client_for(device, password="wrong").test()
    assert result["ok"] is False
    assert "refused" in result["error"]


# --- the password stays out of every failure --------------------------------


@pytest.mark.adversarial
async def test_no_error_path_carries_the_password(device) -> None:
    """The password rides in every request URL, so any error that echoes the
    URL leaks it. Walk every failure shape and check the message and the
    exception chain — `from None` is what keeps a stack-trace renderer from
    resurrecting the httpx exception that knows the URL."""
    secret = "super-secret-pw"

    # Connection refused: the httpx layer knows the full URL here.
    with pytest.raises(FullyError) as refused:
        await FullyClient("127.0.0.1:1", secret, timeout=1.0).device_info()
    assert secret not in str(refused.value)
    assert refused.value.__cause__ is None  # chain broken on purpose

    # Wrong password: the device names the failure, not the credential.
    with pytest.raises(FullyError) as login:
        await client_for(device, password=secret).device_info()
    assert secret not in str(login.value)

    # Non-JSON body.
    device.respond_html = True
    with pytest.raises(FullyError) as html:
        await client_for(device, password=secret).device_info()
    assert secret not in str(html.value)
    assert html.value.__cause__ is None

    # And repr, which is what a debugger or a log formatter would print.
    assert secret not in repr(FullyClient(device.host, secret))


# --- small conversions ------------------------------------------------------


def test_normalize_host_defaults_scheme_and_port() -> None:
    assert normalize_host("192.0.2.40") == "http://192.0.2.40:2323"
    assert normalize_host("192.0.2.40:9999") == "http://192.0.2.40:9999"
    assert normalize_host("http://tablet.lan:2323/") == "http://tablet.lan:2323"
    assert normalize_host("https://[fd00::40]") == "https://[fd00::40]:2323"


@pytest.mark.parametrize(
    "host",
    [
        "file:///etc/passwd",
        "gopher://tablet.lan",
        "http://tablet.lan/admin",
        "http://tablet.lan:2323/?cmd=x",
        "http://user:pw@tablet.lan",
        "tablet.lan#frag",
        "http://:2323",
        "http://tablet.lan:99999",
        "http://a b",
    ],
)
def test_normalize_host_takes_only_a_scheme_host_and_port(host: str) -> None:
    # The address names a device; every request is its base plus `/?cmd=`, so
    # a path, a query, credentials or another scheme can never ride along.
    with pytest.raises(FullyError):
        normalize_host(host)


def test_brightness_conversions_round_trip_sensibly() -> None:
    assert percent_to_fully(100) == 255
    assert percent_to_fully(1) == 3
    # A nonzero percent never becomes fully dark.
    assert percent_to_fully(0) >= 1
    assert fully_to_percent(255) == 100
    assert fully_to_percent(51) == 20
    assert fully_to_percent("not a number") is None
    assert fully_to_percent(None) is None


# --- reading a device report ------------------------------------------------
#
# These are the tablet's health rungs, and every one of them has three answers.
# The middle one is the point: a device that did not say is not a device that
# said no, and the admin once reported a working tablet as broken because those
# two were the same value.


def test_a_field_the_device_did_not_send_is_unknown_not_false() -> None:
    assert screen_is_on({}) is None
    assert battery_level({}) is None
    assert is_plugged_in({}) is None
    # Both spellings, because Fully has used both across versions.
    assert screen_is_on({"isScreenOn": True}) is True
    assert screen_is_on({"screenOn": False}) is False
    assert is_plugged_in({"isPlugged": True}) is True


def test_the_version_survives_the_161_rename() -> None:
    """1.61-beta renamed `appVersionName` to `version`. Reading only the old
    spelling left the galaxy tablet's app_version null forever — a device that
    never identified itself, permanently, while answering every poll."""
    assert app_version({"appVersionName": "1.57.2"}) == "1.57.2"
    assert app_version({"version": "1.61-beta"}) == "1.61-beta"
    assert app_version({}) is None


def test_foreground_is_read_from_either_spelling() -> None:
    """1.57 answers `appInForeground`, a boolean; 1.61-beta answers
    `foreground`, a package-name string. An unknown can never trip the
    to-foreground nudge, so a reader that only knew the boolean left a wandered
    tablet wherever it wandered to."""
    assert app_in_foreground({"appInForeground": True}) is True
    assert app_in_foreground({"appInForeground": False}) is False
    assert app_in_foreground({"foreground": "de.ozerov.fully"}) is True
    # The paid build's package is a suffix on the same name.
    assert app_in_foreground({"foreground": "de.ozerov.fully.plus"}) is True
    assert app_in_foreground({"foreground": "com.netflix.ninja"}) is False
    # An empty string is Fully declining to say, which is not "another app".
    assert app_in_foreground({"foreground": ""}) is None
    assert app_in_foreground({}) is None


def test_a_nonsense_battery_reading_is_unknown_rather_than_zero() -> None:
    # "0%" is a claim about a tablet that is about to die. Nothing said it.
    assert battery_level({"batteryLevel": "not a number"}) is None
    assert battery_level({"batteryLevel": None}) is None
    assert battery_level({"batteryLevel": 68}) == 68
    assert battery_level({"batteryLevel": 999}) == 100


def test_an_empty_current_page_is_unknown_not_the_wrong_page() -> None:
    """The reading that made a healthy tablet look broken: a real device
    returned an empty `currentPage` with its start URL perfectly correct."""
    url = "http://192.0.2.71:8080/panel?token=abc"
    assert page_matches({"currentPage": "", "appInForeground": True}, url) is None
    assert page_matches({"appInForeground": True}, url) is None
    # And with nothing to compare against, there is nothing to conclude.
    assert page_matches({"currentPage": url}, None) is None


def test_the_page_is_matched_by_identity_not_by_token() -> None:
    """Both URLs carry the panel's device token. Comparing them whole would
    report the wrong page for every rotation, and for every client-side route
    the runtime navigates to."""
    url = "http://192.0.2.71:8080/panel?token=abc"
    assert page_matches({"currentPage": url}, url) is True
    assert page_matches({"currentPage": "http://192.0.2.71:8080/panel?token=xyz"}, url) is True
    assert page_matches({"currentPage": "http://192.0.2.71:8080/panel/#/kitchen"}, url) is True
    assert page_matches({"currentPage": "http://192.0.2.71:8080/other"}, url) is False


def test_fully_in_the_background_is_a_wrong_page_whatever_it_holds() -> None:
    url = "http://192.0.2.71:8080/panel?token=abc"
    assert page_matches({"currentPage": url, "appInForeground": False}, url) is False
    assert page_matches({"currentPage": "", "appInForeground": False}, url) is False


def test_the_page_is_read_under_its_161_name_too() -> None:
    """1.61-beta stopped sending `currentPage` and reports `currentPageUrl`
    and a `foreground` package string instead; a reader that only knew the old
    names called every healthy 1.61 page unknowable and `page_ok` sat null
    forever on the galaxy tablet."""
    url = "http://192.0.2.71:8080/panel?token=abc"
    assert page_matches({"currentPageUrl": url, "foreground": "de.ozerov.fully"}, url) is True
    assert page_matches(
        {"currentPageUrl": "http://192.0.2.71:8080/other", "foreground": "de.ozerov.fully"},
        url,
    ) is False
    # Another app in front is a wrong page whatever the browser holds — the
    # same claim as the boolean spelling makes.
    assert page_matches({"currentPageUrl": url, "foreground": "com.netflix.ninja"}, url) is False


async def test_boolean_settings_use_the_boolean_command(device) -> None:
    """Live Fully refused motionDetection through setStringSetting ("Wrong/
    protected value dismissed") — booleans have their own command."""
    await client_for(device).set_boolean_setting("motionDetection", True)
    assert device.commands == ["setBooleanSetting"]


def test_a_panel_resolved_from_slash_panel_is_the_right_page() -> None:
    """The Living Room tablet wore "Wrong page" permanently while showing
    exactly the right board: its start URL is `/panel?token=…`, which the
    server itself resolves to `/dashboards/livingroom`. The bridge's wander
    check already knew this ("navigates within itself"); the health verdict
    compared paths and disagreed with its own doctrine."""
    url = "http://192.0.2.71:8080/panel?token=abc"
    assert page_matches(
        {"currentPageUrl": "http://192.0.2.71:8080/dashboards/livingroom"}, url
    ) is True
    # The context engine moves panels between boards on purpose.
    assert page_matches(
        {"currentPageUrl": "http://192.0.2.71:8080/dashboards/gallery"}, url
    ) is True
    # A revoked token lands the tablet on /login, and that IS broken.
    assert page_matches(
        {"currentPageUrl": "http://192.0.2.71:8080/login?next=/panel"}, url
    ) is False
    # Same faces on a different server are somebody else's pages.
    assert page_matches(
        {"currentPageUrl": "http://192.0.2.99:9999/dashboards/livingroom"}, url
    ) is False
