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


def _write(env: Path, url: str, flags: str = "", page: Path | None = None) -> str:
    # Numeric: CI runs as a uid with no passwd entry, and install(1) takes ids.
    user, group = str(os.getuid()), str(os.getgid())
    subprocess.run(
        ["bash", "-c", f'. "{LIB}" && hadash_write_kiosk_env "$@"', "_",
         str(env), user, group, url, flags],
        check=True,
        # Never this machine's own starting page.
        env={**os.environ, "HADASH_STARTING_PAGE": str(page or env.parent / "no-page.html")},
    )
    return env.read_text()


def _dark_start(env: Path, page: Path) -> str:
    subprocess.run(
        ["bash", "-euc", f'. "{LIB}" && hadash_dark_start "$1"', "_", str(env)],
        check=True, env={**os.environ, "HADASH_STARTING_PAGE": str(page)},
    )
    return env.read_text()


def _page(tmp_path: Path) -> Path:
    page = tmp_path / "kiosk" / "starting.html"
    page.parent.mkdir()
    page.write_bytes((AGENT_DIR / "kiosk" / "starting.html").read_bytes())
    return page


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


# --- never about:blank: the dark starting page (#254) -------------------------


def test_a_kiosk_asked_to_start_blank_starts_on_the_dark_page(tmp_path: Path) -> None:
    page = _page(tmp_path)
    env = tmp_path / "hadash-kiosk.env"
    assert _write(env, "about:blank", "--a", page) == f"HADASH_PANEL_URL=file://{page}\nHADASH_KIOSK_FLAGS=--a\n"
    # A real address is written as given.
    assert _write(env, "https://h/panel?token=t", "", page).startswith("HADASH_PANEL_URL=https://h/panel?token=t\n")


def test_a_kept_env_that_starts_blank_gets_the_dark_page_in_place(tmp_path: Path) -> None:
    """A reinstall with no --kiosk-url keeps the file: only the one line changes."""
    page = _page(tmp_path)
    env = tmp_path / "hadash-kiosk.env"
    env.write_text('HADASH_PANEL_URL=about:blank\nHADASH_KIOSK_FLAGS="--a --b"\nPULSE_SERVER=unix:/x\n')
    env.chmod(0o600)
    inode = env.stat().st_ino
    wanted = f'HADASH_PANEL_URL=file://{page}\nHADASH_KIOSK_FLAGS="--a --b"\nPULSE_SERVER=unix:/x\n'
    assert _dark_start(env, page) == wanted
    assert env.stat().st_ino == inode and env.stat().st_mode & 0o777 == 0o600
    assert _dark_start(env, page) == wanted, "once: a second run changes nothing"


@pytest.mark.parametrize("text", [
    "HADASH_PANEL_URL=http://192.0.2.7:8080/panel?token=t\nHADASH_KIOSK_FLAGS=\n",
    "HADASH_PANEL_URL=about:blank#x\nHADASH_KIOSK_FLAGS=\n",
    "HADASH_PANEL_URL=http://h/?next=about:blank\n",
    "# HADASH_PANEL_URL=about:blank\nHADASH_PANEL_URL=https://h/panel\n",
])
def test_a_real_address_is_never_touched(tmp_path: Path, text: str) -> None:
    page = _page(tmp_path)
    env = tmp_path / "hadash-kiosk.env"
    env.write_text(text)
    assert _dark_start(env, page) == text


def test_without_the_page_or_through_a_link_nothing_is_written(tmp_path: Path) -> None:
    env = tmp_path / "hadash-kiosk.env"
    text = "HADASH_PANEL_URL=about:blank\nHADASH_KIOSK_FLAGS=\n"
    env.write_text(text)
    assert _dark_start(env, tmp_path / "missing.html") == text
    page = _page(tmp_path)
    link = tmp_path / "link.env"
    link.symlink_to(env)
    assert _dark_start(link, page) == text
    subprocess.run(["bash", "-euc", f'. "{LIB}" && hadash_dark_start "$1"', "_", str(tmp_path / "absent.env")],
                   check=True, env={**os.environ, "HADASH_STARTING_PAGE": str(page)})
    assert not (tmp_path / "absent.env").exists()


def test_install_gives_a_kept_env_the_dark_start_after_the_page_is_in_place() -> None:
    install = (AGENT_DIR / "install.sh").read_text()
    put = install.index('install -m 0644 "$SOURCE_DIR/kiosk/starting.html" /usr/lib/hadash-kiosk/starting.html')
    assert put < install.index('hadash_dark_start "$KIOSK_ENV"')
    # The launcher's own fallback is the only about:blank left, for an env with no address at all.
    assert 'PANEL_URL="about:blank"' not in install
