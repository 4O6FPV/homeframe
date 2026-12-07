"""Running, but can it be on the screen (onscreen.py, #189).

Each case is a made-up Pi under a scratch root: logind's session files, seatd's
socket, and the links systemd keeps for the boot target and the display
manager. The check reads; it never runs or writes."""

from __future__ import annotations

from pathlib import Path

from hadash_agent import adopt, onscreen

KIOSK_UID = 999


def session(root: Path, ident: str, **fields: str) -> None:
    path = root / "run/systemd/sessions"
    path.mkdir(parents=True, exist_ok=True)
    body = "# This is private data. Do not parse.\n" + "".join(
        f"{key}={value}\n" for key, value in fields.items()
    )
    (path / ident).write_text(body)


def desktop_session(root: Path, **over: str) -> None:
    session(root, "2", **{
        "UID": "1000", "USER": "sam", "ACTIVE": "1", "STATE": "active", "SEAT": "seat0",
        "TYPE": "wayland", "CLASS": "user", "SERVICE": "lightdm-autologin", **over,
    })


def console_login(root: Path) -> None:
    session(root, "1", UID="1000", USER="sam", SEAT="seat0", TYPE="tty", CLASS="user",
            STATE="active", VTNR="1", TTY="tty1")


def seatd(root: Path) -> None:
    (root / "run/systemd/sessions").mkdir(parents=True, exist_ok=True)
    (root / "run/seatd.sock").write_text("")


def boots_to(root: Path, target: str, manager: str = "") -> None:
    units = root / "etc/systemd/system"
    units.mkdir(parents=True, exist_ok=True)
    link = units / "default.target"
    link.unlink(missing_ok=True)
    link.symlink_to(f"/usr/lib/systemd/system/{target}")
    dm = units / "display-manager.service"
    dm.unlink(missing_ok=True)
    if manager:
        dm.symlink_to(f"/usr/lib/systemd/system/{manager}.service")


def why(root: Path, *, kiosk: bool = True) -> str | None:
    return onscreen.why_not(root, uid=KIOSK_UID, kiosk=kiosk)


def test_a_screen_only_pi_has_nothing_to_say(tmp_path: Path) -> None:
    seatd(tmp_path)
    boots_to(tmp_path, "multi-user.target")
    assert why(tmp_path) is None
    # A console login and an SSH session are not a desktop.
    console_login(tmp_path)
    session(tmp_path, "4", UID="1000", USER="sam", SEAT="", TYPE="tty", CLASS="user",
            STATE="active")
    assert why(tmp_path) is None


def test_a_machine_that_says_nothing_is_not_called_broken(tmp_path: Path) -> None:
    # No logind files at all (a container): not "seatd is missing".
    assert why(tmp_path) is None


def test_a_desktop_session_has_the_display(tmp_path: Path) -> None:
    """The Pi in #189: the desktop's session on seat0 beside a console login
    of the same person."""
    seatd(tmp_path)
    console_login(tmp_path)
    desktop_session(tmp_path)
    assert why(tmp_path) == "desktop-session:user"
    assert "desktop" in onscreen.explain("desktop-session:user")


def test_a_display_managers_login_screen_counts(tmp_path: Path) -> None:
    seatd(tmp_path)
    desktop_session(tmp_path, UID="110", USER="lightdm", CLASS="greeter", TYPE="x11")
    assert why(tmp_path) == "desktop-session:greeter"


def test_a_closing_session_does_not_count(tmp_path: Path) -> None:
    seatd(tmp_path)
    desktop_session(tmp_path, STATE="closing")
    assert why(tmp_path) is None


def test_seatd_not_running(tmp_path: Path) -> None:
    console_login(tmp_path)  # logind is there; seatd's socket is not
    assert why(tmp_path) == "seatd-not-running"
    assert "seatd" in onscreen.explain("seatd-not-running")
    seatd(tmp_path)
    assert why(tmp_path) is None


def test_a_desktop_set_to_start_at_boot(tmp_path: Path) -> None:
    """Nothing has the display now (the desktop was stopped by hand, say), and
    the next restart gives it back to the desktop."""
    seatd(tmp_path)
    boots_to(tmp_path, "graphical.target", "lightdm")
    assert why(tmp_path) == "desktop-at-boot"
    # Either half alone starts nothing: Raspberry Pi OS set to boot to the
    # console keeps lightdm enabled; a Debian with no desktop names the
    # graphical target.
    boots_to(tmp_path, "multi-user.target", "lightdm")
    assert why(tmp_path) is None
    boots_to(tmp_path, "graphical.target")
    assert why(tmp_path) is None


def test_the_boot_target_falls_back_to_the_systems_own(tmp_path: Path) -> None:
    seatd(tmp_path)
    boots_to(tmp_path, "graphical.target", "lightdm")
    (tmp_path / "etc/systemd/system/default.target").unlink()
    assert not onscreen.desktop_at_boot(tmp_path)
    lib = tmp_path / "usr/lib/systemd/system"
    lib.mkdir(parents=True)
    (lib / "default.target").symlink_to("graphical.target")
    assert onscreen.desktop_at_boot(tmp_path)


def test_beside_a_desktop_only_somebody_elses_session_counts(tmp_path: Path) -> None:
    """Installed with --desktop-user the agent runs as the desktop's user: no
    seatd, a graphical boot and its own session are all as they should be."""
    boots_to(tmp_path, "graphical.target", "lightdm")
    desktop_session(tmp_path, UID=str(KIOSK_UID))
    assert why(tmp_path, kiosk=False) is None
    desktop_session(tmp_path, UID="1001")
    assert why(tmp_path, kiosk=False) == "desktop-session:user"


