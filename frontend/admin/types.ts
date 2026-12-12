/**
 * Types mirroring the backend's persisted shapes.
 *
 * Hand-written rather than generated: the backend is the source of truth and
 * these are asserted against it by the e2e round-trip, so a drift shows up as a
 * failing test rather than as a type that quietly lies.
 */

export type Orientation = 'landscape' | 'portrait';
export type DeviceClass = 'pi-hdmi' | 'phone' | 'tablet' | 'tv' | 'other';
export type DashboardType = 'standard' | 'screensaver' | 'floorplan';
export type ActionType =
  | 'toggle'
  | 'more-info'
  | 'call-service'
  | 'navigate'
  | 'url'
  | 'none';

export interface GridSpec {
  columns: number;
  row_height: number;
  gap: number;
}

export interface SafeAreaInsets {
  top: number;
  right: number;
  bottom: number;
  left: number;
}

export interface DeviceProfile {
  id: string;
  name: string;
  width: number;
  height: number;
  orientation: Orientation;
  scale: number;
  /**
   * The screen's physical diagonal, and the touch minimum the server derives from
   * it — 9mm of glass whatever the pixel density, so a 7in and a 15in panel get
   * genuinely different answers from identical dimensions.
   *
   * Absent from this type until now, which mattered more than it looks: the layout
   * that decides how many rows a tab strip needs reads `touch_min_px` and falls back
   * to `44 * scale` without it. So the builder was quietly using the stand-in — a
   * number that is only right on a panel whose scale somebody tuned by eye — while
   * the panel used the real one, and the two disagreed about where the board starts.
   *
   * Optional because a profile may not declare a diagonal; the fallback is then
   * correct rather than accidental.
   */
  diagonal_inches?: number | null;
  touch_min_px?: number | null;
  /** The deepest priority band this screen renders — the ladder's cap (#99). */
  max_band?: number;
  grid: GridSpec;
  safe_area: SafeAreaInsets;
  device_class: DeviceClass;
  /** Resolved by the server from `device_class`; the panel may still step down. */
  performance_tier?: string;
  resolved_tier?: string;
  schema_version: number;
}

export interface ActionConfig {
  action: ActionType;
  entity_id?: string | null;
  service?: string | null;
  service_data?: Record<string, unknown>;
  target?: Record<string, unknown>;
  navigation_path?: string | null;
  url?: string | null;
  confirm?: boolean;
  confirm_text?: string | null;
  require_pin?: boolean;
}

/**
 * Explicit gesture overrides. An absent action means "let the widget decide" —
 * which is a real third state, not a missing value: the light tile maps hold to
 * its dimmer, and can only do that when nothing has claimed the gesture.
 */
export interface WidgetActions {
  tap?: ActionConfig | null;
  hold?: ActionConfig | null;
  double_tap?: ActionConfig | null;
}

export interface VisibilityCondition {
  entity_id: string;
  state?: string | null;
  state_not?: string | null;
  attribute?: string | null;
}

export interface WidgetInstance {
  id: string;
  type: string;
  x: number;
  y: number;
  w: number;
  h: number;
  z: number;
  config: Record<string, unknown>;
  actions: WidgetActions;
  visibility: VisibilityCondition[];
  /**
   * What an `auto` page uses instead of x/y/w/h: how much this card matters,
   * and the smallest shape it can still do its job in. The panel packs by band
   * into whatever grid its own profile gives it.
   */
  priority?: number;
  min_w?: number | null;
  min_h?: number | null;
  /**
   * Which of the board's phases this card appears in.
   *
   * Absent means "every phase except night" — a card nobody has thought about
   * must not appear on the screen whose whole point is that it is nearly empty.
   * Marking the three or four cards that earn their place at 2am *is* the night
   * screen; there is no second layout to keep in step.
   */
  phases?: Phase[] | null;
  /**
   * Where this card sits in a phase that rearranges rather than merely hides —
   * a `grid` page's night screen is a different, smaller arrangement of the
   * same cards. Keyed by phase; absent means the authored cell.
   */
  phase_layout?: Record<string, { x?: number; y?: number; w?: number; h?: number }> | null;
}

