"""Agent configuration — deliberately two values.

A file, not environment variables: the agent runs as a systemd unit on a Pi
someone will edit over SSH at 11pm, and a single commented TOML file next to
the unit is findable where `systemctl edit` overrides are not.

The file holds the server URL and this panel's device token, and nothing else
that differs between panels. Which dashboard, when the screen sleeps, what the
screensaver shows — all of that is fetched from the server, which is what makes
deploying the bedroom identical to deploying the kitchen: same image, same
command, different record in the admin.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from hadash_agent.logging import get_logger

log = get_logger(__name__)

DEFAULT_PATH = Path("/etc/hadash-agent.toml")
DEFAULT_CACHE_DIR = Path("/var/lib/hadash-agent")

# How the watchdog recovers a hung browser. Kept as a set rather than an enum so
# an unknown value in a hand-edited TOML file is a warning and a fallback, not a
# crash that leaves the panel with no agent at all.
_RESTART_STRATEGIES = {"unit", "signal"}


class ConfigError(ValueError):
    pass


@dataclass
class AgentConfig:
    server_url: str
    device_token: str

    # Everything below is a local override for hardware quirks, not policy.
    # Policy comes from the server.
    verify_tls: bool = True
    # The proof a server found over mDNS must give before it is adopted:
    # HMAC(secret, nonce + host) from GET /api/agent/identity. Per install,
    # written by install.sh, printed by `adminctl discovery-secret`. Without
    # it discovery fails closed — a rogue host answering /healthz during an
    # outage must not be handed this panel's token and kiosk.
    discovery_secret: str | None = None
    # Installed with --pair: adopted in the admin by a code on the screen.
    pairing: bool = False
    cdp_port: int = 9222
    kiosk_service: str = "kiosk.service"
    kiosk_user_service: bool = True

    # How to recover a hung browser. "unit" restarts kiosk_service, which is
    # right when a systemd unit owns the browser. "signal" kills the browser and
    # leaves it to whatever supervises it — which is the only thing that works
    # on a board where the browser IS the X client: there the supervisor is a
    # loop inside .xinitrc, there is no unit to restart, and restarting a unit
    # that does not exist fails silently enough to look like it worked.
    kiosk_restart: str = "unit"
    # Where systemd reads $HADASH_KIOSK_FLAGS from. The agent keeps this file's
    # flags line equal to the server's served tuning (#109); empty disables.
    kiosk_env: Path | None = Path("/etc/hadash-kiosk.env")
    touch_devices: list[str] = field(default_factory=list)
    dpms_command: list[str] = field(default_factory=list)
    # The USB port the screen is powered from, as a sysfs device path such as
    # "1-1.2" (hub 1-1, port 2; `uhubctl` lists them). Set, the admin's
    # "Restart screen" power-cycles it (screen_cycle.py); empty, it says no.
    screen_usb_port: str = ""
    cache_dir: Path = DEFAULT_CACHE_DIR
    poll_seconds: int = 30
    log_level: str = "INFO"

    @classmethod
    def load(cls, path: Path | str = DEFAULT_PATH) -> AgentConfig:
        path = Path(path)
        try:
            raw = tomllib.loads(path.read_text())
        except FileNotFoundError as exc:
            raise ConfigError(f"No config at {path}") from exc
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"{path} is not valid TOML: {exc}") from exc
        return cls.from_dict(raw)

    @classmethod
    def from_dict(cls, raw: dict) -> AgentConfig:
        server = raw.get("server", {})
        kiosk = raw.get("kiosk", {})
        screen = raw.get("screen", {})

        restart = str(kiosk.get("restart", "unit")).strip().lower()
        if restart not in _RESTART_STRATEGIES:
            # Refusing the file outright would leave a panel dark over a typo in
            # a recovery setting, so this degrades — but it degrades loudly,
            # because a silent fallback here means the watchdog is not doing what
            # the file says and nobody finds out until a browser hangs.
            log.warning(
                "kiosk_restart_unknown",
                given=restart,
                using="unit",
                known=sorted(_RESTART_STRATEGIES),
            )
            restart = "unit"

        url = server.get("url")
        token = server.get("device_token")
        # `pair = true` with no url: a screen from a Homeframe image, which finds
        # its server on the network (setup.py) and keeps it in its state dir.
        if not url and not server.get("pair", False):
            raise ConfigError("server.url is required")
        url = url or ""
        # `pair = true` (install.sh --pair): no token yet. The agent shows a
        # pairing code until the admin adopts it (adopt.py), then keeps the
        # token it was handed in its state directory.
        pairing = bool(server.get("pair", False))
        if not token or (pairing and token == "CHANGE-ME"):
            if not pairing:
                raise ConfigError("server.device_token is required")
            token = ""
        if url and not str(url).startswith(("http://", "https://")):
            # This is fed to urlopen, which will happily read a file:// URL.
            # A config file is trusted, but trusted is not the same as correct.
            raise ConfigError("server.url must start with http:// or https://")

        cache_dir = Path(raw.get("cache_dir") or DEFAULT_CACHE_DIR)
        if cache_dir != DEFAULT_CACHE_DIR:
            # The kitchen's toml named a directory under another user's home;
            # the unit runs as `hadash` under ProtectSystem=strict, so every
            # fetch logged policy_cache_write_failed and the offline cache the
            # whole design rests on had never worked. The knob stays (tests
            # and odd boards use it) but it is a warning, and the writable
            # rung is asserted at startup (`writable_cache_dir`).
            log.warning(
                "cache_dir_overridden",
                path=str(cache_dir),
                hint="the unit sandbox can only write /var/lib/hadash-agent "
                "(StateDirectory); anywhere else the offline policy cache "
                "silently dies — leave cache_dir unset",
            )

        secret = server.get("discovery_secret")

        return cls(
            server_url=str(url).rstrip("/"),
            device_token=str(token),
            pairing=pairing,
            verify_tls=bool(server.get("verify_tls", True)),
            discovery_secret=str(secret) if secret else None,
            poll_seconds=int(server.get("poll_seconds", 30)),
            cdp_port=int(kiosk.get("cdp_port", 9222)),
            kiosk_service=str(kiosk.get("service", "kiosk.service")),
            kiosk_user_service=bool(kiosk.get("user_service", True)),
            kiosk_restart=restart,
            kiosk_env=Path(kiosk["env_file"]) if kiosk.get("env_file") else Path("/etc/hadash-kiosk.env"),
            touch_devices=[str(item) for item in screen.get("touch_devices", [])],
            dpms_command=[str(item) for item in screen.get("dpms_command", [])],
            screen_usb_port=str(screen.get("usb_port", "")),
            cache_dir=cache_dir,
            log_level=str(raw.get("log_level", "INFO")),
        )

    @property
    def policy_cache(self) -> Path:
        return self.cache_dir / "policy.json"

    def redacted(self) -> dict:
        """For logging at startup — everything except the credentials."""
        return {
            "server_url": self.server_url,
            "device_token": "***" if self.device_token else None,
            # Present or absent is the fact the journal needs: absent means
            # this panel never adopts a discovered server.
            "discovery_secret": "***" if self.discovery_secret else None,
            "kiosk_service": self.kiosk_service,
            "kiosk_restart": self.kiosk_restart,
            "cdp_port": self.cdp_port,
            "poll_seconds": self.poll_seconds,
            "cache_dir": str(self.cache_dir),
        }


def _probe_writable(path: Path) -> bool:
    """Create the directory and prove a file can be written and removed in it.

    One try around all three steps: a directory that can be created but not
    written (the kitchen's case — owned by another user) must read as
    unwritable, and the probe file must never be left behind.
    """
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / f".write-probe-{os.getpid()}"
        probe.write_text("")
        probe.unlink()
        return True
    except OSError:
        return False


def writable_cache_dir(configured: Path, fallback: Path | None) -> Path:
    """The first of (configured, fallback) that can actually be written.

    Assert the rung, not the outcome: `save_cached` already degrades quietly
    when a write fails, which is exactly why the kitchen ran for months with
    no offline cache and nothing said so. Probing at startup turns the silent
    degradation into one warning naming both paths, and — where the unit's
    StateDirectory is writable — into a working cache. When neither can be
    written the configured path is returned so the failure stays visible in
    `policy_cache_write_failed`, and screen control carries on regardless.
    """
    if _probe_writable(configured):
        return configured
    if fallback is not None and fallback != configured and _probe_writable(fallback):
        log.warning(
            "cache_dir_unwritable",
            configured=str(configured),
            using=str(fallback),
            hint="remove cache_dir from /etc/hadash-agent.toml",
        )
        return fallback
    log.warning(
        "cache_dir_unavailable",
        configured=str(configured),
        fallback=str(fallback) if fallback else None,
        hint="no offline policy cache on this panel; screen control still works",
    )
    return configured
