"""Entry point: `python -m homeframe`.

Kept separate from `app.py` so the app factory stays importable by tests and by
`uvicorn homeframe.app:create_app --factory` without starting a server.
"""

from __future__ import annotations

import uvicorn

from homeframe import addon
from homeframe.core.settings import get_settings
from homeframe.storage.network import apply as apply_network
from homeframe.storage.network import load_saved


def main() -> None:
    settings = get_settings()
    # The add-on listens on the ports set in Home Assistant (homeframe/addon.py).
    addon.apply(settings)
    # Setup's saved proxy (storage/network.py) replaces the environment's; uvicorn
    # is configured before the app exists, so it is read here directly.
    apply_network(settings, load_saved(settings.store_dir))
    # Forwarded headers are applied inside the app (core/forwarded.py), which
    # keeps the socket's own peer for proxy sign-in to check; uvicorn's copy
    # is switched off so they are never applied twice, or from anybody else.
    # Only a proxy named in the settings is believed, and only from that
    # address: a directly-exposed port cannot be fed a forged client address.
    # With one named, the login limiter and the audit log see the phone's
    # address instead of NPM's — otherwise one attacker's ten bad passwords
    # lock a username out for everyone.
    proxy_kwargs = {"proxy_headers": False}
    main_config = dict(
        host=settings.host,
        port=settings.port,
        # Structlog owns formatting; uvicorn's own config would emit a second,
        # differently-shaped log stream (NFR-8 "structured logs").
        log_config=None,
        access_log=False,
        # One worker: the rate limiter and the single HA WS connection are
        # per-process. Scaling out needs shared state first (see FR-HA-2).
        workers=1,
        **proxy_kwargs,
    )
    if not settings.tv_port and not settings.ingress_port:
        uvicorn.run("homeframe.app:create_app", factory=True, **main_config)
        return

    # The TVs' LAN listener beside the main app, in the same process, as the
    # hub ran it: the admin's TV routes and the TVs' sockets share the live
    # connections (homeframe/tv/pubsub.py). Its app carries the TV routes and
    # nothing else, so the port the TVs reach exposes no admin surface.
    # As the add-on, the same main app also listens on the port Home
    # Assistant's ingress uses (auth/ingress.py believes its headers only from
    # the Supervisor's address).
    import asyncio

    from homeframe.app import create_app
    from homeframe.tv.server import create_tv_app

    main_config.pop("workers")
    app = create_app()
    servers = [uvicorn.Server(uvicorn.Config(app, **main_config))]
    if settings.ingress_port:
        servers.append(uvicorn.Server(uvicorn.Config(
            # The main listener runs the app's startup and shutdown; this one
            # only serves it.
            app, **{**main_config, "port": settings.ingress_port, "lifespan": "off"},
        )))
    if settings.tv_port:
        servers.append(uvicorn.Server(uvicorn.Config(
            create_tv_app(), host=settings.host, port=settings.tv_port,
            log_config=None, access_log=False, ws_ping_interval=20,
        )))

    async def serve() -> None:
        await asyncio.gather(*(server.serve() for server in servers))

    asyncio.run(serve())


if __name__ == "__main__":
    main()