export interface Page {
  id: string;
  name: string;
  icon?: string | null;
  /**
   * `fixed` places cards where they were dragged; `auto` ranks and packs;
   * `grid` is a v2 board — a declared rectangle whose rows divide the screen,
   * authored board-relative and offset under the chrome by the renderer.
   */
  layout?: 'fixed' | 'auto' | 'grid';
  /**
   * The grid a `grid` page is authored against — the tab's own columns and the
   * row count its cards fill. Absent columns fall
   * back to the profile's; rows are required on a `grid` page by the backend.
   * Carried here so the editor's canvas can size its rows the way the panel
   * does — the rows divide the glass — rather than drawing the profile's pixel
   * row height and calling it a preview.
   */
  grid_columns?: number | null;
  grid_rows?: number | null;
  /** The smaller grid a rearranging phase uses instead — the bedroom's 4×5 night. */
  phase_grid?: Record<string, { columns?: number | null; rows?: number | null }> | null;
  widgets: WidgetInstance[];
}

export type NightMode = 'auto' | 'day' | 'night';

/** The three states of one surface, in the order a day runs. */
export type Phase = 'day' | 'evening' | 'night';

/**
 * One outlined control on the night face.
 *
 * A full action rather than an entity, so the confirmation or PIN that guards a
 * lock still applies — a shortcut here would be a way to unlock a door from a
 * screensaver without one.
 */
export interface NightButton {
  label: string;
  entity_id: string;
  action: Record<string, unknown>;
}

/**
 * The band across the top of every board — see `models/dashboard.Chrome`.
 *
 * Chrome is supplied by the layout resolver rather than authored per page, so
 * this is configuration for something that already exists rather than a switch
 * that turns it on.
 */
export interface ChromeConfig {
  /** A board may decline: a floorplan or a photo wall is one composed image. */
  enabled?: boolean;
  /** Scene entities offered as chips in the band. */
  scenes?: string[];
  /** Where "78° clear" comes from; absent, the first `weather.` entity. */
  weather_entity?: string | null;
}

/** What the panel shows at rest, and which alerts this dashboard cares about. */
export interface Ambient {
  weather?: string | null;
  /**
   * The room's own thermometer, shown beside the outdoor one. Does NOT
   * auto-detect: this house has dozens of temperature sensors and the first
   * found is as likely to be a freezer as a room.
   */
  inside?: string | null;
  people: string[];
  /**
   * "What is next" on the resting screen. Deliberately does NOT auto-detect,
   * unlike weather and people: a house with sixteen `calendar.` entities has
   * fourteen that are sports fixtures and moon phases, so guessing shows the
   * wrong thing on every unconfigured board.
   */
  calendars?: string[];
  alerts: boolean;
  /** Empty means every rule — the unconfigured default, not a selection of none. */
  alert_rules: string[];
  /** What the night face offers. Four at most — a fifth is one nobody finds. */
  night_buttons?: NightButton[];
}

export interface Background {
  // `album`: the screen's screensaver photos (Screensavers); `image` is the
  // retired single-picture background, kept so older boards still read.
  kind: 'solid' | 'gradient' | 'image' | 'camera' | 'album';
  value: string;
  blur: number;
  dim: number;
  // `album` only: minutes each photo stays (0 = never changes, 0–1440);
  // null/absent follows the screen's screensaver pace.
  rotate_minutes?: number | null;
  night_variant?: Background | null;
}

/** The household shapes a presence rule can name without naming people (#75). */
export type HouseholdShape = 'anyone_home' | 'nobody_home' | 'everyone_home';
export type NetworkSide = 'local' | 'remote';

/**
 * One presence rule's selectors, AND-combined; an absent field does not
 * constrain, and an empty `when` is an explicit default row.
 */