def test_a_ribbon_display_is_an_ordinary_display(tmp_path: Path) -> None:
    """DSI-1 connected and both HDMI ports empty is a Pi with a ribbon panel:
    which display the picture goes to is not this check's business."""
    seatd(tmp_path)
    for name, status in (("DSI-1", "connected"), ("HDMI-A-1", "disconnected"),
                         ("HDMI-A-2", "disconnected")):
        path = tmp_path / "sys/class/drm" / f"card1-{name}"
        path.mkdir(parents=True)
        (path / "status").write_text(status + "\n")
        (path / "enabled").write_text("enabled\n" if name == "DSI-1" else "disabled\n")
    assert why(tmp_path) is None
    assert [c.name for c in onscreen.connectors(tmp_path) if c.status == "connected"] == ["DSI-1"]


def test_every_reason_fits_the_report_and_has_plain_words() -> None:
    for kind in (onscreen.DESKTOP_SESSION, onscreen.NO_SEATD, onscreen.DESKTOP_AT_BOOT):
        assert len(kind) <= 48
        assert onscreen.explain(kind) and onscreen.explain(kind) != kind
    assert onscreen.explain(None) == ""


# --- the agent's loop: cheap, and one line ------------------------------------


class Lines:
    def __init__(self) -> None:
        self.seen: list[tuple[str, dict]] = []

    def warning(self, event, **fields):
        self.seen.append((event, fields))

    info = debug = warning


def test_a_reason_is_said_once_it_holds_and_logged_once(tmp_path: Path, monkeypatch) -> None:
    lines = Lines()
    monkeypatch.setattr(onscreen, "log", lines)
    now = {"t": 0.0}
    watch = onscreen.Watch(root=tmp_path, every=30, monotonic=lambda: now["t"],
                           uid=KIOSK_UID, kiosk=True)
    console_login(tmp_path)
    # Once is seatd a moment from starting at boot.
    assert watch.check() is None
    now["t"] = 10
    assert watch.check() is None, "not read again inside the interval"
    now["t"] = 31
    assert watch.check() == "seatd-not-running"
    for tick in range(5):
        now["t"] = 62 + tick * 31
        assert watch.check() == "seatd-not-running"
    assert [event for event, _ in lines.seen] == ["screen_not_shown"]
    assert lines.seen[0][1]["reason"] == "seatd-not-running" and lines.seen[0][1]["hint"]


def test_it_clears_when_the_cause_goes(tmp_path: Path, monkeypatch) -> None:
    lines = Lines()
    monkeypatch.setattr(onscreen, "log", lines)
    now = {"t": 0.0}
    watch = onscreen.Watch(root=tmp_path, every=30, monotonic=lambda: now["t"],
                           uid=KIOSK_UID, kiosk=True)
    seatd(tmp_path)
    desktop_session(tmp_path)
    watch.check()
    now["t"] = 31
    assert watch.check() == "desktop-session:user"
    (tmp_path / "run/systemd/sessions/2").unlink()
    now["t"] = 62
    assert watch.check() is None
    assert [event for event, _ in lines.seen] == ["screen_not_shown", "screen_shown_again"]


def test_a_check_that_fails_never_costs_the_loop(tmp_path: Path, monkeypatch) -> None:
    def broken(*_a, **_k):
        raise RuntimeError("logind's files went away")

    monkeypatch.setattr(onscreen, "why_not", broken)
    watch = onscreen.Watch(root=tmp_path, every=0, uid=KIOSK_UID, kiosk=True)
    assert watch.check() is None and watch.check() is None


# --- pairing: the browser taking the code is not the code on the glass --------


class PairServer:
    def __init__(self, waits):
        self.calls = []
        self.waits = list(waits)

    def __call__(self, url, body, timeout):
        self.calls.append((url.rsplit("/", 1)[-1], body))
        if url.endswith("/start"):
            return {"pair_id": "p1", "secret": "s", "code": "K7P-4QX", "expires_in": 600}
        return self.waits.pop(0) if self.waits else {"status": "waiting"}


class NoAds:
    def start(self, name, model):
        pass

    def stop(self):
        pass


def test_the_server_hears_the_code_is_not_on_the_screen_and_why() -> None:
    reasons = iter([None, "desktop-session:user", "desktop-session:user", None])
    said: list[str] = []
    server = PairServer(
        [{"status": "waiting"}] * 3 + [{"status": "paired", "token": "t", "panel_id": "hall"}]
    )
    delivered = adopt.Adoption(
        "http://homeframe.local:8080",
        show=lambda _url: True,
        notify=said.append,
        post=server,
        advertiser=NoAds(),
        sleep=lambda _s: None,
        name="Raspberry Pi 4",
        not_on_screen=lambda: next(reasons),
    ).run()
    assert delivered and delivered["device_token"] == "t"
    waits = [body for name, body in server.calls if name == "wait"]
    assert [w["shown"] for w in waits] == [True, False, False, True]
    assert [w.get("why_not") for w in waits] == [
        None, "desktop-session:user", "desktop-session:user", None,
    ]
    status = [line for line in said if line.startswith("STATUS=The pairing code is not")]
    assert len(status) == 1 and "desktop" in status[0]


def test_a_check_that_raises_does_not_stop_the_pairing() -> None:
    def broken():
        raise OSError("no /run")

    server = PairServer([{"status": "paired", "token": "t"}])
    delivered = adopt.Adoption(
        "http://homeframe.local:8080", show=lambda _url: True, notify=lambda _s: None,
        post=server, advertiser=NoAds(), sleep=lambda _s: None, name="Raspberry Pi 4",
        not_on_screen=broken,
    ).run()
    assert delivered
    assert server.calls[1][1]["shown"] is True
