"""lib/updates.sh, the part of install.sh that turns on updates, run for real:
the helper and the pinned trust (server address, update key) are root's, the
agent's config is root's with the agent only reading it, and a key that is not
an ed25519 public key is not pinned. Run unprivileged, the owner is this user."""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

AGENT_DIR = Path(__file__).resolve().parents[1]
LIB = AGENT_DIR / "lib" / "updates.sh"

pytestmark = pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")

KEY = (
    "-----BEGIN PUBLIC KEY-----\n"
    "MCowBQYDK2VwAyEA" + base64.b64encode(bytes(range(32))).decode()[:-1] + "=\n"
    "-----END PUBLIC KEY-----\n"
)


def _source(tmp_path: Path, key: str | None = KEY) -> Path:
    src = tmp_path / "src"
    (src / "systemd").mkdir(parents=True)
    (src / "lib").mkdir()
    shutil.copy(AGENT_DIR / "systemd" / "hadash-helper", src / "systemd" / "hadash-helper")
    (src / "lib" / "mesa.sh").write_text("hadash_ensure_mesa() { :; }\n")
    # Sound and the voice satellite travel with the helper (lib/updates.sh).
    shutil.copy(AGENT_DIR / "lib" / "sound.sh", src / "lib" / "sound.sh")
    (src / "voice").mkdir()
    shutil.copy(AGENT_DIR / "voice" / "requirements.txt", src / "voice" / "requirements.txt")
    for unit in ("hadash-audio.service", "hadash-audio-session.service", "hadash-audio-pulse.service",
                 "hadash-voice.service", "hadash-voice.path",
                 "hadash-camera.service", "hadash-camera.path",
                 "hadash-screensound.service", "hadash-screensound.path"):
        shutil.copy(AGENT_DIR / "systemd" / unit, src / "systemd" / unit)
    if key is not None:
        (src / "update-key.pem").write_text(key)
    return src


def _run(tmp_path: Path, src: Path, server: str = "http://homeframe.local:8080"):
    root = tmp_path / "root"
    (root / "etc").mkdir(parents=True, exist_ok=True)
    me, group = str(os.getuid()), str(os.getgid())
    done = subprocess.run(
        ["bash", "-c", f'set -euo pipefail; . "{LIB}"; hadash_install_updates "$1" "$2"', "x",
         str(src), server],
        env={**os.environ, "HADASH_ROOT": str(root), "HADASH_OWNER": me, "HADASH_GROUP": group},
        capture_output=True, text=True, timeout=30, check=False,
    )
    return done, root


def _mode(path: Path) -> int:
    return path.stat().st_mode & 0o777


def test_the_helper_and_the_trust_are_roots(tmp_path: Path) -> None:
    done, root = _run(tmp_path, _source(tmp_path))
    assert done.returncode == 0, done.stderr
    helper = root / "usr" / "lib" / "hadash-agent" / "hadash-helper"
    assert _mode(helper) == 0o755
    trust = root / "etc" / "hadash-agent"
    assert _mode(trust) == 0o755
    assert _mode(trust / "update-key.pem") == 0o644
    assert (trust / "update-key.pem").read_text() == KEY
    assert json.loads((trust / "update.json").read_text()) == {
        "server": "http://homeframe.local:8080"
    }
    assert _mode(root / "var" / "lib" / "hadash-update") == 0o755


def test_a_bundle_without_a_key_turns_updates_off_and_says_so(tmp_path: Path) -> None:
    done, root = _run(tmp_path, _source(tmp_path, key=None))
    assert done.returncode == 0
    assert not (root / "etc" / "hadash-agent" / "update-key.pem").exists()
    assert "updates from the admin stay off" in done.stdout


@pytest.mark.parametrize(
    "key",
    [
        "-----BEGIN PUBLIC KEY-----\nMIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEA\n-----END PUBLIC KEY-----\n",
        KEY + "extra\n",
        "not a key",
    ],
)
def test_a_key_that_is_not_an_ed25519_public_key_is_not_pinned(tmp_path: Path, key: str) -> None:
    _done, root = _run(tmp_path, _source(tmp_path, key=key))
    assert not (root / "etc" / "hadash-agent" / "update-key.pem").exists()


@pytest.mark.parametrize("server", ["file:///etc/shadow", 'http://x"; reboot; "', ""])
def test_a_server_address_that_is_not_one_is_not_pinned(tmp_path: Path, server: str) -> None:
    _done, root = _run(tmp_path, _source(tmp_path), server=server)
    assert not (root / "etc" / "hadash-agent" / "update.json").exists()


def test_a_symlink_where_the_trust_goes_is_replaced(tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    root = tmp_path / "root"
    (root / "etc").mkdir(parents=True)
    (root / "etc" / "hadash-agent").symlink_to(elsewhere)
    done, root = _run(tmp_path, _source(tmp_path))
    assert done.returncode == 0, done.stderr
    assert not (root / "etc" / "hadash-agent").is_symlink()
    assert list(elsewhere.iterdir()) == []


def test_install_turns_the_units_on_now_and_keeps_the_config_roots() -> None:
    script = (AGENT_DIR / "install.sh").read_text()
    assert '. "$SOURCE_DIR/lib/updates.sh"' in script
    assert "enable_now hadash-update.path hadash-os-update.timer hadash-pin.path" in script
    # The agent reads its config (group) and never writes it: root-trusted
    # values in it are not the agent's to change.
    assert 'install -m 0640 -o root -g "$AGENT_USER"' in script
    assert 'chown "root:$AGENT_USER" "$CONFIG"' in script
    assert 'chown "$AGENT_USER:$AGENT_USER" "$CONFIG"' not in script
    assert "-o \"$AGENT_USER\" -g \"$AGENT_USER\" \\\n    \"$SOURCE_DIR/hadash-agent.example.toml\"" not in script


def test_install_never_writes_as_root_into_the_kiosk_users_home() -> None:
    """The kiosk user (and the browser) owns its home: a root write or chown
    there follows whatever symlink it planted (review of 443b638c)."""
    script = (AGENT_DIR / "install.sh").read_text()
    for line in script.splitlines():
        if "$KIOSK_HOME" in line and "runuser" not in line and 'sh "$KIOSK_HOME"' not in line:
            assert not any(word in line for word in ("install ", "chown", "chmod", " > ", "mkdir", "cp ")), line
    assert 'runuser -u "$AGENT_USER" -- sh -c' in script