export interface PresenceWhen {
  /** WHO is asking — a `person.*` entity; matches only that signed-in viewer. */
  viewer?: string | null;
  /** Whether the person asking is themselves home. */
  viewer_home?: boolean | null;
  /** All of these must be home. */
  persons_home?: string[];
  /** All of these must be away. */
  persons_away?: string[];
  household?: HouseholdShape | null;
  network?: NetworkSide | null;
}

/**
 * One row of a dashboard's audience table: when this, serve that (#75).
 * Document order is the precedence — the first matching row wins.
 */
export interface PresenceRule {
  enabled?: boolean;
  when: PresenceWhen;
  dashboard_id: string;
}

/** "Only show when…" for one tile (#121, src/core/arrange.js). Every gate set must hold. */
export interface TileWhen {
  /** A time window, HH:MM in the screen's own time; `after` past `before` runs through midnight. */
  after?: string | null;
  before?: string | null;
  /** home: one of `people` is home; room: one of `sensors` says someone is in `room`. */
  presence?: 'home' | 'room' | null;
  people?: string[];
  sensors?: string[];
  room?: string | null;
  /** An entity's state, any case; `invert`: anything else. */
  entity?: string | null;
  state?: string | null;
  invert?: boolean;
}

export type TileSize = 's' | 'm' | 'l';

export interface TileArrange {
  size?: TileSize | null;
  pinned?: boolean;
  hidden?: boolean;
  when?: TileWhen | null;
}

/** One arrangement of a board's generated tiles, by tile key (#121). */
export interface ArrangeLayer {
  order: string[];
  tiles: Record<string, TileArrange>;
  /** Tiles shown a second time (#149): a copy's own key → the key of the tile it shows again. */
  copies?: Record<string, string>;
}

/** The screen shapes that can have an arrangement of their own (#149, src/core/arrange.js `SHAPES`). */
export type ArrangeShape = 'phone' | 'tablet' | 'tv';

/** A board's own arrangement, and each shape's own in place of it (#149). */
export interface Arrange extends ArrangeLayer {
  /** A phone's or a TV's own arrangement, whole, in place of the board's; a shape not named draws the board's. */
  shapes?: Partial<Record<ArrangeShape, ArrangeLayer>>;
}

/** What a tile's rule can name for one board (`GET /api/dashboards/{id}/arrange`). */
export interface ArrangeContext {
  people: { entity_id: string; name: string }[];
  rooms: { id: string; name: string; sensors: string[] }[];
}

/** One custom tile on a board (#42, backend models/dashboard.py `CustomTilePlacement`). */
export interface CustomTilePlacement {
  id: string;
  /** The installed tile, and the exact content this board approved. */
  tile: string;
  hash: string;
  label: string;
  /** The tile's entity name -> the entity an admin chose for it. */
  entities: Record<string, string>;
  /** The tile's entity name -> the actions an admin approved on it. */
  actions: Record<string, string[]>;
}

export interface Dashboard {
  id: string;
  name: string;
  profile_id: string;
  type: DashboardType;
  theme?: string | null;
  /** When this dashboard considers it night — palette and background both follow. */
  night_mode?: NightMode;
  /**
   * Which phases this board actually uses, and the whole night tier's gate.
   *
   * The set is the mechanism and its size does the work: one entry pins the
   * board, several and the schedule picks among *those* and never a phase the
   * room has turned off. This type omitted it, which is why the admin could not
   * author it, which is why `resolvePhase` could never return `night` on any
   * board in the house — the entire authored-night system was dead behind a
   * missing field. Round-tripping survived only by `structuredClone` accident.
   */
  phases?: Phase[];
  /**
   * The room's own light sensor, as the phase's second opinion. It can only
   * *hold* a board in day — a bright room keeps the light palette after sunset
   * — never push it into evening while the clock says day.
   */
  ambient_light_entity?: string | null;
  background: Background;
  chrome?: ChromeConfig;
  ambient?: Ambient;
  /** Whether the now-playing bar stays up while a speaker is merely paused. */
  dock_while_paused?: boolean;
  /** The bar is on by default; a board opts out, not in. */
  dock_enabled?: boolean;
  /**
   * Whether walls showing this board may add, change and delete events on its
   * calendars (those Home Assistant lets change). Off by default; a signed-in
   * phone always may.
   */
  calendar_edits?: boolean;
  /** Calendars this board's screens hide at first (#57); a tap on the legend shows them again. */
  calendar_hidden?: string[];
  /** The board's own speakers. The dock's scope and the music face's scope
   *  were never two questions (`boardPlayers`, src/pages/music.js), and the
   *  builder needs it to know whether a preview shows a band at all (D1). */
  media_players?: string[];
  /** Which players the dock should prefer. Empty keeps the derivation. */
  dock_players?: string[];
  /** Who sees this board instead of what — empty means everyone sees this one. */
  presence_rules?: PresenceRule[];
  /** The household's arrangement of the window's tiles (#121); null: as generated. */
  arrange?: Arrange | null;
  /** Custom tiles placed on this board (#42): each pinned to a content hash, with what an admin gave it. */
  custom_tiles?: CustomTilePlacement[];
  pages: Page[];
  version: number;
  /** Increments on every write; used for optimistic concurrency. */
  revision: number;
  updated_at: string;
  schema_version: number;
}

