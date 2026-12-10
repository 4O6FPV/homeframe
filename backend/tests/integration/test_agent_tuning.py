"""The agent is told how hard to work, rather than configured on the device.

How often a panel reports and how loudly it logs are facts about the household's
tolerance, not about the board — but they lived in /etc/hadash-agent.toml, so
changing them meant editing three machines. Same for the browser flags. See
ENDPOINT-CONTRACT.md.
"""

from __future__ import annotations

import pytest

from tests.conftest import AdminClient
from tests.doubles.boards import window_board


def board(dashboard_id: str, profile_id: str) -> dict:
    return window_board(dashboard_id, profile_id=profile_id)


def provision(client: AdminClient, panel_id: str, profile_id: str, **extra) -> str:
    client.put(f"/api/dashboards/{panel_id}", json=board(panel_id, profile_id))
    client.post(f"/api/dashboards/{panel_id}/publish")
    created = client.post(
        "/api/panels", json={"id": panel_id, "name": panel_id, "dashboard_id": panel_id, **extra}
    )
    assert created.status_code == 201, created.text
    return created.json()["token"]


def config_for(client: AdminClient, token: str) -> dict:
    response = client.raw.get("/api/agent/config", headers={"X-Panel-Token": token})
    assert response.status_code == 200, response.text
    return response.json()


def test_a_low_tier_board_is_told_to_work_less(admin_client: AdminClient) -> None:
    token = provision(admin_client, "desk", "desk-7in-1080p", performance_tier="low")

    tuning = config_for(admin_client, token)["tuning"]

    assert tuning["tier"] == "low"
    assert tuning["poll_seconds"] == 60
    # INFO, not WARNING: at WARNING the desk's journal carried no screen_target
    # lines at all, so its first outage could not be reconstructed. Working
    # less is the poll interval and the browser flags, never the evidence.
    assert tuning["log_level"] == "INFO"


def test_it_carries_the_browser_flags_for_that_rung(admin_client: AdminClient) -> None:
    """The flags a launcher needs, so nobody edits a launcher."""
    token = provision(admin_client, "desk", "desk-7in-1080p", performance_tier="low")

    flags = config_for(admin_client, token)["tuning"]["browser_flags"]

    assert "--kiosk" in flags
    # Measured: the Pi 3's GPU path is slower than its CPU path for this content.
    assert "--disable-gpu" in flags


def test_a_capable_board_is_not_held_back(admin_client: AdminClient) -> None:
    token = provision(admin_client, "wall", "pi-15in-1080p", performance_tier="high")

    tuning = config_for(admin_client, token)["tuning"]

    assert tuning["tier"] == "high"
    assert tuning["poll_seconds"] == 30
    assert "--disable-gpu" not in tuning["browser_flags"]


def test_the_panels_own_tier_beats_the_profiles(admin_client: AdminClient) -> None:
    """A profile describes a screen; a tier describes the machine driving it. The
    desk is a tablet-shaped profile on a Pi 3, and the probe's answer must win."""
    token = provision(admin_client, "desk", "pi-15in-1080p", performance_tier="low")

    assert config_for(admin_client, token)["tuning"]["tier"] == "low"


def test_auto_falls_back_to_the_profile(admin_client: AdminClient) -> None:
    """`auto` means nobody has probed this board, so the screen's own class is the
    best guess available."""
    token = provision(admin_client, "wall", "pi-15in-1080p")

    assert config_for(admin_client, token)["tuning"]["tier"] in {"high", "standard"}


def test_the_kiosk_path_lets_the_server_decide(admin_client: AdminClient) -> None:
    """An agent relaunching a browser asks where to go, rather than replaying a
    path baked in at provision time — which is what makes a reassignment survive a
    reboot."""
    token = provision(admin_client, "desk", "desk-7in-1080p")

    config = config_for(admin_client, token)

    assert config["kiosk_path"] == "/panel"
    # And the old key still points somewhere valid, for an agent that predates it.
    assert config["dashboard_path"] == "/dashboards/desk"


@pytest.mark.adversarial
def test_a_panel_with_no_dashboard_still_gets_its_tuning(
    admin_client: AdminClient,
) -> None:
    """A board nobody has assigned yet is mid-setup, not broken. It still needs to
    know how often to report, or it cannot tell the server it exists."""
    created = admin_client.post("/api/panels", json={"id": "spare", "name": "Spare"})
    token = created.json()["token"]

    tuning = config_for(admin_client, token)["tuning"]

    assert tuning["poll_seconds"] > 0
    assert tuning["browser_flags"]


def test_the_heartbeat_reply_carries_the_same_tuning(admin_client: AdminClient) -> None:
    """Config is fetched at the agent's start; the heartbeat comes every minute.
    A flag change rode only the first, so it waited for the panel's next reboot."""
    token = provision(admin_client, "desk", "desk-7in-1080p", performance_tier="low")
    reply = admin_client.raw.post("/api/agent/report", json={}, headers={"X-Panel-Token": token})
    assert reply.status_code == 200, reply.text
    assert reply.json()["tuning"] == config_for(admin_client, token)["tuning"]


# --- a mini PC: hardware video flags, and the top tier it has to earn (#234) --

PC = {
    "model": "BOSGAME E5",
    "arch": "x86_64",
    "cpu": "AMD Ryzen 3 5300U with Radeon Graphics",
    "gpu": "amdgpu",
    "memory_mb": 15400,
}
MEASURED = {
    "cpu_cores": 8,
    "gpu_compositing": "enabled",
    "video_decode": "enabled",
    "video_decode_profiles": ["h264", "hevc", "vp9"],
}


