"""Why a tablet's camera is not in a call, as the admin is told (#242).

Pinned (panels/tablet_camera.py `call_camera`):

- an app that says it can is `ready`; one that says the tablet has no front
  camera is `no_camera`;
- an app older than the first that can says nothing, and is `app_too_old`;
- nothing is claimed from no report or a version that cannot be read;
- the security stream waiting for a call is said apart from a fault;
- only a tablet, iPhone or iPad with the app has the answer at all; the
  iPhone and iPad app's version is not the tablet's, so it never reads as
  too old.
"""

from __future__ import annotations

from homeframe.models.panel import AndroidHealth, Panel, PanelHealth
from homeframe.panels.tablet_camera import call_camera


def tablet(version: str | None, **android) -> Panel:
    return Panel(
        id="hall", name="Hall tablet", intercom_camera=True,
        health=PanelHealth(agent_version=version),
        android=AndroidHealth(platform="android", **android),
    )


def test_an_app_that_said_it_can_is_ready() -> None:
    said = call_camera(tablet("0.24.0", intercom_camera=True))
    assert said == {"state": "ready", "needs": "0.24.0", "paused_stream": False}


def test_a_tablet_with_no_front_camera_says_so() -> None:
    assert call_camera(tablet("0.24.1", intercom_camera=False))["state"] == "no_camera"


def test_an_older_app_is_too_old_and_names_the_one_needed() -> None:
    for version in ("0.23.3", "0.9.0", "0.23"):
        said = call_camera(tablet(version))
        assert (said["state"], said["needs"]) == ("app_too_old", "0.24.0"), version


def test_nothing_is_claimed_without_a_readable_version_or_a_report() -> None:
    # A new enough app that has not said yet, a version with words in it, none at all.
    for version in ("0.24.0", "0.25.1", "dev", "", None):
        assert call_camera(tablet(version))["state"] == "unknown", version


def test_the_apps_word_wins_over_its_version() -> None:
    # A build numbered oddly that says it can is believed.
    assert call_camera(tablet("0.1.0", intercom_camera=True))["state"] == "ready"


def test_a_stream_waiting_for_a_call_is_said_apart_from_a_fault() -> None:
    paused = tablet("0.24.0", intercom_camera=True, camera_streaming=False,
                    camera_error="paused for a call")
    assert call_camera(paused)["paused_stream"] is True
    hot = tablet("0.24.0", intercom_camera=True, camera_streaming=False, camera_error="too hot")
    assert call_camera(hot)["paused_stream"] is False


def test_only_a_tablet_with_the_app_has_an_answer() -> None:
    wall = Panel(id="kitchen", name="Kitchen")
    assert call_camera(wall) is None
    assert wall.public()["call_camera"] is None
    assert tablet("0.23.3").public()["call_camera"]["state"] == "app_too_old"


def test_an_iphone_or_ipad_says_for_itself() -> None:
    def ios(**said) -> Panel:
        return Panel(id="den", name="Den iPad", intercom_camera=True,
                     health=PanelHealth(agent_version="0.3.0"),
                     android=AndroidHealth(platform="ios", **said))

    assert call_camera(ios(intercom_camera=True))["state"] == "ready"
    assert call_camera(ios(intercom_camera=False))["state"] == "no_camera"
    # An app from before the camera in calls says nothing: not "too old".
    assert call_camera(ios())["state"] == "unknown"