export interface EntityInfo {
  entity_id: string;
  domain: string;
  name: string;
  area_id: string | null;
  area_name: string | null;
  device_id: string | null;
  device_name: string | null;
  device_class: string | null;
  unit_of_measurement: string | null;
  icon: string | null;
  entity_category: string | null;
  disabled: boolean;
  hidden: boolean;
}

export interface AreaInfo {
  area_id: string;
  name: string;
  floor_id: string | null;
}

export interface FrigateCamera {
  name: string;
  enabled: boolean;
  streams: { label: string; stream: string }[];
  default_stream: string | null;
  substream: string | null;
  live_height: number | null;
  has_audio: boolean;
  /** What the household calls it (Connections → Camera names), else Frigate's name, readable. */
  label?: string;
}

/**
 * Provisioning — mirrors `homeframe/provision`.
 *
 * The credential fields are the reason this is its own type rather than an
 * inline shape: they go out on the wire and are never stored, on either side.
 * The server uses them for the length of one request and drops them, and
 * nothing in the admin keeps them past the form being closed.
 */
export interface ProvisionCredentials {
  host: string;
  user: string;
  port?: number;
  password?: string;
  key_path?: string;
  /** A private key pasted into the guide: used for one request, never kept. */
  private_key?: string;
  /** Sign in with this server's own key, which the guide's sign-in step put on the Pi. */
  use_server_key?: boolean;
}

/** `POST /api/provision/find`: is a Pi by that name or address on the network yet? */
export interface FindResult {
  name: string;
  found: boolean;
  address: string;
  /** Something answers on port 22 (SSH was turned on in Imager). */
  ssh: boolean;
  banner: string;
}

/** `POST /api/provision/sign-in`: the password was used once, to leave this server's key. */
export interface SignInResult {
  host: string;
  user: string;
  key_installed: boolean;
  can_sudo: boolean;
  /** Admin rights without a prompt had to be arranged (Raspberry Pi OS usually has them). */
  sudo_granted: boolean;
  /** Never seen before: its identity was just recorded. */
  first_contact: boolean;
}

/** One of an install's steps, ticked from the installer's own markers (provision/stages.py). */
export interface InstallStage {
  id: string;
  label: string;
  state: 'waiting' | 'running' | 'done' | 'failed';
}

/** What the guide asks before installing. Each is passed only when asked. */
export interface InstallChoices {
  rotate?: 0 | 90 | 180 | 270;
  /** Mirrored left to right as well (with `rotate`): backend models/rotation.py. */
  flip?: boolean;
  timezone?: string;
  /** Restart the Pi at the end, to prove it starts by itself. */
  reboot?: boolean;
  /** A Pi that starts a desktop: turn the desktop off at boot (kept) and be a screen only. */
  replace_desktop?: boolean;
}