def report(client: AdminClient, token: str, hardware: dict) -> dict:
    reply = client.raw.post(
        "/api/agent/report",
        json={"agent_version": "0.6.5", "hardware": hardware},
        headers={"X-Panel-Token": token},
    )
    assert reply.status_code == 200, reply.text
    return reply.json()["tuning"]


def features(tuning: dict) -> list[str]:
    enable = [f for f in tuning["browser_flags"] if f.startswith("--enable-features=")]
    assert len(enable) == 1
    return enable[0].split("=", 1)[1].split(",")


def test_a_pc_is_full_until_its_browser_measures_hardware_video(
    admin_client: AdminClient,
) -> None:
    token = provision(admin_client, "kitchen", "pi-15in-1080p")

    tuning = report(admin_client, token, PC)
    assert tuning["tier"] == "high"
    # The flags that turn the decoder on are served already, or it could
    # never measure as on.
    assert "AcceleratedVideoDecodeLinuxGL" in features(tuning)

    tuning = report(admin_client, token, {**PC, **MEASURED})
    assert tuning["tier"] == "max"
    assert "AcceleratedVideoDecodeLinuxGL" in features(tuning)
    assert config_for(admin_client, token)["tuning"] == tuning


def test_a_pinned_tier_holds_on_a_pc_that_would_earn_more(admin_client: AdminClient) -> None:
    token = provision(admin_client, "kitchen", "pi-15in-1080p", performance_tier="standard")

    tuning = report(admin_client, token, {**PC, **MEASURED})

    assert tuning["tier"] == "standard"
    assert "VaapiIgnoreDriverChecks" in features(tuning)  # still a PC's flags


def test_the_admin_can_pin_the_top_tier(admin_client: AdminClient) -> None:
    token = provision(admin_client, "kitchen", "pi-15in-1080p", performance_tier="max")

    assert config_for(admin_client, token)["tuning"]["tier"] == "max"


def test_a_pi_never_gets_a_pcs_flags(admin_client: AdminClient) -> None:
    token = provision(admin_client, "wall", "pi-15in-1080p")
    pi = {"model": "Raspberry Pi 5 Model B Rev 1.0", "arch": "aarch64", "gpu": "v3d,vc4",
          "memory_mb": 8000, **MEASURED}

    tuning = report(admin_client, token, pi)

    assert tuning["tier"] == "high"
    assert features(tuning) == ["VaapiVideoDecoder"]


# --- the hardware named on the config request itself (#251) ------------------

PI_5 = {"model": "Raspberry Pi 5 Model B Rev 1.0", "arch": "aarch64", "memory_mb": 8062}
PI_3 = {"model": "Raspberry Pi 3 Model B Plus Rev 1.3", "arch": "aarch64", "memory_mb": 906}


def config_saying(client: AdminClient, token: str, said: object) -> dict:
    import json

    raw = said if isinstance(said, str) else json.dumps(said)
    response = client.raw.get(
        "/api/agent/config", headers={"X-Panel-Token": token, "X-Agent-Hardware": raw}
    )
    assert response.status_code == 200, response.text
    return response.json()["tuning"]


@pytest.mark.parametrize("pi", [PI_3, PI_5])
def test_a_screen_that_names_its_hardware_gets_its_flags_at_once(
    admin_client: AdminClient, pi: dict
) -> None:
    """A screen just paired has reported nothing: its first config was tuned
    for the board's profile, its first report named the machine, and the
    browser restarted a second time for the new flags. Said with the request,
    the first flags are the ones the report is answered with."""
    token = provision(admin_client, "wall", "pi-15in-1080p")

    first = config_saying(admin_client, token, pi)

    assert first == report(admin_client, token, pi)
    assert first == config_for(admin_client, token)["tuning"]


def test_the_two_pis_are_told_apart_by_what_they_say(admin_client: AdminClient) -> None:
    """Else the test above would pass with the header ignored."""
    token = provision(admin_client, "wall", "pi-15in-1080p")

    assert (
        config_saying(admin_client, token, PI_3)["browser_flags"]
        != config_saying(admin_client, token, PI_5)["browser_flags"]
    )


def test_an_agent_that_says_nothing_is_served_as_before(admin_client: AdminClient) -> None:
    """An older agent sends no header: the profile's tier until its report."""
    token = provision(admin_client, "wall", "pi-15in-1080p")
    before = config_for(admin_client, token)["tuning"]

    assert report(admin_client, token, PI_3) != before
    assert config_for(admin_client, token)["tuning"]["tier"] == "low"


def test_a_tier_set_by_hand_is_not_moved_by_what_is_said(admin_client: AdminClient) -> None:
    token = provision(admin_client, "wall", "pi-15in-1080p", performance_tier="high")

    assert config_saying(admin_client, token, PI_3)["tier"] == "high"


def test_what_is_said_fills_in_and_does_not_erase_the_record(admin_client: AdminClient) -> None:
    """A PC's measured facts come from its running browser, so a config asked
    before the browser is up names none: the record's are kept."""
    token = provision(admin_client, "wall", "pi-15in-1080p")
    assert report(admin_client, token, {**PC, **MEASURED})["tier"] == "max"

    assert config_saying(admin_client, token, {**PC, "cpu_cores": 8})["tier"] == "max"


@pytest.mark.adversarial
@pytest.mark.parametrize(
    "said",
    [
        "not json",
        "[1, 2]",
        '"a string"',
        '{"model": 5}',
        '{"memory_mb": -1}',
        '{"model": "' + "x" * 4000 + '"}',
        '{"unknown": {"deep": true}}',
    ],
)
def test_a_header_that_cannot_be_read_is_as_if_nothing_was_said(
    admin_client: AdminClient, said: str
) -> None:
    token = provision(admin_client, "wall", "pi-15in-1080p")

    assert config_saying(admin_client, token, said) == config_for(admin_client, token)["tuning"]
