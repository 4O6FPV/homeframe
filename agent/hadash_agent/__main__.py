"""Entry point: `python -m hadash_agent [config-path]`."""

from __future__ import annotations

import signal
import sys
from pathlib import Path

from hadash_agent import __version__
from hadash_agent.config import DEFAULT_PATH, AgentConfig, ConfigError
from hadash_agent.logging import configure, get_logger
from hadash_agent.service import ScreenAgent

log = get_logger(__name__)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    path = Path(argv[0]) if argv else DEFAULT_PATH

    try:
        config = AgentConfig.load(path)
    except ConfigError as exc:
        # Exit 78 (EX_CONFIG) so systemd's Restart= does not spin forever on a
        # typo, burying the actual error in identical journal entries.
        print(f"configuration error: {exc}", file=sys.stderr)
        return 78

    configure(config.log_level)
    log.info("agent_starting", version=__version__, **config.redacted())

    if not config.device_token and not _adopt(config):
        return 0

    agent = ScreenAgent(config)

    def shutdown(_signum, _frame):
        log.info("agent_stopping")
        agent.stop()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    agent.run()
    return 0


def _adopt(config: AgentConfig) -> bool:
    """No token yet: the one kept from an earlier adoption, or a pairing code
    on the screen until the admin adopts this Pi (adopt.py)."""
    import os

    from hadash_agent.adopt import Adoption, Screen, load_paired, save_paired
    from hadash_agent.config import DEFAULT_CACHE_DIR, writable_cache_dir
    from hadash_agent.kiosk import KioskController
    from hadash_agent.service import sd_notify

    state_dir = os.environ.get("STATE_DIRECTORY", "").split(":")[0]
    config.cache_dir = writable_cache_dir(
        config.cache_dir, Path(state_dir) if state_dir else DEFAULT_CACHE_DIR
    )
    paired = load_paired(config.cache_dir)
    if paired is None:
        sd_notify("READY=1")
        kiosk = KioskController(
            cdp_port=config.cdp_port,
            service=config.kiosk_service,
            user_service=config.kiosk_user_service,
            restart_strategy=config.kiosk_restart,
        )
        stopping = {"now": False}

        def stop(_signum, _frame):
            stopping["now"] = True

        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        # The browser taking the code's page is not the code on the glass: a
        # Pi whose desktop has the display loads it where nobody can see
        # (onscreen.py, #189). The server is told, and one line is logged.
        from functools import partial

        from hadash_agent.onscreen import Watch

        watch = Watch()
        # "Shown" is the page saying the code is drawn on it, not the
        # browser having taken an address (#252).
        screen = Screen(kiosk)
        adoption = partial(Adoption, not_on_screen=watch.check, rendered=screen.rendered)
        if config.server_url:
            delivered = _adopt_configured(
                config, screen, sd_notify, lambda: stopping["now"], adoption
            )
        else:
            delivered = _adopt_found(
                config, screen, sd_notify, lambda: stopping["now"], adoption
            )
        if not delivered:
            return False
        paired = save_paired(config.cache_dir, delivered)
    if not config.server_url and paired.get("server_url"):
        # A screen from an image: the server it found and was adopted by.
        config.server_url = paired["server_url"].rstrip("/")
        if paired.get("pinned_key") and not Path("/etc/hadash-agent/update-key.pem").exists():
            # Root has not pinned it yet (the request was lost to a power cut,
            # say): ask again, the key that was proven at the adoption.
            from hadash_agent import setup

            setup.request_pin(config.server_url, paired["pinned_key"])
    config.device_token = paired["device_token"]
    if paired.get("discovery_secret") and not config.discovery_secret:
        config.discovery_secret = paired["discovery_secret"]
    log.info("agent_adopted", panel=paired.get("panel_id"))
    return True


def _adopt_configured(config: AgentConfig, screen, notify, stop, adoption) -> dict | None:
    """A screen installed for one server: its code on the agent's own page,
    which is up before the server answers and says so in words when it does
    not (setup.adopt_configured, #252)."""
    from hadash_agent import setup

    state = setup.SetupState()
    try:
        page = setup.serve(state)
    except OSError as exc:
        # No page of our own (no loopback port to be had): the server's
        # code page, as before, and still "shown" only when it drew the code.
        log.warning("adopt_local_page_unavailable", error=str(exc))
        return adoption(config.server_url, show=screen.show, notify=notify).run(stop=stop)
    try:
        return setup.adopt_configured(
            config.server_url,
            state=state,
            show=screen.show,
            notify=notify,
            stop=stop,
            adoption=adoption,
            # No network at all: the same Wi-Fi pages as a screen from an image.
            wifi=setup.WifiDesk(state),
        )
    finally:
        page.shutdown()


def _adopt_found(config: AgentConfig, screen, notify, stop, adoption=None) -> dict | None:
    """A screen from a Homeframe image: get online, find the server, show the
    code and a setup key on the agent's own page, and keep the adoption (and
    ask root to pin the key) only when the server proves it saw the setup key
    (setup.py)."""
    from hadash_agent import setup
    from hadash_agent.adopt import Adoption

    state = setup.SetupState()
    page = setup.serve(state)
    try:
        return setup.adopt_from_image(
            config.cache_dir,
            show=screen.show,
            notify=notify,
            stop=stop,
            adoption=adoption or Adoption,
            state=state,
            wifi=setup.WifiDesk(state),
            watch=setup.kiosk_watch(screen.kiosk, config.cache_dir),
        )
    finally:
        page.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