/** What a machine says about itself. Writes nothing to reach. */
export interface ProbeResult {
  host: string;
  user: string;
  model: string;
  os: string;
  arch: string;
  memory_mb: number;
  resolution: string;
  desktop_user: string;
  display_server: string;
  kiosk_devtools: boolean;
  has_agent: boolean;
  agent_version: string;
  can_sudo: boolean;
  /** A touchscreen's name, or empty when none was found. Absent on an old server. */
  touch?: string;
  /** The graphics driver is loaded; null when the probe could not tell. */
  kms?: boolean | null;
  timezone?: string;
  tier: string;
  /** `desktop` where a session already exists, `own` where none does. */
  kiosk_mode: string;
  notes: string[];
}

export interface InstallJob {
  panel_id: string;
  host: string;
  state: 'running' | 'done' | 'finished-with-warnings' | 'failed';
  steps: string[];
  result: {
    kiosk_mode: string;
    tier: string;
    agent_active: boolean;
    /** The Pi was restarted at the end (a new Pi, from the guide). */
    rebooted?: boolean;
    steps: string[];
    warnings: string[];
  } | null;
  error: string | null;
  code: string | null;
  /** The guide's step the work has reached. Absent on an old server. */
  stage?: string | null;
  stages?: InstallStage[];
  elapsed_seconds: number;
}

/** House-wide appearance. Per-dashboard theming lives on `Dashboard`. */
export type Appearance = {
  id?: string;
  schema_version?: number;
  /** Moved on by each save; sent back so a save from an older copy is refused (api/http.ts `ifRevision`). */
  revision?: number;
  /** `null` follows the language: 12-hour in US English, 24-hour in British English. */
  hour12: boolean | null;
  /** The house's language: "auto" is each device's own. Absent on an old server. */
  locale?: string; // 'auto', or a language with a catalog (core/i18n.js LANGUAGES): 'en-US', 'en-GB', 'ar', 'ar-u-nu-arab'…
  /** Temperatures Homeframe reports itself (never Home Assistant's). "auto" follows the language. */
  temperature_unit?: 'auto' | 'F' | 'C';
  /** Distances Homeframe writes itself. "auto" follows the language. */
  distance_unit?: 'auto' | 'mi' | 'km';
  show_seconds: boolean;
  accent_light: string;
  accent_dark: string;
  night_ink: string;
  night_hide_cameras: boolean;
  /** Which face the house wears — `artifact` (the approved language) or `bloom`. Absent on an old server. */
  face?: 'artifact' | 'bloom';
  /** Screens whose device asks for more contrast wear the high-contrast look unless a theme was chosen. On when absent. */
  auto_high_contrast?: boolean;
  /** Words that keep a calendar event off every screen (walls, phones, TVs). Absent on an old server. */
  calendar_hide?: string[];
  /** What stays open through a quiet spell on every screen that has not picked its own (backend models/stay_open.py). Absent on an old server. */
  home_stay_open?: Array<'kitchen' | 'music-mode' | 'music' | 'cameras' | 'calendar' | 'lists' | 'timers'>;
  /** The house's sleep entity (awake / drowsy / asleep): windows, e-ink faces and TVs follow it. Absent on an old server. */
  sleep_entity?: string | null;
  /** The calendars whose events become the trip countdown on every screen. Absent on an old server. */
  trip_calendars?: string[];
  /** How many days ahead a trip is counted down to (7–366). Absent on an old server. */
  trip_horizon_days?: number;
  /** Trip names given in the admin, by the trip's first day (`2027-04-09`). Absent on an old server. */
  trip_names?: Record<string, string>;
};

/** One trip the countdown found (backend api/trips.py). */
export type Trip = {
  /** Its first local day, which a rename is kept under. */
  key: string;
  /** What the screens say: the rename, else `computed`. */
  name: string;
  /** The name worked out from its events. */
  computed: string;
  first_day: string;
  last_day: string;
  days: number;
  /** Its events' titles, in order. */
  events: string[];
};

export type TripList = {
  trips: Trip[];
  /** The line the screens show now, or null. */
  countdown: string | null;
  /** Why the last read of the calendars failed, while the previous one stands in. */
  error: string | null;
};
