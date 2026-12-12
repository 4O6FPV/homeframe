"""Environment-driven configuration.

Only *deployment* config lives here (paths, bind address, cookie policy).
Secrets the user supplies at runtime — the HA long-lived token, Frigate and
MQTT credentials — are NOT read from env into this object: they live in the
encrypted secret store (`homeframe.storage.secrets`) so they can be rotated from
the setup wizard without a redeploy, and so they never sit in a process
environment that shows up in `docker inspect` or a crash dump (FR-SEC-3).

The one exception is HOMEFRAME_SECRET_KEY_FILE, which points at the key that
*decrypts* that store — a location, not a secret.

Every field is read from HOMEFRAME_<FIELD>, and — because the project was
called hadash and installed servers still set them — from HADASH_<FIELD> when
the new name is not set (`settings_customise_sources`; core/env.py is the same
rule for the few direct os.environ reads).
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import (
    BaseSettings,
    DotEnvSettingsSource,
    EnvSettingsSource,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from homeframe.core.env import LEGACY_PREFIX, PREFIX


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix=PREFIX,
        env_file=".env",
        extra="ignore",
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """HOMEFRAME_* first, then the legacy HADASH_* (earlier sources win)."""
        env_file = settings_cls.model_config.get("env_file")
        return (
            init_settings,
            env_settings,
            EnvSettingsSource(settings_cls, env_prefix=LEGACY_PREFIX),
            dotenv_settings,
            DotEnvSettingsSource(settings_cls, env_file=env_file, env_prefix=LEGACY_PREFIX),
            file_secret_settings,
        )

    # --- paths -------------------------------------------------------------
    data_dir: Path = Field(
        default=Path("/data"),
        description="Root for all persisted state: secrets, dashboards, profiles, rules.",
    )

    # --- server ------------------------------------------------------------
    host: str = "0.0.0.0"  # noqa: S104 - container-internal; exposure is the compose/proxy's call
    port: int = 8080
    # The TVs' LAN listener (the old TV hub, folded in — homeframe/tv). 0 is off:
    # only the server the TVs point at (192.0.2.10:8520) opens it.
    tv_port: int = 0
    # Home Assistant ingress (the add-on's admin inside Home Assistant): the port
    # the Supervisor assigned, read at start (homeframe/addon.py); 0 = none.
    ingress_port: int = 0
    # The application id this install's TVs ran the TV app under before
    # `app.homeframe.tv`, if any: an update moves them off it (tv/migrate.py).
    # Empty (the default): no TV has an earlier build to move from.
    tv_legacy_package: str = ""
    # Voice search (voice/listen.py): "host:port" of the house's Wyoming
    # speech-to-text when it takes a `search-listen` event, which makes the next
    # listen short (ends at the first pause, or in seconds with nothing said)
    # and keeps nothing of it: no recording, no voice-ID learning. Empty (the
    # default): the speech-to-text is not told, and a listen that never ends is
    # stopped by the watchdog instead.
    voice_search_stt: str = ""
    log_level: Literal["debug", "info", "warning", "error"] = "info"
    log_format: Literal["json", "console"] = "json"
    # The read-only demo (demo/, docs/DEMO.md): every change through the API is
    # refused with a message saying so, except signing in and out. The demo's
    # own seeder presents `demo_seed_key` (made fresh at each start, never
    # shown) to set the house up. Off everywhere but a hosted demo.
    demo_readonly: bool = False
    demo_seed_key: str = ""

    # --- session / cookies -------------------------------------------------
    session_cookie_name: str = "hadash_session"
    session_max_age_seconds: int = 60 * 60 * 24 * 14  # 14 days
    # Set true when served over HTTPS (FR-SEC-4). Left false by default so a
    # first-run bare-HTTP LAN setup can actually log in; the deploy docs and
    # the setup wizard both flag turning it on behind TLS.
    cookie_secure: bool = False

    # --- reverse proxy -----------------------------------------------------
    # Proxy addresses whose X-Forwarded-* headers are believed, comma-separated
    # (e.g. "192.0.2.10"). Empty (the default) means forwarded headers are
    # ignored entirely, which is correct for a directly-exposed port: the
    # header is attacker-supplied there. Behind NPM it must name the proxy, or
    # every request classifies as the proxy's address — and the login limiter
    # keys on `{ip}:{username}` (auth/router.py), so one stranger's ten bad
    # passwords for a username would lock that account's remote login for the
    # whole house. Consumed by `__main__.py`, not by request handlers: uvicorn
    # rewrites `request.client` and the URL scheme before the app sees them,
    # so nothing downstream needs to know a proxy exists.
    trusted_proxy_ips: str = ""

    @property
    def trusted_proxy_ips_list(self) -> list[str]:
        return [ip.strip() for ip in self.trusted_proxy_ips.split(",") if ip.strip()]

    # The names this server answers to, comma-separated and without ports —
    # e.g. "192.0.2.71,homeframe.local,screens.example.com" (a leading
    # `*.` matches a whole domain). Set, it is the Host allow-list
    # (`TrustedHostMiddleware`: anything else is 400) and the list a WebSocket
    # Origin is held to (`ws_origin_allowed`). Empty (the default) accepts any
    # Host and compares Origin against it, which a DNS rebinding defeats; the
    # gap is logged at boot as `allowed_hosts_unset`. Shipped unset because a
    # wrong list refuses every wall panel and the proxy's forwarded Host in
    # one go — set it after confirming the names in the server's
    # log (`docker logs homeframe`), and include every one the agents' server URL uses.
    allowed_hosts: str = ""

    @property
    def allowed_hosts_list(self) -> list[str]:
        hosts = []
        for raw in self.allowed_hosts.split(","):
            host = raw.strip().lower()
            if not host:
                continue
            # `TrustedHostMiddleware` asserts on any other wildcard shape; a
            # typo there must not take the server down with every wall on it.
            if "*" in host[1:] or (host.startswith("*") and not host.startswith("*.")):
                continue
            hosts.append(host)
        return hosts

    # --- rate limiting (FR-SEC-7) ------------------------------------------
    login_max_attempts: int = 10
    login_window_seconds: float = 300.0
    # Per-panel service-call ceiling: a wedged kiosk must not be
    # able to spam Home Assistant. Generous enough for drag-to-dim, which
    # debounces to ~6-7 calls/second at worst.
    service_call_max_per_minute: int = 120
    # WebRTC/MSE negotiations per panel per minute. Generous enough for a
    # dashboard of tiles all starting at once, tight enough that a flapping
    # panel cannot pin go2rtc.
    stream_negotiations_per_minute: int = 60

    # --- home assistant ----------------------------------------------------
    ha_reconnect_initial_seconds: float = 1.0
    ha_reconnect_max_seconds: float = 30.0  # FR-HA-2: reconnect within 30s
    ha_request_timeout_seconds: float = 10.0

    # --- static assets -----------------------------------------------------
    # Where the built panel runtime lives. Defaults to the package-relative
    # path Vite writes to in development; the container overrides it because
    # the bundle is built in a separate image stage and copied in.
    runtime_dir: Path | None = None
    admin_dir: Path | None = None
    # Where operator-supplied widget plugins are dropped (FR-W-16). Lives on
    # the data volume rather than in the image, so adding a widget does not
    # require rebuilding the container.
    plugins_dir: Path | None = None

    @property
    def resolved_runtime_dir(self) -> Path:
        if self.runtime_dir is not None:
            return self.runtime_dir
        return Path(__file__).resolve().parent.parent / "web" / "runtime"

    @property
    def resolved_admin_dir(self) -> Path:
        if self.admin_dir is not None:
            return self.admin_dir
        return Path(__file__).resolve().parent.parent / "web" / "admin"

    @property
    def resolved_plugins_dir(self) -> Path:
        if self.plugins_dir is not None:
            return self.plugins_dir
        return self.data_dir / "plugins"

    # --- presence / viewer resolution (#75) --------------------------------
    # CIDRs whose addresses count as "local" for presence rules and for the
    # anonymous guest fallback — e.g. "192.168.1.0/24,10.0.0.0/8". Deployment
    # config rather than a stored record because it describes the network the
    # server sits on, not the household. Empty (the default) means the
    # local/remote signal is *unknown*: `network:` rules never match and no
    # anonymous phone is ever served, which is exactly the pre-#75 behavior.
    trusted_local_cidrs: str = ""

    @property
    def trusted_local_networks(self) -> list:
        import ipaddress

        networks = []
        for raw in self.trusted_local_cidrs.split(","):
            raw = raw.strip()
            if not raw:
                continue
            try:
                networks.append(ipaddress.ip_network(raw, strict=False))
            except ValueError:
                # A typo'd CIDR must not take the server down; it is skipped,
                # which fails toward "unknown" — the side that serves nothing
                # it should not.
                continue
        return networks

    # --- embedding (FR-SEC-6) ----------------------------------------------
    # Hosts the iFrame widget may embed. Server-owned rather than per-dashboard
    # so a dashboard author (or a tampered dashboard JSON) cannot widen it.
    # Comma-separated, e.g. "plex.lan:32400,music.lan".
    allowed_embed_hosts: str = ""

    # Networks besides the server's own and its screens' that "Found on your
    # network" looks on directly (provision/sweep.py): private, /22 or
    # smaller, at most four. Usually set in Setup → Network.
    scan_cidrs: str = ""

    # Push notifications to the Homeframe app on an iPhone or iPad, through
    # Apple Push Notification service (messages/apns.py). Off unless all of
    # the key file (the .p8 of an APNs key), its key id and the Apple Developer
    # team id are set; the topic is the app's bundle id.
    apns_key_file: Path | None = None
    apns_key_id: str = ""
    apns_team_id: str = ""
    apns_topic: str = "app.homeframe.ios"

    @property
    def allowed_embed_hosts_list(self) -> list[str]:
        return [host.strip() for host in self.allowed_embed_hosts.split(",") if host.strip()]

    @property
    def secrets_path(self) -> Path:
        return self.data_dir / "secrets.enc"

    @property
    def key_path(self) -> Path:
        return self.data_dir / "secret.key"

    @property
    def store_dir(self) -> Path:
        return self.data_dir / "store"


@lru_cache
def get_settings() -> Settings:
    return Settings()
