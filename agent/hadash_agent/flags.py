"""Apply the server's browser flags to the kiosk — the SSH-less half of #78.

The server has served ``tuning.browser_flags`` since the tier ladder landed,
and until now no agent read them: changing a panel's tier meant somebody
SSH-ing in to edit ``/etc/hadash-kiosk.env`` by hand, which is the exact
ritual ENDPOINT-CONTRACT.md exists to abolish. The env file stays the
mechanism — systemd reads ``$HADASH_KIOSK_FLAGS`` from it — and the agent
becomes the thing that keeps it true.

Deliberately conservative, because the failure mode is a kiosk restart loop:

- The file is rewritten only when the *flags line* actually differs, so a
  panel already carrying the served flags never restarts.
- A machine with no env file is left entirely alone. That is a dev checkout
  or an install this feature postdates, and creating the file would not make
  the unit read it.
- Everything else in the file is preserved byte for byte; this owns one line.
- Every served token passes a shape gate and a deny-list before anything is
  written. The value lands inside one double-quoted line that systemd
  word-splits (`$HADASH_KIOSK_FLAGS`, hadash-kiosk.service), so a newline in
  a token would inject a second env line (`HADASH_PANEL_URL=` included) and
  a quote would break the file; and a served `--remote-debugging-address` or
  `--load-extension` would turn a server foothold into the panel's session.
  The gate cannot judge semantics — a flag Chromium refuses at launch still
  puts the kiosk in systemd's restart loop — only what must never be written.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from hadash_agent.logging import get_logger

log = get_logger(__name__)

KEY = "HADASH_KIOSK_FLAGS"

#: `--name` or `--name=value`, one word, nothing that would break the env line
#: or survive word-splitting as a second token.
FLAG_SHAPE = re.compile(r"^--[A-Za-z0-9][A-Za-z0-9_-]*(=[^\s\"'$`\\]*)?$")

#: Flags a server must never be able to serve, however well-formed: each one
#: reaches past the kiosk into the panel's session, network or sandbox. The
#: unit pins its own `--remote-debugging-port`, `--user-data-dir` and
#: `--ozone-platform` literally.
DENIED_PREFIXES = (
    "--remote-debugging",
    "--proxy-",
    "--load-extension",
    "--user-data-dir",
    "--no-sandbox",
    "--host-resolver-rules",
    "--ozone-platform",
    "--disable-web-security",
    "--js-flags",
    "--unsafely-treat-insecure-origin-as-secure",
    "--allow-running-insecure-content",
)

# Served values already refused, so a steady bad config is one error line
# per process rather than one per sync (the tiers.py `_stripped_warned`
# pattern).
_rejected_warned: set[str] = set()


def rejected_flags(served: list) -> list:
    """The tokens in `served` the gate refuses, in order."""
    bad = []
    for token in served:
        if (
            not isinstance(token, str)
            or not FLAG_SHAPE.match(token)
            or token.startswith(DENIED_PREFIXES)
        ):
            bad.append(token)
    return bad


def read_flags(env_path: Path) -> str | None:
    """The current flags line's value, or None if the file is unreadable."""
    try:
        text = env_path.read_text()
    except OSError:
        return None
    for line in text.splitlines():
        if line.startswith(f"{KEY}="):
            return line[len(KEY) + 1 :].strip().strip('"')
    return ""


def apply_flags(served: list[str] | None, *, env_path: Path, restart) -> str:
    """Bring the env file to the served flags. Returns what happened.

    ``restart`` is called only after a successful write of a genuinely new
    value — the order matters, because restarting first would relaunch the
    browser on the old flags and report success.
    """
    if not served:
        return "nothing-served"
    bad = rejected_flags(served)
    if bad:
        key = " ".join(map(repr, served))
        if key not in _rejected_warned:
            _rejected_warned.add(key)
            log.error(
                "kiosk_flags_rejected",
                flags=bad,
                hint="the served browser_flags carry a token the env line "
                "cannot hold or the kiosk must never run; nothing written",
            )
        return "rejected"
    wanted = " ".join(served)
    current = read_flags(env_path)
    if current is None:
        return "no-env-file"
    if current == wanted:
        return "unchanged"

    try:
        original = env_path.read_text()
    except OSError as exc:
        log.error("kiosk_flags_write_failed", path=str(env_path), error=str(exc))
        return "write-failed"
    kept = [line for line in original.splitlines() if not line.startswith(f"{KEY}=")]
    kept.append(f'{KEY}="{wanted}"')
    try:
        _rewrite(env_path, "\n".join(kept) + "\n")
    except OSError as exc:
        # A full disk (resilience drill 2026-11-30): `write_text` truncated the
        # file first and then failed, leaving the kiosk an EMPTY env file, no
        # URL and no flags, for its next start. The old contents go back.
        log.error("kiosk_flags_write_failed", path=str(env_path), error=str(exc))
        try:
            _rewrite(env_path, original)
        except OSError as again:
            log.error("kiosk_env_restore_failed", path=str(env_path), error=str(again))
        return "write-failed"

    log.warning("kiosk_flags_applied", was=current, now=wanted)
    if not restart():
        # The file is right and the browser is stale; the next boot fixes it.
        # Said out loud rather than retried — a retry loop against a broken
        # restart path would bounce the panel forever.
        log.error("kiosk_flags_need_restart", hint="flags written but the kiosk restart failed")
        return "restart-failed"
    return "applied"


def _rewrite(path: Path, text: str) -> None:
    """Overwrite in place, then cut to length: the file is never empty on the
    way (it lives in /etc, where the agent cannot make a temporary file to
    rename over it)."""
    with open(path, "r+", encoding="utf-8") as handle:
        handle.write(text)
        handle.truncate()
        handle.flush()
        os.fsync(handle.fileno())


def ensure_line(env_path: Path, key: str, value: str) -> str:
    """Keep one `KEY=value` line in the kiosk's env file (the sound server's
    address, av.py): "unchanged", "written", "no-env-file" or "write-failed".
    The value is the agent's own, never a served one; everything else in the
    file is kept byte for byte, and the caller restarts the kiosk."""
    try:
        original = env_path.read_text()
    except OSError:
        return "no-env-file"
    wanted = f"{key}={value}"
    lines = original.splitlines()
    if wanted in lines:
        return "unchanged"
    kept = [line for line in lines if not line.startswith(f"{key}=")]
    kept.append(wanted)
    try:
        _rewrite(env_path, "\n".join(kept) + "\n")
    except OSError as exc:
        log.error("kiosk_env_write_failed", path=str(env_path), key=key, error=str(exc))
        try:
            _rewrite(env_path, original)
        except OSError as again:
            log.error("kiosk_env_restore_failed", path=str(env_path), error=str(again))
        return "write-failed"
    log.warning("kiosk_env_line", key=key)
    return "written"
