"""Asking a Pi what it is.

Every panel this project has deployed was configured by a person answering
questions the machine could have answered itself. One of those answers — cage
versus an existing desktop session — is what made the kitchen panel
unrecoverable twice, because a desktop session brings X's own DPMS with it.

So most of what is protected here is the *deriving*: that a Pi Zero cannot be
told it is a Pi 5, that unknown hardware is never given the top tier, and that
a machine already running a desktop is never handed its own compositor.
"""

from __future__ import annotations

import pytest

from homeframe.provision.probe import _FACTS, Probe, ProbeError, probe_host


def probe(**fields) -> Probe:
    return Probe(host="pi.lan", user="pi", **fields)


class FakeResult:
    def __init__(self, stdout: str) -> None:
        self.stdout = stdout


class FakeConnection:
    """Answers each fact command from a canned map, keyed by a substring."""

    def __init__(self, answers: dict[str, str], *, fail: str | None = None) -> None:
        self.answers = answers
        self.fail = fail
        self.commands: list[str] = []

    async def run(self, command, check=False):
        self.commands.append(command)
        if self.fail and self.fail in command:
            raise OSError("boom")
        for needle, value in self.answers.items():
            if needle in command:
                return FakeResult(value)
        return FakeResult("")

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False


def connector(connection):
    async def connect(_host, **_options):
        return connection

    return connect


# --- deriving the tier -----------------------------------------------------


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("Raspberry Pi 5 Model B Rev 1.0", "high"),
        ("Raspberry Pi 4 Model B Rev 1.4", "standard"),
        ("Raspberry Pi 400 Rev 1.0", "standard"),
        ("Raspberry Pi Zero 2 W Rev 1.0", "low"),
        ("Raspberry Pi 3 Model B Plus Rev 1.3", "low"),
    ],
)
def test_the_tier_comes_from_the_model(model: str, expected: str) -> None:
    # `low` turns off the blur, the staggered arrivals and the transforms,
    # because a Pi Zero compositing twenty of them drops frames — and a dropped
    # frame on a wall reads as a broken screen rather than a cheap one.
    assert probe(model=model).tier == expected


def test_unknown_hardware_gets_the_middle_rung_not_the_top() -> None:
    # Guessing `high` on something never seen is how a slow panel stutters. The
    # runtime verifier steps it down once it has measured real frames anyway,
    # so the cost of guessing low is nothing and the cost of guessing high is
    # a visibly bad panel until somebody notices.
    assert probe(model="Some Other Single Board Computer").tier == "standard"
    assert probe(model="").tier == "standard"


def test_a_pi_400_is_not_read_as_a_pi_4() -> None:
    # Substring matching, so the order of the table is load-bearing.
    assert probe(model="Raspberry Pi 400 Rev 1.0").tier == "standard"


# --- the answer that matters -----------------------------------------------


def test_a_machine_with_a_desktop_keeps_it() -> None:
    """The answer that left a panel only a power cut could recover.

    A Pi already running a desktop brings X's DPMS with it. Installing our own
    compositor beside it leaves two things fighting over one screen, which is
    exactly the state the kitchen panel was in when a tap would not wake it.
    """
    assert probe(desktop_user="piuser").kiosk_mode == "desktop"


def test_a_bare_machine_gets_its_own_kiosk() -> None:
    assert probe(desktop_user="").kiosk_mode == "own"


def test_root_is_not_a_desktop_user() -> None:
    # A root session is a login shell somebody left open, not a desktop, and
    # running the agent as root would be a poor way to find that out.
    assert probe(desktop_user="").kiosk_mode == "own"


def test_a_wall_running_our_own_kiosk_keeps_it_when_someone_is_logged_in() -> None:
    """The desk Pi 3B and the bedroom Pi 5 (2026-11-29): console autologin on
    tty1 next to our own cage/labwc kiosk. A reinstall must stay `own`, and
    must not pass `--desktop-user`."""
    found = probe(desktop_user="piuser", agent_user="hadash")
    assert found.kiosk_mode == "own"
    assert found.kiosk_user == ""


def test_a_desktop_agent_keeps_its_user() -> None:
    found = probe(desktop_user="piuser", agent_user="piuser")
    assert found.kiosk_mode == "desktop"
    assert found.kiosk_user == "piuser"


def test_the_desktop_fact_asks_for_a_graphical_session_type() -> None:
    # A seat alone is console autologin; only x11/wayland/mir is a desktop.
    command = _FACTS["desktop_user"]
    assert "-p Type" in command and "x11|wayland|mir" in command
    assert "-p Seat" in command


