"""lib/kioskenv.sh, run for real: a reinstall rewrites the kiosk's address but
keeps the flags line the agent maintains, so the kiosk never restarts without
its tier's flags (the admin always passes --kiosk-url)."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

AGENT_DIR = Path(__file__).resolve().parents[1]
LIB = AGENT_DIR / "lib" / "kioskenv.sh"

pytestmark = pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")


def _write(env: Path, url: str, flags: str = "") -> str:
    # Numeric: CI runs as a uid with no passwd entry, and install(1) takes ids.
    user, group = str(os.getuid()), str(os.getgid())
    subprocess.run(
        ["bash", "-c", f'. "{LIB}" && hadash_write_kiosk_env "$@"', "_",
         str(env), user, group, url, flags],
        check=True,
    )
    return env.read_text()


def test_a_reinstall_keeps_the_served_flags_line(tmp_path: Path) -> None:
    env = tmp_path / "hadash-kiosk.env"
    env.write_text('HADASH_PANEL_URL=about:blank\nHADASH_KIOSK_FLAGS="--disable-gpu --x"\n')
    text = _write(env, "https://h/panel?token=t", "--from-the-install")
    assert text == 'HADASH_PANEL_URL=https://h/panel?token=t\nHADASH_KIOSK_FLAGS="--disable-gpu --x"\n'
    assert oct(env.stat().st_mode & 0o777) == "0o600"


def test_a_pi_without_flags_gets_the_installs(tmp_path: Path) -> None:
    env = tmp_path / "hadash-kiosk.env"
    env.write_text("HADASH_PANEL_URL=about:blank\nHADASH_KIOSK_FLAGS=\n")
    assert _write(env, "u", "--a --b") == "HADASH_PANEL_URL=u\nHADASH_KIOSK_FLAGS=--a --b\n"


def test_a_new_pi_always_has_a_flags_line(tmp_path: Path) -> None:
    # The agent owns exactly one line; it must exist for it to keep true.
    env = tmp_path / "hadash-kiosk.env"
    assert _write(env, "about:blank") == "HADASH_PANEL_URL=about:blank\nHADASH_KIOSK_FLAGS=\n"


def test_install_writes_the_env_through_the_helper() -> None:
    install = (AGENT_DIR / "install.sh").read_text()
    assert '. "$SOURCE_DIR/lib/kioskenv.sh"' in install
    assert 'echo "HADASH_PANEL_URL=$PANEL_URL" > "$KIOSK_ENV"' not in install
