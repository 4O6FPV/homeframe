"""Application context — the wired-up singletons, built once at startup.

Everything the request handlers need hangs off here and is reached via
`request.app.state.ctx`, so there are no import-time globals and tests can build
a context over a `tmp_path` without monkeypatching.

Note the single `HAClient` instance: FR-HA-2's "exactly one upstream HA
WebSocket" is enforced structurally here — there is one client, owned by the
context, and no code path constructs another.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any

from homeframe.alerts.engine import AlertEngine
from homeframe.alerts.house import HouseContracts
from homeframe.alerts.panel_watcher import PanelLivenessWatcher
from homeframe.alerts.watcher import AlertWatcher
from homeframe.auth.oidc import FlowSigner, OidcClient, OidcStore
from homeframe.auth.oidc_logout import COLLECTION as OIDC_LOGOUT_COLLECTION
from homeframe.auth.oidc_logout import OidcLogoutStore
from homeframe.auth.proxy_signin import ProxySignInStore
from homeframe.auth.sessions import SessionManager
from homeframe.auth.users import USERS_COLLECTION, USERS_SCHEMA_VERSION, UserStore
from homeframe.core import timezone
from homeframe.core.audit import AuditLog
from homeframe.core.dependency_status import StatusBoard
from homeframe.core.directives import DirectiveBus
from homeframe.core.forwarded import ProxyEvidence
from homeframe.core.logging import get_logger
from homeframe.core.panel_events import PanelEvents
from homeframe.core.ratelimit import RateLimiter
from homeframe.core.rooms import sync_rooms_from_areas
from homeframe.core.settings import Settings
from homeframe.frigate.client import FrigateClient
from homeframe.frigate.config import FrigateConfigStore
from homeframe.fully.bridge import FullyBridge
from homeframe.groceries.store import GroceryStore
from homeframe.ha import oauth
from homeframe.ha.client import HAClient
from homeframe.ha.config import CONFIG_COLLECTION, HA_SCHEMA_VERSION, HAConfigStore
from homeframe.ha.hooks import HaHookStore, legacy_renames
from homeframe.ha.registry import Registry
from homeframe.ha.rest import post_state
from homeframe.ha.service import ServiceCaller
from homeframe.ha.states import StateStore, screen_players
from homeframe.ha.templates import TemplateStore
from homeframe.kiosk.bridge import KioskBridge
from homeframe.kiosk.mqtt import KioskMqtt
from homeframe.kiosk.panel_assistant import HomeAssistantKiosks
from homeframe.mealie.client import Mealie
from homeframe.mealie.config import MealieConfigStore
from homeframe.media.subtitle_cache import SubtitleCache
from homeframe.media.wallwatch import WallWatchService
from homeframe.media.watch import WatchOrchestrator, WatchTargetStore
from homeframe.media.youtube import YouTubeService
from homeframe.models.dashboard import is_window_board
from homeframe.mqtt.bridge import MqttBridge
from homeframe.mqtt.config import MqttConfigStore
from homeframe.music.client import MusicAssistant
from homeframe.music.config import MusicConfigStore
from homeframe.overseerr.client import OverseerrClient
from homeframe.overseerr.config import OverseerrConfigStore
from homeframe.panels.battery import BatteryCare
from homeframe.panels.pairing import PairingBook
from homeframe.panels.tablet_presence import TabletCameraPresence
from homeframe.pictures import library as picture_library
from homeframe.pictures.immich import ImmichConfigStore
from homeframe.rules.camera import CameraRules
from homeframe.rules.engine import RuleEngine
from homeframe.rules.looking import WhoIsLooking
from homeframe.rules.outputs import HouseOutputs
from homeframe.rules.presence import PresenceResolver
from homeframe.rules.presence_switch import PresenceSwitchWatcher
from homeframe.rules.publish_watch import PublishWatch
from homeframe.rules.screen import ScreenScheduler
from homeframe.seasons.feeds import PlexFeeds
from homeframe.seasons.plex_rows import PlexRowsBuilder, downloads_from
from homeframe.seasons.requests import SeasonRequests
from homeframe.seasons.rows_source import PlexRowsSource
from homeframe.seasons.service import SeasonalRows, SeasonStore
from homeframe.storage.access import AccessStore
from homeframe.storage.alerts import AlertStore
from homeframe.storage.api_tokens import ApiTokenStore
from homeframe.storage.appearance import AppearanceStore
from homeframe.storage.dashboards import DashboardStore, ProfileStore
from homeframe.storage.found_hidden import HiddenFoundStore
from homeframe.storage.groups import GroupStore
from homeframe.storage.ignored import IgnoredStore
from homeframe.storage.invites import InviteStore
from homeframe.storage.json_store import JsonStore
from homeframe.storage.limits import CoverLimitStore
from homeframe.storage.network import NetworkStore
from homeframe.storage.panels import PanelStore
from homeframe.storage.people import PeopleStore
from homeframe.storage.rules import RuleStore
from homeframe.storage.screensavers import ScreensaverStore
from homeframe.storage.secrets import SecretStore
from homeframe.storage.setup_progress import SetupProgressStore
from homeframe.storage.where import WhereStore
from homeframe.themes.store import ThemeService
from homeframe.tv.connection import TvConnectionStore
from homeframe.tv.watch_link import TvWatchLink
from homeframe.where.service import WhereIsEveryone

log = get_logger(__name__)


@dataclass
class AppContext:
    settings: Settings
    secrets: SecretStore
    store: JsonStore
    users: UserStore
    sessions: SessionManager
    login_limiter: RateLimiter
    # Bounds the residual Argon2 pass of panel-token auth per client, for as
    # long as any panel still holds a legacy hash (see api/panels.py).
    panel_auth_limiter: RateLimiter
    # One-time QR enrollment codes (api/users mint, auth/router redeem).
    invites: InviteStore
    # Machine API tokens: the Home Assistant integration (api/integration.py).
    api_tokens: ApiTokenStore
    ha_config: HAConfigStore
    ha: HAClient
    registry: Registry
    states: StateStore
    templates: TemplateStore
    services: ServiceCaller
    profiles: ProfileStore
    dashboards: DashboardStore
    frigate_config: FrigateConfigStore
    frigate: FrigateClient
    stream_limiter: RateLimiter
    panels: PanelStore
    alerts: AlertStore
    alert_engine: AlertEngine
    screensavers: ScreensaverStore
    music: MusicAssistant
    music_config: MusicConfigStore
    mealie: Mealie
    mealie_config: MealieConfigStore
    # Meals to groceries: staples, aisle order and each list's aisles (groceries/).
    groceries: GroceryStore
    overseerr_config: OverseerrConfigStore
    immich_config: ImmichConfigStore
    tv_connection: TvConnectionStore
    # The TVs' seasonal Plex rows (seasons/): the seasons, the cached library, today's rows.
    seasons: SeasonalRows
    network: NetworkStore
    overseerr: OverseerrClient
    # Watch-on-TV (#111 follow-on): admin-authored targets and the server-side
    # power→app→wait→play chain. Server-side because the chain outlives any
    # one panel request's patience and must be single-flight per room.
    watch_targets: WatchTargetStore
    watch: WatchOrchestrator
    people: PeopleStore
    groups: GroupStore
    cover_limits: CoverLimitStore
    appearance: AppearanceStore
    themes: ThemeService
    setup_progress: SetupProgressStore
    ignored: IgnoredStore
    found_hidden: HiddenFoundStore
    audit: AuditLog
    directives: DirectiveBus
    rules: RuleStore
    engine: RuleEngine
    mqtt_config: MqttConfigStore
    mqtt: MqttBridge
    screens: ScreenScheduler
    access: AccessStore
    presence: PresenceResolver
    # Last, and defaulted, because a dataclass field with a default cannot
    # precede one without. Set immediately after construction in `build`: the
    # watcher needs the whole context, which does not exist until then.
    alert_watcher: AlertWatcher = None  # type: ignore[assignment]
    # Same shape as `alert_watcher`: needs the screen scheduler, which exists
    # only once the context does.
    fully: FullyBridge = None  # type: ignore[assignment]
    # Screens adopted with the kiosk app they already run (kiosk/): the
    # driver, and what it reads them through — the broker and Home Assistant.
    kiosks: KioskBridge = None  # type: ignore[assignment]
    kiosk_mqtt: KioskMqtt = None  # type: ignore[assignment]
    kiosk_ha: HomeAssistantKiosks = None  # type: ignore[assignment]
    # Same shape again: reads the resolver, the user store and the directive
    # bus, so it can only be built once the context holds all three.
    presence_switch: PresenceSwitchWatcher = None  # type: ignore[assignment]
    # Who's looking: Frigate's face recognition at a screen (rules/looking.py).
    looking: WhoIsLooking = None  # type: ignore[assignment]
    # The camera rule: someone at a camera, shown where people are (rules/camera.py).
    camera_rules: CameraRules = None  # type: ignore[assignment]
    # A tablet camera's "only when nobody is home" (panels/tablet_presence.py).
    tablet_presence: TabletCameraPresence = None  # type: ignore[assignment]
    # And again: it scans the panel store and pushes through the alert
    # watcher, both of which exist only once the context does.
    panel_liveness: PanelLivenessWatcher = None  # type: ignore[assignment]
    # Battery care for wall tablets (panels/battery.py): the charge band on a
    # smart plug, and the battery alerts. Needs the panel store, the state
    # store and the service caller, so it is built with the watchers.
    battery_care: BatteryCare = None  # type: ignore[assignment]
    # What each panel's page last said about itself on its heartbeat — the
    # mode it is following and the face it chose, whether somebody is using
    # it, its real viewport, the page on screen. In memory only: it is
    # refreshed every 30 s and a restart loses nothing a heartbeat will not
    # bring back, so it is not worth an fsync'd write per beat.
    browser_reports: dict = field(default_factory=dict)
    # Watches a publish land and rolls it back if walls start failing to
    # render it (rules/publish_watch.py). Built in `build`, where the
    # rollback can reach the dashboard store and the directive bus.
    publish_watch: PublishWatch = None  # type: ignore[assignment]
    # What happened to each panel, in order (core/panel_events.py).
    events: PanelEvents = None  # type: ignore[assignment]
    # Home Assistant's house_alert / display_request contracts (alerts/house.py).
    house: HouseContracts = None  # type: ignore[assignment]
    # A board's Home Assistant timer ringing the walls (alerts/ha_timers.py). Set at startup.
    ha_timers: Any = None
    # Homeframe's own calendars, weather and lists, for a house without Home
    # Assistant or beside it (standalone/hub.py); set in build().
    local: Any = None
    # The last screenshot of each panel, for the admin's remote view:
    # panel id -> (bytes, media type, ISO time). In memory; it is a view.
    screenshots: dict = field(default_factory=dict)
    # A wall screen's microphone, speaker and camera as its agent reports them,
    # its voice satellite's state, and the admin's last test with its still
    # (panels/av.py): panel id -> {devices, voice, test, still}. In memory.
    av: dict = field(default_factory=dict)
    # Look inside a screen (panels/support.py): its last device report, the
    # state of remote access (SSH) as its agent reports it, and who asked:
    # panel id -> {report, ssh, asked}. In memory; never a key or a password.
    support: dict = field(default_factory=dict)
    # Where is everyone (where/service.py) and its house-wide settings.
    where_settings: WhereStore = None  # type: ignore[assignment]
    # The TVs' Plex rows from the house's publisher and the Plex artwork they show
    # (seasons/feeds.py): what used to sit in Home Assistant's public www folder.
    plex_feeds: PlexFeeds = None  # type: ignore[assignment]
    # Who fills those rows, and Homeframe building them from Plex (seasons/rows_source.py).
    plex_rows: PlexRowsSource = None  # type: ignore[assignment]
    # Video on a capable wall screen itself (#234, media/wallwatch.py).
    wall_watch: WallWatchService = None  # type: ignore[assignment]
    # YouTube on wall screens (#265, media/youtube.py): the switch, the
    # household's own search key, the recent row.
    youtube: YouTubeService = None  # type: ignore[assignment]
    where: WhereIsEveryone = None  # type: ignore[assignment]
    # Screens waiting to be paired by code (panels/pairing.py). In memory: a
    # restart costs a waiting screen one new code, which it asks for itself.
    pairing: PairingBook = field(default_factory=PairingBook)
    # Photos sent from phones (api/photos.py), per user: ten in five minutes is
    # a family sharing an afternoon, not a phone stuck in a loop.
    photo_sends: RateLimiter = field(default_factory=lambda: RateLimiter(10, 300.0))
    # The house's optional Home Assistant scripts (ha/hooks.py). Built in `build`.
    ha_hooks: HaHookStore = None  # type: ignore[assignment]
    # Sign-in through a forward-auth proxy (auth/proxy_signin.py). Built in `build`.
    proxy_signin: ProxySignInStore = None  # type: ignore[assignment]
    # Sign in with your own identity provider (auth/oidc.py, #140). Built in
    # `build`. `oidc_client.transport` is where a test puts its fake provider.
    oidc: OidcStore = None  # type: ignore[assignment]
    oidc_client: OidcClient = field(default_factory=OidcClient)
    oidc_flows: FlowSigner = None  # type: ignore[assignment]
    oidc_logouts: OidcLogoutStore = None  # type: ignore[assignment]
    # Whether ntfy notifications are getting out (messages/delivery.py), for
    # Settings -> Integrations. Built in `build`.
    ntfy_health: Any = None
    # OAuth sign-in for MCP clients: the connected assistants, the clients and
    # the limits (automation/oauth.py, #71). Built in `build`.
    oauth: Any = None
    # The household report (opt-in, local; system/household_report.py).
    household_report: Any = None
    # Who may do what: kid, guest and simple profiles (permissions/,
    # docs/PERMISSIONS.md). Built in `build`; its check is `services.gate`.
    permissions: Any = None
    # Official weather alerts on the TVs (tv/weather_alerts.py, #240): the line
    # a TV that asked shows, and waking one that asked. Set when the TV
    # runtime is wired (tv/server.py); None without it.
    tv_weather: Any = None
    # What each optional dependency is doing, for the admin (core/dependency_status.py).
    status: StatusBoard = field(default_factory=StatusBoard)
    # What the forwarded-headers middleware saw of a proxy in front (core/forwarded.py).
    proxy_evidence: ProxyEvidence = field(default_factory=ProxyEvidence)

    @classmethod
    def build(cls, settings: Settings) -> AppContext:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        secret_store = SecretStore(settings.secrets_path, settings.key_path)
        store = JsonStore(settings.store_dir)
        # What Setup saved replaces the environment's network and sign-in
        # settings, before anything below reads them (storage/network.py).
        network = NetworkStore(
            store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION), settings
        )

        users = UserStore(
            store.collection(USERS_COLLECTION, current_version=USERS_SCHEMA_VERSION)
        )
        sessions = SessionManager(secret_store, settings.session_max_age_seconds)
        ha_config = HAConfigStore(
            store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION),
            secret_store,
        )

        frigate_config = FrigateConfigStore(
            store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION),
            secret_store,
        )
        frigate = FrigateClient(frigate_config)

        music_config = MusicConfigStore(
            store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION),
            secret_store,
        )
        # Credentials are read per call rather than captured, so reconfiguring
        # Music Assistant takes effect without a restart.
        music = MusicAssistant(music_config.credentials)

        mealie_config = MealieConfigStore(
            store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION),
            secret_store,
        )
        # Credentials per call, like Frigate and Music Assistant: re-pointing
        # Mealie in the admin takes effect without a restart.
        mealie = Mealie(mealie_config.credentials)
        groceries = GroceryStore(
            store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)
        )

        overseerr_config = OverseerrConfigStore(
            store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION),
            secret_store,
        )
        # Reads its config per request, like the Frigate client, so pointing
        # at a different Overseerr takes effect without a restart.
        overseerr = OverseerrClient(overseerr_config)
        immich_config = ImmichConfigStore(
            store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION),
            secret_store,
        )
        # The picture library reads Immich from here (pictures/library.py).
        picture_library.immich_config = immich_config
        tv_connection = TvConnectionStore(
            store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION),
            secret_store,
            ha_config,
            settings.tv_port,
        )
        seasons = SeasonalRows(
            SeasonStore(
                store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION), secret_store
            ),
            settings.data_dir / "cache",
            # The request tiles and Coming soon use the media center's Overseerr.
            requests=SeasonRequests(overseerr, lambda: overseerr_config.is_configured),
        )

        panels = PanelStore(store)
        audit = AuditLog(settings.data_dir / "audit.jsonl")
        directives = DirectiveBus()
        rules = RuleStore(store)

        mqtt_config = MqttConfigStore(
            store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION),
            secret_store,
        )
        # Built unconditionally with no transport. A deployment with no broker
        # is a supported deployment — every publish becomes a no-op rather
        # than a branch at each call site.
        mqtt = MqttBridge(panels, directives)

        profiles = ProfileStore(store)
        # Idempotent: installs the FR-B-2 presets on a fresh volume without
        # overwriting any the operator has since edited.
        profiles.seed_defaults()
        dashboards = DashboardStore(store)
        # Photographs live beside the JSON rather than inside it: a base64
        # blob in a record makes every unrelated read of that record 80KB.
        people = PeopleStore(store, settings.data_dir / "people")
        screensavers = ScreensaverStore(store)
        alerts = AlertStore(store)
        alert_engine = AlertEngine()
        groups = GroupStore(store)
        cover_limits = CoverLimitStore(
            store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)
        )
        ignored = IgnoredStore(
            store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)
        )
        appearance = AppearanceStore(
            store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)
        )
        setup_progress = SetupProgressStore(
            store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)
        )

        ha = HAClient(
            initial_backoff=settings.ha_reconnect_initial_seconds,
            max_backoff=settings.ha_reconnect_max_seconds,
            request_timeout=settings.ha_request_timeout_seconds,
        )
        registry = Registry(ha)
        states = StateStore(ha)
        templates = TemplateStore(ha)
        services = ServiceCaller(
            ha,
            max_calls=settings.service_call_max_per_minute,
            window_seconds=60.0,
        )
        # Resync the registry after every (re)connect, so an HA restart or a
        # rename never leaves the entity picker holding a stale snapshot, and
        # re-establish the scoped entity subscription so panels keep updating
        # across an HA restart without reconnecting themselves.
        # No TZ chosen: local time is Home Assistant's (core/timezone.py).
        ha.on_connect(timezone.follower(ha))
        ha.on_connect(registry.refresh)
        ha.on_connect(states.on_ha_connected)
        ha.on_connect(templates.on_ha_connected)

        context = cls(
            settings=settings,
            secrets=secret_store,
            store=store,
            users=users,
            sessions=sessions,
            invites=InviteStore(store),
            api_tokens=ApiTokenStore(store),
            # Per-instance, not module-global: two apps in one process (tests,
            # or a future multi-instance run) must not share a bucket.
            login_limiter=RateLimiter(
                max_events=settings.login_max_attempts,
                window_seconds=settings.login_window_seconds,
            ),
            # Twenty legacy verifies a minute per client is far more than
            # any real panel needs (one, once) and bounds a junk storm to
            # under a second of KDF work per minute, on the threadpool.
            panel_auth_limiter=RateLimiter(max_events=20, window_seconds=60.0),
            ha_config=ha_config,
            ha=ha,
            registry=registry,
            states=states,
            templates=templates,
            services=services,
            profiles=profiles,
            dashboards=dashboards,
            frigate_config=frigate_config,
            frigate=frigate,
            # Stream negotiation is cheap for us but expensive for go2rtc, so
            # a panel in a reconnect loop must not be able to hammer it.
            stream_limiter=RateLimiter(
                max_events=settings.stream_negotiations_per_minute, window_seconds=60.0
            ),
            panels=panels,
            alerts=alerts,
            alert_engine=alert_engine,
            screensavers=screensavers,
            music=music,
            music_config=music_config,
            mealie=mealie,
            mealie_config=mealie_config,
            groceries=groceries,
            overseerr_config=overseerr_config,
            immich_config=immich_config,
            tv_connection=tv_connection,
            seasons=seasons,
            network=network,
            overseerr=overseerr,
            watch_targets=WatchTargetStore(
                store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)
            ),
            watch=WatchOrchestrator(
                states, services, tvs=TvWatchLink(), plex=seasons.library,
            ),
            people=people,
            groups=groups,
            cover_limits=cover_limits,
            appearance=appearance,
            themes=ThemeService(
                store.collection("themes"),
                store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION),
            ),
            setup_progress=setup_progress,
            ignored=ignored,
            found_hidden=HiddenFoundStore(
                store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)
            ),
            audit=audit,
            directives=directives,
            rules=rules,
            engine=RuleEngine(states, panels, directives, service_caller=services),
            mqtt_config=mqtt_config,
            mqtt=mqtt,
            screens=ScreenScheduler(panels, states, directives, service_caller=services),
            access=AccessStore(
                store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)
            ),
            # Presence-resolved dashboards (#75): every serve path asks this
            # one object, and it rides the same state stream as the rule
            # engine — one upstream subscription, no polling.
            presence=PresenceResolver(
                states, dashboards, panels, directives, users=users, registry=registry
            ),
        )
        # A child's ok-to-wake clock (#136) shows on the screens in their room.
        context.screens.people = people.list
        context.proxy_signin = ProxySignInStore(
            store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)
        )
        context.oidc = OidcStore(
            store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION), secret_store
        )
        context.oidc_flows = FlowSigner(secret_store)
        # What the provider has ended (back-channel logout). Its own
        # collection: state, not settings. Empty on an install that never had one.
        context.oidc_logouts = OidcLogoutStore(
            store.collection(OIDC_LOGOUT_COLLECTION), settings.session_max_age_seconds
        )
        sessions.oidc_logouts = context.oidc_logouts
        from homeframe.integrations.model import MEMORY_COLLECTION
        from homeframe.messages.delivery import DeliveryHealth

        context.ntfy_health = DeliveryHealth(store.collection(MEMORY_COLLECTION))
        from homeframe.automation.oauth import OAuth

        context.oauth = OAuth(store, secret_store, audit=context.audit)
        context.users.listeners.append(context.oauth.user_changed)
        # A server that has just started asked no screen to restart yet
        # (core/asked_restarts.py keeps its markers in the process).
        from homeframe.core import asked_restarts

        asked_restarts.reset()
        # The household report (opt-in, local): the one the hooks count into.
        from homeframe.system import household_report

        context.household_report = household_report.for_context(context)
        household_report.bind(context.household_report)
        from homeframe.permissions.service import Permissions

        context.permissions = Permissions(
            context, store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)
        )
        services.gate = context.permissions.gate
        # Who used a guarded control from a shared screen (#150).
        services.witness = context.permissions.note_guarded
        # Each approved scene and script is checked as Home Assistant connects
        # and whenever its registries change (#65, permissions/scenes.py).
        ha.on_connect(context.permissions.scenes.schedule)
        registry.on_change(context.permissions.scenes.schedule)
        # After the context for the same reason as the Fully bridge below:
        # the MQTT screen commands route through the scheduler's applied-target
        # cache, and the scheduler was only just created.
        mqtt.attach_screens(context.screens)
        # And the rule engine, for the same reason: a rule's screen action
        # must land in the scheduler's cache or the next echo undoes it.
        context.engine.attach_screens(context.screens)
        # After the context for the same reason as the alert watcher: the
        # bridge reconciles against the screen scheduler's decision function,
        # which the constructor above only just created.
        context.fully = FullyBridge(
            panels, secret_store, directives, context.screens, mqtt
        )
        # Beside it, for every other kiosk app (kiosk/bridge.py). Built here for
        # the same reason: it reconciles against the scheduler's decision.
        context.kiosk_mqtt = KioskMqtt(mqtt)
        context.kiosk_ha = HomeAssistantKiosks(ha, registry, states, services)
        context.kiosks = _kiosk_bridge(context, secret_store)
        # Built after the context, because it needs the whole of it — the
        # registry to resolve "every lock" into ids, the state store to
        # subscribe to them, and the directive bus to push the result.
        context.alert_watcher = AlertWatcher(context)
        # Beside it, the watcher for the panels themselves: offline state used
        # to exist only as the admin pill, evaluated when somebody looked —
        # two dark panels went a week unnoticed. This one asks on a timer and
        # tells the log, Home Assistant and the alert engine.
        context.panel_liveness = PanelLivenessWatcher(context)
        context.battery_care = BatteryCare(context)
        context.house = HouseContracts(context)
        # Frigate's faces, heard on the bridge's broker connection once it is
        # up (`start_mqtt` attaches it under Frigate's topic prefix).
        context.looking = WhoIsLooking(context)
        # Beside it on the same connection: the camera rule. And the house-wide
        # rule actions (an alert, a note, the morning brief), which reach the
        # TVs and the house alerts, both of which exist only from here.
        context.camera_rules = CameraRules(context)
        context.engine.attach_outputs(HouseOutputs(context))
        # Where is everyone (where/): which room each person is in, for Home
        # Assistant, the rules (`person_in_room`) and the admin.
        context.plex_feeds = PlexFeeds(settings.data_dir / "cache" / "plex-feed", seasons.library)

        # Video on a capable wall screen itself (#234): its tier decides
        # whether it may, the same answer its page is given (panels/tiering.py).
        def _screen_tier(panel: Any) -> str:
            from homeframe.panels.tiering import tier_for_panel

            return tier_for_panel(context, panel)

        context.wall_watch = WallWatchService(
            panels=context.panels,
            directives=context.directives,
            plex=lambda: seasons.library,
            tier_of=_screen_tier,
            # Subtitle tracks read out of films, kept across restarts.
            shelf=SubtitleCache(settings.data_dir / "cache" / "subtitles"),
        )

        def _sound_rooms(panel: Any) -> bool:
            from homeframe.music.mode_link import screen_sound_of
            from homeframe.panels.av import is_wall

            return is_wall(panel) and screen_sound_of(context).enabled()

        context.wall_watch.sound_rooms = _sound_rooms

        def _youtube_on() -> bool:
            from homeframe.features import registry
            from homeframe.features.gates import FeatureGates
            from homeframe.media.youtube import FEATURE_ID

            gates = FeatureGates(
                store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)
            )
            return gates.enabled(registry.load().features[FEATURE_ID])

        context.youtube = YouTubeService(
            collection=store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION),
            secrets=secret_store,
            wall_watch=context.wall_watch,
            panels=context.panels,
            enabled=_youtube_on,
        )
        context.wall_watch.youtube = context.youtube

        # The same rows built here from that Plex (seasons/rows_source.py): a
        # publisher is optional. What is downloading comes from Overseerr.
        async def _downloads() -> list[dict[str, Any]]:
            if not overseerr_config.is_configured:
                return []
            return downloads_from(await overseerr.requests("processing", take=50))

        async def _post_state(entity_id: str, state: Any, attributes: dict[str, Any]) -> bool:
            return await post_state(ha_config, entity_id, state, attributes)

        context.plex_rows = PlexRowsSource(
            seasons.store,
            context.plex_feeds,
            PlexRowsBuilder(seasons.library, downloads=_downloads),
            hidden_path=settings.data_dir / "plex" / "hidden.json",
            publish_state=_post_state,
        )
        ha.on_connect(context.plex_rows.on_ha_connect)
        context.where_settings = WhereStore(
            store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)
        )
        context.where = WhereIsEveryone(context)
        context.ha_hooks = HaHookStore(
            store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)
        )
        context.engine.attach_where(context.where)

        def _rollback(dashboard_id: str, version: int) -> None:
            # Late import: the API module imports this one.
            from homeframe.api.dashboards import _push_reload

            # Never back onto a retired grid board: the runtime cannot lay one
            # out, so that "rollback" would blank the walls it meant to save.
            snapshot = context.dashboards.get_version(dashboard_id, version)
            if snapshot is None or not is_window_board(snapshot):
                return
            context.dashboards.rollback(dashboard_id, version)
            _push_reload(context, {dashboard_id})
            context.audit.record(
                actor="publish-watch", action="dashboard.auto_rollback", target=dashboard_id
            )

        context.publish_watch = PublishWatch(context.browser_reports, rollback=_rollback)

        context.events = PanelEvents(settings.data_dir / "events")

        def _observe(panel_id: str, directive: dict, delivered: int) -> None:
            keep = {k: directive[k] for k in ("state", "mode", "on", "percent", "dashboard_id",
                                              "page_id", "reason", "urgent") if k in directive}
            context.events.record(panel_id, "directive", type=directive.get("type"),
                                  delivered=delivered, **keep)

        context.directives.observer = _observe
        context.publish_watch.events = context.events
        # Re-resolved after every (re)connect, because "every lock" is answered
        # from the registry and the registry arrives *after* the watcher first
        # starts — by about 80ms on the live instance, which is enough to leave
        # it watching nothing forever. It is also how a lock installed this
        # afternoon starts being watched without a restart.
        ha.on_connect(context.alert_watcher.refresh)
        # Same reasoning for presence: "every person" is answered from the
        # registry, which arrives after the resolver first starts — and a
        # reconnect is when everyone's presence may have moved unseen.
        ha.on_connect(context.presence.refresh)
        # The live switch for signed-in phones subscribes from the same
        # registry-backed answer, so it re-resolves on the same edge.
        context.presence_switch = PresenceSwitchWatcher(context)
        ha.on_connect(context.presence_switch.refresh)
        # And the tablet cameras that stream only when nobody is home: a
        # reconnect is when the household may have left or come back unseen.
        context.tablet_presence = TabletCameraPresence(context)
        ha.on_connect(context.tablet_presence.refresh)
        # The same three, on the *other* edge: a registry change HA announces
        # while connected. "Every lock" and "every person" are answered from
        # the snapshot, so a lock installed this afternoon is watched within
        # a second or two of HA saying so, not at the next reconnect.
        registry.on_change(context.alert_watcher.refresh)
        registry.on_change(context.presence.refresh)
        registry.on_change(context.presence_switch.refresh)
        # Rooms are HA's areas (core/rooms.py): after the registry refresh on
        # every connect, and on every registry change HA announces.
        # Areas the guided setup was told to leave out stay out.
        def sync_rooms() -> list[str]:
            return sync_rooms_from_areas(panels, registry, skip=setup_progress.skipped_areas())

        ha.on_connect(sync_rooms)
        registry.on_change(sync_rooms)
        # A screen's own media player is said to be one in its state, whatever
        # the integration's version (ha/states.py `set_screen_players`, #242).
        def sync_screen_players() -> None:
            states.set_screen_players(screen_players(registry.snapshot.entities.values()))

        ha.on_connect(sync_screen_players)
        registry.on_change(sync_screen_players)
        # Where is everyone reads the rooms and the household, so it is
        # rebuilt after both (and holds its entities across a reconnect).
        ha.on_connect(context.where.reload)
        registry.on_change(context.where.reload)
        # The house's old Homeframe scripts become its hooks, once, as soon as
        # Home Assistant says which scripts it has (ha/hooks.py `adopt_legacy`).
        # From its script services, which is what a hook calls: a script's entity
        # id follows its alias (script.homeframe_action showed up as
        # script.tv_homeframe_one_press_action, 2026-11-01, and was missed), and a
        # YAML script without a unique id is not in the entity registry at all.
        async def adopt_hooks() -> None:
            if context.ha_hooks.exists():
                return
            try:
                services = await ha.send_command("get_services") or {}
            except Exception as exc:  # noqa: BLE001 - the next connect tries again
                log.info("ha_hooks_adopt_postponed", error=str(exc))
                return
            scripts = {f"script.{name}" for name in (services.get("script") or {})}
            context.ha_hooks.adopt_legacy(scripts, legacy_renames(_tv_configs()))

        ha.on_connect(adopt_hooks)

        # The token's user must be an administrator: the registry lists that rooms,
        # the entity picker and discovery read are refused otherwise. Checked at
        # Save (ha/client.py check_connection) and again on every connect, since a
        # user can be demoted after the token was made.
        async def check_admin() -> None:
            from homeframe.ha.client import NOT_ADMIN_MESSAGE

            try:
                user = await ha.send_command("auth/current_user")
            except Exception as exc:  # noqa: BLE001 - cannot tell: say nothing
                log.info("ha_admin_check_failed", error=str(exc))
                return
            if isinstance(user, dict) and user.get("is_admin") is False:
                context.status.report("home_assistant", "degraded", NOT_ADMIN_MESSAGE,
                                      fix="Make a new token as an administrator and save it "
                                      "under Connections.", help="home-assistant")
            else:
                context.status.ok("home_assistant", "Connected as an administrator.")

        ha.on_connect(check_admin)
        # The picture library reports Immich's state here (pictures/library.py).
        picture_library.status_board = context.status
        from homeframe.core.degraded_checks import register_checks

        register_checks(context)
        # Both edges of the Home Assistant socket, pushed to the glass. The
        # panel is told once in its hello and cannot notice the difference
        # afterwards — its own socket to *us* stays perfectly healthy while
        # every tile on it quietly ages.
        # The local sources answer before Home Assistant does (standalone/hub.py).
        from homeframe.standalone.hub import LocalSources
        from homeframe.standalone.store import StandaloneStore

        context.local = LocalSources(
            StandaloneStore(
                store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION),
                secret_store,
            ),
            house_appearance=context.appearance.get,
        )
        ha.local = context.local
        # A Nextcloud photo folder's account comes from the standalone hub.
        from homeframe.pictures import remote as picture_remote

        picture_remote.hub = context.local
        states.attach_local(context.local)
        context.local.on_sources_changed(context.refresh_local_registry)
        # Paperless-ngx documents with the household's inbox tag (#138).
        from homeframe.standalone import paperless

        context.local.on_tick(lambda: paperless.pull(context))
        # Severe and Extreme official weather alerts on the attention card (#62).
        # Before it, the alerts Home Assistant's own alert entities carry (#240).
        from homeframe.standalone.ha_alerts import Watch
        from homeframe.standalone.weather_alerts import Announcer

        context.local.on_tick(Watch(context).tick)
        context.local.on_tick(Announcer(context).tick)
        ha.on_connect(lambda: context.directives.ha_status(True))
        ha.on_disconnect(lambda: context.directives.ha_status(False))
        return context

    def users_with_pin(self) -> list[str]:
        """User ids that have a PIN set (FR-SEC-5).

        Each PIN is one account's (#239): a wall tells adults apart by it
        (chores/household.py `pin_adults`).
        """
        return [
            user_id
            for user_id in self.store.collection(USERS_COLLECTION).list_ids()
            if (user := self.users.get(user_id)) and user.pin_hash
        ]

    @property
    def is_first_run(self) -> bool:
        """No admin account yet → the setup wizard owns the UI (NFR-8)."""
        return not self.users.any_exist()

    async def start_rules(self) -> None:
        """Load persisted rules once HA is up (§6½)."""
        # Subscribe-only, so it is safe here before HA has authenticated: the
        # client re-issues it on every connect. This was never called from
        # anywhere, and the registry resynced only on reconnects.
        await self.registry.watch()
        # The scenes and scripts approved for Kid and Guest (#65): checked again
        # when Home Assistant reloads them, and every half hour.
        await self.permissions.scenes.start()
        await self.engine.start(self.rules.list())
        self.camera_rules.set_rules(self.rules.list())
        # And the per-panel screen schedule, which is a separate scheduler and
        # was for a long time a separate *unstarted* one.
        await self.screens.start()
        # Alerts subscribe to their own entities and push to panels, so they
        # need starting here too — the same omission the screen scheduler had.
        await self.alert_watcher.start()
        # Home Assistant's alert and display contracts (screens plan, Phase 2).
        await self.house.start()
        # And the panel liveness scan, which is the difference between offline
        # state that exists and offline state that is ever acted on.
        await self.panel_liveness.start()
        # And presence: person entities are watched only while some published
        # board has rules, and connected screens are moved when people are.
        await self.presence.start()
        # And the live switch, which is what tells an *open* signed-in phone
        # that its resolution moved — /panel only answers at open time.
        await self.presence_switch.start()
        # And the tablet cameras in "only when nobody is home".
        await self.tablet_presence.start()
        # And the Fully bridge — with no Fully devices registered it watches
        # nothing and its poll finds nothing, which is the supported case.
        await self.fully.start()
        # And the adopted kiosk apps: with none adopted, it listens for the
        # found list and its poll finds nothing to drive.
        self.kiosk_mqtt.start()
        await self.kiosks.start()
        # And where everyone is: it holds its own entities and ticks.
        await self.where.start()

    async def reload_rules(self) -> None:
        await self.engine.set_rules(self.rules.list())
        self.camera_rules.set_rules(self.rules.list())
        # An alert rule change alters *which* entities we watch, so the
        # subscription has to be re-resolved. Without this, a rule added for a
        # newly installed lock would never receive that lock's state.
        await self.alert_watcher.refresh()

    async def start_ha(self) -> None:
        """Bring up the upstream HA connection from stored config, if any."""
        # As a Home Assistant add-on with nothing set up, connect to this HA.
        if self.ha_config.adopt_supervisor():
            log.info("ha_connected_as_addon")
        connection = self.ha_config.get()
        # Signed in with Home Assistant: an access token from the refresh
        # token first, then kept fresh (ha/oauth.py).
        # If the first renewal fails (Home Assistant still starting), the loop
        # keeps trying and starts the client when it succeeds.
        if connection is not None and self.ha_config.auth == "oauth":
            renewed = await oauth.ACCESS.renew(self)
            oauth.ACCESS.keep_fresh(self)
            if renewed:
                return
        token = self.ha_config.get_token()
        if connection is None or token is None:
            log.info("ha_not_configured_yet")
            return
        self.ha.configure(connection.base_url, token)
        await self.ha.start()

    async def refresh_local_registry(self) -> None:
        """Tell the registry about the local sources' entities (the pickers
        find them), with or without Home Assistant."""
        try:
            self.registry.set_local(self.local.registry_entries(), self.local.states())
        except Exception as exc:  # noqa: BLE001 - the pickers catch up on the next change
            log.info("local_registry_refresh_failed", error=str(exc))

    def adopt_local_timezone(self) -> None:
        """No Home Assistant to ask: local time is the weather town's
        (core/timezone.py; an explicit TZ still wins)."""
        if self.ha_config.is_configured:
            return
        place = self.local.config().weather
        if place is not None and place.timezone:
            timezone.adopt(place.timezone)

    @property
    def house_answering(self) -> bool:
        """What a screen's "Home Assistant isn't answering" pill asks: with no
        Home Assistant set up there is nothing to be down (standalone)."""
        return self.ha.is_connected or not self.ha.is_configured

    def mode(self) -> str:
        """"standalone" or "full": what the admin and the screens adapt to.

        Home Assistant set up means full, whatever was answered; an answer of
        "no" means standalone; nobody answered and no Home Assistant reads as
        full too, so an install from before the question keeps every page."""
        if self.ha_config.is_configured:
            return "full"
        try:
            return "standalone" if self.local.mode() == "standalone" else "full"
        except Exception:  # noqa: BLE001
            return "full"

    async def stop_ha(self) -> None:
        await self.permissions.scenes.stop()
        await self.ha.stop()

    async def start_mqtt(self) -> None:
        """Connect the single broker connection, if one is configured.

        Optional by design: a deployment with no broker is a supported
        deployment. Everything the bridge publishes becomes a no-op rather than
        a branch at each call site.
        """
        connection = self.mqtt_config.get()
        if connection is None:
            log.info("mqtt_not_configured")
            return
        await self.stop_mqtt()

        from homeframe.mqtt.bridge import make_transport_factory

        # This loop: paho calls back from its own network thread, and the
        # bridge reaches the scheduler, the directive bus and every agent
        # socket's queue — none of them thread-safe.
        factory = make_transport_factory(
            connection, self.mqtt_config.get_password(), loop=asyncio.get_running_loop()
        )
        try:
            transport = factory(
                self.mqtt.on_connect, self.mqtt.on_message, self.mqtt.on_disconnect
            )
        except ImportError as exc:
            # A missing broker library must not take down startup or 500 a
            # config request: MQTT is the panel-entity surface, not the core.
            log.error("mqtt_library_missing", error=str(exc))
            return
        self.mqtt.attach(transport)
        self.mqtt.connect_error = None
        self.mqtt._prefix = connection.prefix  # noqa: SLF001
        # Before connecting, so the first on_connect subscribes Frigate's topics.
        self.looking.attach(self.mqtt, connection.frigate_prefix)
        self.camera_rules.attach(self.mqtt, connection.frigate_prefix)
        self.where.attach(self.mqtt, connection.frigate_prefix)
        try:
            transport.connect()
        except OSError as exc:
            # A broker that is down at boot is the common case — server and
            # broker often start together. paho retries on its own.
            log.warning("mqtt_connect_deferred", error=str(exc))
            self.mqtt.connect_error = str(exc)

    async def stop_mqtt(self) -> None:
        transport = getattr(self.mqtt, "_transport", None)
        if transport is not None and hasattr(transport, "disconnect"):
            try:
                transport.disconnect()
            except Exception as exc:  # noqa: BLE001
                log.warning("mqtt_disconnect_failed", error=str(exc))
        self.mqtt.attach(None)
        self.mqtt.connected = False


def _tv_configs() -> list[dict[str, Any]]:
    """Every TV's stored config, for the hooks' one-time adoption; none without a TV store."""
    try:
        from homeframe.tv import store as tv_store

        return [json.loads(row["config"] or "{}") for row in tv_store.q("select config from tvs")]
    except Exception:  # noqa: BLE001 - no TV side on this server
        return []


def _kiosk_bridge(context: AppContext, secret_store) -> KioskBridge:
    from homeframe.kiosk import apps as kiosk_apps
    from homeframe.kiosk.adopt import adapter_for_panel

    def on_broker(panel) -> bool:
        app = kiosk_apps.get(panel.kiosk_app)
        return bool(
            app and app.transport == "mqtt" and panel.kiosk_ref
            and not panel.kiosk_ref.startswith("rest:")
        )

    def follow(panel) -> None:
        if on_broker(panel):
            context.kiosk_mqtt.follow(panel.kiosk_app, panel.kiosk_ref)

    def unfollow(panel) -> None:
        if on_broker(panel):
            context.kiosk_mqtt.unfollow(panel.kiosk_ref)

    return KioskBridge(
        context.panels,
        secret_store,
        context.directives,
        context.screens,
        context.mqtt,
        adapter_for=lambda panel: adapter_for_panel(context, panel),
        follow=follow,
        unfollow=unfollow,
    )