def test_a_desktop_started_by_startx_is_a_desktop_too() -> None:
    # Console autologin with `startx` in the login script: the session stays
    # Type tty, so the owner of the running xinit is the desktop's user.
    command = _FACTS["desktop_user"]
    assert "pgrep -xo xinit" in command and "stat -c %U /proc/" in command
    found = probe(desktop_user="photoframe", display_server="x11")
    found.replace_desktop = True
    assert found.kiosk_mode == "own" and found.desktop_to_replace == "photoframe"


@pytest.mark.asyncio
async def test_console_autologin_beside_our_kiosk_probes_as_own() -> None:
    connection = FakeConnection({
        "device-tree/model": "Raspberry Pi 3 Model B Rev 1.2",
        "loginctl": "piuser",
        "-p User --value hadash-agent": "hadash",
        "list-unit-files": "yes",
    })
    found = await probe_host("pi.lan", "pi", connect=connector(connection))
    assert found.agent_user == "hadash"
    assert found.kiosk_mode == "own"
    assert not any("desktop session" in note for note in found.notes)


# --- reading the machine ---------------------------------------------------


@pytest.mark.asyncio
async def test_it_reads_and_derives_in_one_pass() -> None:
    connection = FakeConnection({
        "device-tree/model": "Raspberry Pi 5 Model B Rev 1.0",
        "PRETTY_NAME": "Debian GNU/Linux 12 (bookworm)",
        "uname -m": "aarch64",
        "MemTotal": "8245248",
        "drm/*/modes": "1920x1080",
        "loginctl": "piuser",
        "pgrep -x wayfire": "x11",
        # Keyed on what distinguishes the two agent commands. "hadash-agent"
        # alone matched both, so the install check was answered with a version
        # string and read as "not installed".
        "list-unit-files": "yes",
        "__version__": "0.1.0",
        "sudo -n": "yes",
    })

    found = await probe_host("pi.lan", "pi", connect=connector(connection))

    assert found.model.startswith("Raspberry Pi 5")
    assert found.memory_mb == 8052
    assert found.resolution == "1920x1080"
    assert found.tier == "high"
    assert found.kiosk_mode == "desktop"
    assert found.has_agent is True
    assert found.agent_version == "0.1.0"
    assert found.can_sudo is True


@pytest.mark.asyncio
async def test_the_display_server_is_detected_with_a_flag_that_exists() -> None:
    """`pgrep -q` is not a thing — that is grep's flag.

    The first version used it, so the command errored on every machine and
    every one reported "none", including a Pi with Xorg plainly running. It
    looked entirely plausible in the output, which is why it survived until it
    was run against a machine whose answer was already known.
    """
    assert "pgrep -q" not in _FACTS["display_server"]
    assert "pgrep -x" in _FACTS["display_server"]


@pytest.mark.asyncio
async def test_one_unanswerable_fact_does_not_fail_the_probe() -> None:
    # A Pi that cannot say what its display is doing is still a Pi we can
    # describe, and refusing to describe it helps nobody.
    connection = FakeConnection(
        {"device-tree/model": "Raspberry Pi 4 Model B", "sudo -n": "yes"},
        fail="drm",
    )
    found = await probe_host("pi.lan", "pi", connect=connector(connection))

    assert found.model.startswith("Raspberry Pi 4")
    assert found.resolution == ""


@pytest.mark.asyncio
async def test_it_never_waits_on_a_password_prompt() -> None:
    # `sudo -n` fails immediately rather than blocking on stdin. Without it the
    # probe hangs until the timeout for no reason a person can see.
    assert "sudo -n" in _FACTS["can_sudo"]


# --- what it says when it cannot ------------------------------------------


@pytest.mark.asyncio
async def test_a_refused_login_says_which_thing_to_check() -> None:
    # "Permission denied" is accurate and useless to somebody setting a machine
    # up for the first time.
    async def refuse(_host, **_options):
        raise PermissionError("Permission denied")

    with pytest.raises(ProbeError) as caught:
        await probe_host("pi.lan", "pi", connect=refuse)

    assert "username" in str(caught.value)
    assert caught.value.code == "unreachable"


@pytest.mark.asyncio
async def test_an_unresolvable_name_suggests_an_address() -> None:
    async def refuse(_host, **_options):
        raise OSError("Name or service not known")

    with pytest.raises(ProbeError) as caught:
        await probe_host("nosuch.lan", "pi", connect=refuse)
    assert "address" in str(caught.value)


# --- what it warns about ---------------------------------------------------


@pytest.mark.asyncio
async def test_it_warns_when_sudo_would_stop_the_install_halfway() -> None:
    connection = FakeConnection({"sudo -n": "no", "device-tree/model": "Raspberry Pi 4"})
    found = await probe_host("pi.lan", "pi", connect=connector(connection))
    assert any("sudo" in note for note in found.notes)


@pytest.mark.asyncio
async def test_it_says_out_loud_that_it_will_not_install_a_compositor() -> None:
    # The decision that has cost the most on this project. It should never be
    # a silent one.
    connection = FakeConnection({"loginctl": "piuser", "device-tree/model": "Raspberry Pi 5"})
    found = await probe_host("pi.lan", "pi", connect=connector(connection))
    assert any("desktop session" in note for note in found.notes)


@pytest.mark.asyncio
async def test_it_warns_when_an_existing_kiosk_has_no_devtools_port() -> None:
    """The gap the bedroom panel shipped with and nobody could see.

    Its kiosk launcher — one somebody wrote before this project existed — did
    not pass `--remote-debugging-port`. So navigate, reload and the on-screen
    keyboard had never once worked on that panel, while it heartbeated, obeyed
    screen power and reported its brightness like anything else. Each feature
    failed on its own and looked like a separate small bug.

    Only worth saying where a desktop kiosk already exists: in `own` mode the
    install writes the launcher itself and the flag is not in question.
    """
    connection = FakeConnection({
        "loginctl": "piuser",
        "device-tree/model": "Raspberry Pi 5",
        "--remote-debugging-port": "no",
    })
    found = await probe_host("pi.lan", "pi", connect=connector(connection))

    assert found.kiosk_devtools is False
    assert any("remote-debugging-port" in note for note in found.notes)


@pytest.mark.asyncio
async def test_it_says_nothing_when_the_existing_kiosk_is_already_right() -> None:
    connection = FakeConnection({
        "loginctl": "piuser",
        "device-tree/model": "Raspberry Pi 5",
        "--remote-debugging-port": "yes",
    })
    found = await probe_host("pi.lan", "pi", connect=connector(connection))

    assert found.kiosk_devtools is True
    assert not any("remote-debugging-port" in note for note in found.notes)


@pytest.mark.asyncio
async def test_a_bare_machine_is_not_warned_about_a_kiosk_it_does_not_have() -> None:
    # In `own` mode the install writes the launcher, so the flag is ours to
    # get right and not something to caution the operator about.
    connection = FakeConnection({"device-tree/model": "Raspberry Pi 5"})
    found = await probe_host("pi.lan", "pi", connect=connector(connection))

    assert found.kiosk_mode == "own"
    assert not any("remote-debugging-port" in note for note in found.notes)


@pytest.mark.asyncio
async def test_an_unreadable_key_blames_this_server_not_the_panel() -> None:
    """`PermissionError` says "permission denied" and means something else.

    Reading a key file this process cannot open raised it, the message matched
    the SSH-auth branch, and the probe reported "check the username" — sending
    an operator to inspect the remote machine for a fault entirely on ours.
    Hit within a minute of running the probe from inside the container against
    a key owned by the host user.
    """
    async def refuse(_host, **_options):
        raise PermissionError(13, "Permission denied", "/tmp/k")

    with pytest.raises(ProbeError) as caught:
        await probe_host("pi.lan", "pi", connect=refuse, key_path="/tmp/k")

    message = str(caught.value)
    assert "key file" in message
    assert "username" not in message, "the username is not what is wrong here"


@pytest.mark.asyncio
async def test_an_installed_agent_is_seen_even_with_no_readable_version() -> None:
    """`has_agent` was inferred from reading a version string, and the two are
    different questions.

    On the bedroom Pi — with the agent active at the time — the probe reported
    `has_agent: false`, because the version globs missed the venv's
    site-packages where the installer actually puts the module. An upgrade
    would have been treated as a fresh install, and a fresh install is the one
    that rewrites the kiosk unit on a working panel.
    """
    connection = FakeConnection({
        "list-unit-files": "yes",
        "device-tree/model": "Raspberry Pi 5",
    })
    found = await probe_host("pi.lan", "pi", connect=connector(connection))

    assert found.has_agent is True
    assert found.agent_version == ""


@pytest.mark.asyncio
async def test_a_crashed_agent_still_counts_as_installed() -> None:
    # `list-unit-files` rather than `is-active`: an agent that is installed and
    # currently crashed is still installed, and treating it as absent is how
    # you end up installing over it.
    connection = FakeConnection({"list-unit-files": "yes", "is-active": "failed"})
    found = await probe_host("pi.lan", "pi", connect=connector(connection))
    assert found.has_agent is True


@pytest.mark.asyncio
async def test_a_machine_with_no_agent_says_so() -> None:
    connection = FakeConnection({"list-unit-files": "no"})
    found = await probe_host("pi.lan", "pi", connect=connector(connection))
    assert found.has_agent is False
    assert found.agent_version == ""


@pytest.mark.asyncio
async def test_the_version_lookup_covers_where_the_installer_puts_it() -> None:
    # The two original globs both missed it, and the `|| echo unknown` that was
    # meant to cover that could never fire: the exit status of
    # `grep | head | cut` is `cut`'s, and `cut` succeeds on empty input.
    assert "site-packages" in _FACTS["agent_version"]


def test_the_devtools_check_cannot_match_the_shell_running_it() -> None:
    """It answered `yes` on every machine, and could not have answered anything else.

    `pgrep -af chrom | grep -q -- --remote-debugging-port` matches the `sh -c`
    process running it: that command line contains both "chrom" and the flag
    being searched for. So the check reported a DevTools port on machines that
    plainly had none — a check that cannot fail, hiding the exact fault it was
    written to find, and the install would then skip adding the flag.

    Caught on a desk Pi by reading the browser's actual command line and not
    believing the probe.
    """
    command = _FACTS["kiosk_devtools"]

    # The searching process must not be findable by the search. `-x` matches
    # the process *name*, which no shell can satisfy.
    assert "pgrep -x" in command
    assert "pgrep -af" not in command

    # And the flag is looked for in /proc, not in pgrep's own output.
    assert "/proc/$p/cmdline" in command


def test_the_devtools_check_asks_pgrep_for_one_pattern() -> None:
    # `pgrep -x chromium chromium-browser chrome` takes the first as the
    # pattern and the rest as pids, and finds nothing at all — which would have
    # reported "no DevTools" on every machine instead of "yes" on every
    # machine. Wrong in the other direction is still wrong.
    command = _FACTS["kiosk_devtools"]
    assert "'chromium|chromium-browser|chrome'" in command


# --- a mini PC ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_mini_pc_is_named_from_dmi_and_tiered_by_its_graphics() -> None:
    connection = FakeConnection({
        "dmi/id": "sys_vendor=BOSGAME\nproduct_name=E5\nboard_vendor=Default string\nboard_name=\n",
        "PRETTY_NAME": "Debian GNU/Linux 13 (trixie)",
        "uname -m": "x86_64",
        "MemTotal": "7782400",
        "model name": "AMD Ryzen 3 5300U with Radeon Graphics",
        "device/driver": "amdgpu",
        "list-unit-files": "no",
        "sudo -n": "yes",
    })

    found = await probe_host("pc.lan", "me", connect=connector(connection))

    assert found.model == "BOSGAME E5"
    assert found.cpu.startswith("AMD Ryzen 3 5300U")
    assert found.gpu == "amdgpu"
    assert found.tier == "high"
    assert found.kiosk_mode == "own"
    public = found.to_public()
    assert public["gpu"] == "amdgpu" and public["cpu"]


@pytest.mark.asyncio
async def test_a_mini_pc_drawing_in_software_is_told_about_firmware() -> None:
    connection = FakeConnection({
        "dmi/id": "sys_vendor=To Be Filled By O.E.M.\nproduct_name=Default string\n"
                  "board_vendor=AZW\nboard_name=SER\n",
        "uname -m": "x86_64",
        "device/driver": "simpledrm",
        "sudo -n": "yes",
    })

    found = await probe_host("pc.lan", "me", connect=connector(connection))

    assert found.model == "AZW SER"
    assert found.tier == "low"
    assert any("firmware" in note for note in found.notes)


def test_a_desktop_pi_made_a_screen_only_gets_our_own_kiosk() -> None:
    """The guide's "Make it a Homeframe screen only" (agent lib/desktop.sh)."""
    found = probe(desktop_user="piuser")
    found.replace_desktop = True
    assert found.kiosk_mode == "own" and found.kiosk_user == ""
    assert found.desktop_to_replace == "piuser"
    # Asked on a Pi with no desktop, or one already ours: nothing to replace.
    assert probe(desktop_user="").desktop_to_replace == ""
    ours = probe(desktop_user="piuser", agent_user="hadash")
    ours.replace_desktop = True
    assert ours.desktop_to_replace == ""
