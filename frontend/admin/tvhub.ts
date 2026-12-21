/**
 * The TV hub's admin API — the Homeframe TV home screens, merged in from the
 * hub that used to run beside this server.
 *
 * Every route is the hub's own admin route moved under `/api/tv-hub` (the
 * backend is `homeframe/tv/admin.py`), behind the same admin session and CSRF
 * header as the rest of this client — which is why these go through
 * `request`/`requestForm` rather than a second fetch helper. Kept in its own
 * module because it is its own vocabulary: TVs, albums, app packages, ADB.
 *
 * Times from this API are epoch *seconds* (the hub's SQLite rows), not the
 * ISO strings the rest of Homeframe speaks; `ago` and the screens' formatters
 * take seconds for that reason.
 */

import { ApiError, request, requestForm } from './api';

const BASE = '/api/tv-hub';
const enc = encodeURIComponent;

// --- shapes -----------------------------------------------------------------

/** When a season is on each year (homeframe/seasons/calendar.py). Weekday 0 = Monday; nth -1 = last. */
export type SeasonWindow =
  | { kind: 'fixed'; start: string; end: string }
  | { kind: 'easter'; before: number; after: number }
  | { kind: 'nth_weekday'; month: number; weekday: number; nth: number; before: number; after: number };

/** A title pinned to a season or kept out of it, by Plex rating key. */
export interface SeasonPick {
  rating_key: string;
  title: string;
  year: number | null;
}

/** A classic offered for request through Overseerr/Seerr when it isn't in Plex (seasons/requests.py). */
export interface SeasonSuggestion {
  title: string;
  year: number | null;
}

export interface Season {
  id: string;
  name: string;
  /** The row's name on the TV, e.g. "For Halloween". */
  title: string;
  enabled: boolean;
  builtin: boolean;
  window: SeasonWindow;
  collections: string[];
  labels: string[];
  genres: string[];
  keywords: string[];
  summary_keywords: string[];
  avoid_genres: string[];
  include: SeasonPick[];
  exclude: SeasonPick[];
  min_count: number;
  shows: boolean;
  suggest: SeasonSuggestion[];
}

/** Where a suggested title stands: in Plex, to request, requested, on its way, or why not. */
export type SuggestionState =
  | 'in_plex' | 'requestable' | 'requested' | 'coming_soon' | 'available'
  | 'not_found' | 'not_checked' | 'no_requests';

export interface SeasonPreview {
  id: string;
  name: string;
  title: string;
  enabled: boolean;
  active: boolean;
  /** The window on now, else the next one (YYYY-MM-DD). */
  starts: string;
  ends: string;
  matched: number;
  /** Only collections, labels and pins were used (there were enough of them). */
  curated_only: boolean;
  min_count: number;
  /** The row is on the TVs that day. */
  shown: boolean;
  items: { rating_key: string; title: string; year: number | null; type: string; watched: boolean; why: string; match: string }[];
  /** Each suggested title as of the last look-up. */
  suggested: (SeasonSuggestion & { state: SuggestionState })[];
}

export interface PlexTitle {
  rating_key: string;
  title: string;
  year: number | null;
  type: string;
}

/** Who fills the TVs' Plex rows (seasons/rows_source.py): Homeframe from this Plex, or a publisher. */
export type PlexRowsChoice = 'auto' | 'homeframe' | 'publisher';
export interface PlexRowsView {
  source: PlexRowsChoice;
  active: 'homeframe' | 'publisher' | 'none';
  /** When a publisher last sent its rows, and when Homeframe last built them (epoch s). */
  publisher_at: number | null;
  built_at: number | null;
  error: string;
  /** The Home Assistant entity New in Plex is written to. */
  entity: string;
}

export interface SeasonsView {
  seasons: Season[];
  plex: { base_url: string; has_token: boolean; configured: boolean };
  plex_rows?: PlexRowsView | null;
  library: { scanned_at: number; items: number; movies: number; error: string };
  /** The request tiles' Overseerr/Seerr: the media center's connection (Connections → Overseerr). */
  requests: { configured: boolean; error: string; checked_at: number };
  date: string;
  preview: SeasonPreview[];
}

/** What the TV last said about itself on its heartbeat. Anything may be absent. */
export interface TvState {
  home_visible?: boolean;
  screensaver_active?: boolean;
  /** The display is on (false while the TV sleeps). */
  awake?: boolean;
  foreground?: string;
  ha_connected?: boolean;
  safe_mode?: boolean;
  /** The app's application id (sent by builds since the id became project-neutral). */
  package?: string;
  [key: string]: unknown;
}

/** An app the TV reported as installed. */
export interface TvApp {
  package: string;
  label: string;
  banner?: unknown;
}

export interface TvFavorite {
  package: string;
  /** `glyph` (themed), `banner` or `custom` (the App icons upload). */
  icon: string;
}

/** A one-press button under the home screen's cards; the server runs it (backend tv/actions.py). */
export interface TvQuickAction {
  label: string;
  /** A built-in action id, `scene:<object id>`, `script:<object id>`, or a name the house's own script knows. */
  action: string;
  icon: string;
}

/**
 * One TV's config, as `homeframe/tv/config.py` builds it. The server merges a
 * save shallowly — top-level keys replace — so nested objects are always sent
 * whole. Unknown keys ride along untouched.
 */
export interface TvConfig {
  /** Its screensaver profile (Screensavers); missing is the default. */
  screensaver_id?: string;
  layout: string;
  theme: string;
  accent: string;
  text_scale?: number;
  /** Its own language ("Language on this screen"); null or missing: the house's. */
  locale?: string | null;
  favorites?: TvFavorite[];
  weather_entity?: string;
  calendars?: string[];
  calendar_styles?: Record<string, { color?: string; icon?: string }>;
  calendar_names?: Record<string, string>;
  calendar_hide?: string[];
  info_panel?: string[];
  sensor_chips?: string[];
  quick_controls?: string[];
  /** "all": Frigate's cameras, followed as they change; "chosen": only `cameras`. */
  cameras_mode?: 'all' | 'chosen';
  cameras?: string[];
  /** Favourited on the TV (hold OK on a tile): first in its grid, in this order. */
  camera_favorites?: string[];
  color_keys?: Record<string, string>;
  quick_actions?: TvQuickAction[];
  alerts?: boolean;
  camera_alert_mode?: string;
  ha_transport?: 'direct' | 'proxy';
  /** The TV set itself, when it can be asked directly whether it is on (LG webOS). */
  tv_set?: { kind: 'webos'; host: string } | null;
  room_lights?: string[];
  sleep_keys?: string[];
  music_player?: string;
  /** The music card's speakers; absent, the server sends Music Assistant's players. */
  music_players?: string[];
  /** The search screen's "Ask the speaker"; absent, the server sends whether the room has a voice assistant. */
  voice_search?: boolean;
  /** Goodnight from this TV runs at once (it asks first); otherwise it says it counts down. */
  goodnight_now?: boolean;
  /** Official weather alerts (#240), each off until turned on: said on the TV's home and weather screens. */
  weather_alerts?: boolean;
  /** Wake this TV for a Severe or Extreme official alert. */
  wake_for_weather?: boolean;
  /** ...in its quiet hours too, for Extreme alerts only. */
  wake_for_weather_at_night?: boolean;
  /** The morning brief's rotating notes ("{pets}" names the pets); empty: the app's built-in ones. */
  morning_notes?: string[];
  /** The night board's rotating notes, the same way. */
  night_notes?: string[];
  /** The morning screen's check: `expected` on mornings this entity is on; `off_after` the TV should go off after it. */
  morning_check?: { expected?: string; off_after?: boolean };
  climate_entity?: string;
  wallpaper?: {
    albums?: string[];
    rotate_minutes?: number;
    evening_albums?: string[];
    evening_dim?: boolean;
  };
  screensaver?: {
    albums?: string[];
    interval_seconds?: number;
    timeout_minutes?: number;
    effect?: string;
    show_weather?: boolean;
    show_next_event?: boolean;
    memories?: boolean;
  };
  new_in_plex?: boolean;
  /** Titles requested in Overseerr/Seerr and not in Plex yet, as a tab in the Plex row. */
  coming_soon?: boolean;
  resume_prompt?: boolean;
  bedtime?: { enabled?: boolean; after?: string; until?: string; warm?: boolean };
  guest_hide_personal?: boolean;
  notes?: boolean;
  sounds?: boolean;
  /** What the info lines, briefs and buttons read, by role (config.py ENTITY_ROLES). */
  entities?: TvEntities;
  [key: string]: unknown;
}

/** A workday leave-by: its time sensor, shown on days `works_today` is on while `person` is home. */
export interface TvLeaveBy {
  sensor: string;
  works_today?: string;
  person?: string;
  name?: string;
}

/**
 * The house's entities by role. The server sends every role (an unset one is
 * empty, which hides its line on the TV) and fills the ones a TV never set from
 * what Home Assistant has.
 */
export interface TvEntities {
  people?: string[];
  person_rooms?: Record<string, string>;
  alarms?: string[];
  leave_by?: TvLeaveBy[];
  travel?: string[];
  car?: { name?: string; range?: string; level?: string; cable?: string; charging?: string };
  packages?: string;
  pets_fed?: string;
  pets_fed_by?: string;
  pet_names?: string;
  front_lock?: string;
  garage_door?: string;
  door_sensors?: string[];
  timers?: string[];
  laundry?: string[];
  severe_weather?: string;
  guest_mode?: string;
  plex_new?: string;
  plex_watchlist?: string;
  room_lights_map?: string;
  bedtime?: { timer?: string; lights_off_timer?: string; room?: string };
  names?: Record<string, string>;
  /** Optional: a sensor the house's own YAML mirrors HA's TV commands into. */
  command_sensor?: string;
}

export interface TvInfo {
  id: string;
  room: string;
  name: string;
  config: TvConfig;
  last_seen: number;
  last_ip: string;
  adb_port: number;
  app_version: string;
  state: TvState;
  apps: TvApp[];
  created: number;
  /** Heartbeat in the last 90 s. */
  online: boolean;
  /** Its socket to the server is open right now — what commands need. */
  connected: boolean;
  /** Runs the TV app under its old application id: its next update moves it to the new one. */
  legacy_app?: boolean;
  /**
   * Its default input method, as the TV reports it (null: an app too old to say). `on_screen`
   * false: it draws no keyboard, such as Google TV's phone bridge ("Use the keyboard on your
   * mobile device"), and the page offers the on-screen keyboard back.
   */
  keyboard?: { default: string; on_screen: boolean } | null;
}

export interface TvAlbum {
  id: string;
  name: string;
  kind: 'upload' | 'immich' | 'immich_favorites' | 'immich_person' | 'bundled' | 'icloud' | 'links' | 'nextcloud';
  /** immich: the album's id; immich_person: the person's id. */
  immich_album_id?: string;
  /** icloud: the shared album's public link; links: picture links, one per line;
   * nextcloud: "<account>:<folder>" (#239). */
  source?: string;
  /** An album read from a link that did not answer last time. */
  error?: string;
  /** The child whose drawings the album holds (#240); empty or unset: an album of photos. */
  drawings_by?: string;
  count: number;
  /** Image refs: `u/<id>` uploaded, `b/<file>` built in, `i/<asset>` Immich. */
  images: string[];
}

/** A person Immich has named (not the hidden ones). */
export interface ImmichPerson {
  id: string;
  name: string;
}

export interface ImmichAlbum {
  id: string;
  name: string;
  count: number;
}

export interface TvNote {
  id: string;
  text: string;
  /** A JSON-encoded list of rooms, as stored. */
  rooms: string;
  created: number;
  expires: number;
}

export interface TvIconApp {
  package: string;
  label: string;
  custom: boolean;
}

export interface HaEntityLite {
  entity_id: string;
  name: string;
  state: string;
}

export interface TvEvent {
  ts: number;
  kind: string;
  detail: string;
}

/** One TV over the health window (24 h by default). */
export interface TvHealthInfo {
  id: string;
  name: string;
  room: string;
  reconnects: number;
  crashes: number;
  offline_minutes: number;
  long_offline: { from: number; to: number }[];
  morning_shown: number | null;
  /** In a check-in: whether this TV's morning screen was expected today (null: no expectation set). */
  morning_expected?: boolean | null;
  /** Its morning screen's check settings (TvConfig `morning_check`). */
  morning_check?: { expected: string; off_after: boolean };
  screen_off: number[];
  screen_on: number[];
  last_events: TvEvent[];
  online: boolean;
  last_seen: number;
  version: string;
  state: TvState;
}

/** The overnight report, written at 07:45 or on demand. */
export interface TvCheckin {
  day: string;
  at: number;
  problems: string[];
  tvs?: unknown[];
  panels?: string[];
}

export type AdbAction = 'discover' | 'deploy' | 'open' | 'make-default' | 'rollback';

/**
 * Where a TV stands for the setup guide (`adb/check`): nothing answers yet,
 * the TV is showing its Allow prompt, adb sees it but it is not talking yet,
 * or it is ready — with its model and whether its permission lasts.
 */
export interface AdbCheck {
  state: 'unreachable' | 'unauthorized' | 'offline' | 'ready';
  target: string;
  model?: string;
  android?: string;
  /** "Disable adb authorization timeout" is on, or this Android never times out. */
  keeps_authorization?: boolean;
  detail?: string;
}

// --- helpers ----------------------------------------------------------------

/** "4 min ago" from epoch seconds; "never" for a zero. */
export function ago(ts: number | null | undefined, now = Date.now()): string {
  if (!ts) return 'never';
  const seconds = now / 1000 - ts;
  if (seconds < 90) return 'just now';
  if (seconds < 3600) return `${Math.round(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.round(seconds / 3600)} h ago`;
  return `${Math.round(seconds / 86400)} d ago`;
}

/** A room id as words: `living_room` → "Living room". */
export function roomLabel(room: string): string {
  const words = room.replace(/_/g, ' ');
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function form(field: string, files: Iterable<File>): FormData {
  const body = new FormData();
  for (const file of files) body.append(field, file);
  return body;
}

// --- the endpoints ----------------------------------------------------------

/** A car Home Assistant has (backend ha/vehicles.py), with the TV car role it fills. */
export interface TvVehicle {
  id: string;
  name: string;
  platform: string;
  tv_role: NonNullable<TvEntities['car']>;
}

export const tvHub = {
  // --- TVs ----------------------------------------------------------------
  /** The cars Home Assistant has: the editor's picker when there is more than one. */
  vehicles: () => request<{ vehicles: TvVehicle[] }>('GET', `${BASE}/vehicles`),
  listTvs: () => request<TvInfo[]>('GET', `${BASE}/tvs`),
  /** Rename a TV or move it to a room from the house's list. */
  updateTv: (id: string, patch: { name?: string; room?: string }) => request<TvInfo>('PATCH', `${BASE}/tvs/${encodeURIComponent(id)}`, patch),
  deleteTv: (id: string) => request<{ ok: boolean }>('DELETE', `${BASE}/tvs/${encodeURIComponent(id)}`),
  rotateTvToken: (id: string) => request<{ id: string; token: string }>('POST', `${BASE}/tvs/${encodeURIComponent(id)}/token`),
  getTv: (id: string) => request<TvInfo>('GET', `${BASE}/tvs/${enc(id)}`),
  /**
   * The device token comes back exactly once, here. `copy_from` starts it as a
   * copy of that TV's settings; otherwise from what Home Assistant and Frigate have.
   */
  createTv: (body: { id: string; room: string; name: string; copy_from?: string }) =>
    request<{ id: string; token: string; note?: string }>('POST', `${BASE}/tvs`, body),
  /**
   * A shallow patch: the server merges top-level keys, saves, and pushes the
   * result to the TV if it is connected (`pushed`).
   */
  saveConfig: (id: string, patch: Partial<TvConfig>) =>
    request<{ ok: boolean; config: TvConfig; pushed: boolean }>(
      'PUT', `${BASE}/tvs/${enc(id)}/config`, patch,
    ),
  /** `sent` is empty when the TV is not connected. */
  command: (id: string, action: string, data: Record<string, unknown> = {}) =>
    request<{ sent: string[] }>('POST', `${BASE}/tvs/${enc(id)}/command`, { action, data }),
  /** `ip` only matters before the TV's first check-in; null uses the last one. */
  adb: (id: string, what: AdbAction, body: { ip?: string | null; port?: number | null; disable_stock?: boolean; uninstall?: boolean } = {}) =>
    request<Record<string, unknown>>('POST', `${BASE}/tvs/${enc(id)}/adb/${what}`, body),
  /** The guide's poll; the address is remembered once the TV lets us in. */
  adbCheck: (id: string, target: { ip?: string | null; port?: number | null }) =>
    request<AdbCheck>('POST', `${BASE}/tvs/${enc(id)}/adb/check`, target),
  /** Wireless debugging's pairing code; with the connect `port`, a check follows. */
  adbPair: (id: string, body: { ip: string; pair_port: number; code: string; port?: number | null }) =>
    request<{ paired: boolean; check?: AdbCheck }>('POST', `${BASE}/tvs/${enc(id)}/adb/pair`, body),
  /** Gboard (or Leanback) as the TV's default keyboard again, in place of the phone bridge. */
  adbKeyboard: (id: string, target: { ip?: string | null; port?: number | null }) =>
    request<{ keyboard: string }>('POST', `${BASE}/tvs/${enc(id)}/adb/keyboard`, target),
  /** Turns the 7-day authorization timeout off; false when the TV would not take it. */
  adbKeepAuthorized: (id: string, target: { ip?: string | null; port?: number | null }) =>
    request<{ keeps_authorization: boolean }>('POST', `${BASE}/tvs/${enc(id)}/adb/keep-authorized`, target),

  // --- updates ------------------------------------------------------------
  /** Installs the newest APK on every set-up TV, one at a time (slow: ~30 s each). */
  deployAll: () =>
    request<{ results: Record<string, string>; apk: string }>('POST', `${BASE}/deploy-all`, {}),
  /** Queues set-up TVs (all, or `tvs`); each installs when it is next idle. */
  deployWhenIdle: (tvs?: string[]) =>
    request<{ queued: string[] }>('POST', `${BASE}/deploy-when-idle`, tvs ? { tvs } : {}),
  idleQueue: () => request<{ queued: string[] }>('GET', `${BASE}/deploy-when-idle`),
  uploadApk: (file: File) => requestForm<{ ok: boolean; apk: string }>('POST', `${BASE}/apk`, form('file', [file])),

  // --- announcements ------------------------------------------------------
  announce: (text: string, rooms: string[]) =>
    request<{ sent: string[]; walls?: string[] }>('POST', `${BASE}/announce`, { text, rooms }),

  // --- remote -------------------------------------------------------------
  remoteKey: (id: string, key: string, long = false) =>
    request<{ ok: boolean }>('POST', `${BASE}/tvs/${enc(id)}/remote/key`, { key, long }),
  remoteText: (id: string, text: string) =>
    request<{ ok: boolean }>('POST', `${BASE}/tvs/${enc(id)}/remote/text`, { text }),
  /** What is on the TV now, as a JPEG blob. Throws with the server's reason. */
  screen: async (id: string): Promise<Blob> => {
    const response = await fetch(`${BASE}/tvs/${enc(id)}/screen?t=${Date.now()}`, {
      credentials: 'same-origin',
      cache: 'no-store',
    });
    if (!response.ok) {
      const detail = (await response.json().catch(() => ({}))) as { detail?: unknown };
      throw new ApiError(detail.detail ? String(detail.detail) : 'No picture', response.status, detail);
    }
    return response.blob();
  },

  // --- albums and photos --------------------------------------------------
  listAlbums: () => request<TvAlbum[]>('GET', `${BASE}/albums`),
  /** `immich_favorites` follows Immich's favorites; `immich_person` one person (their id in `immich_album_id`). */
  createAlbum: (body: { name: string; kind?: Exclude<TvAlbum['kind'], 'bundled'>; immich_album_id?: string; source?: string }) =>
    request<{ id: string }>('POST', `${BASE}/albums`, body),
  /** Uploaded albums lose their photos with them; an Immich link only unlinks. */
  deleteAlbum: (id: string) => request<{ ok: boolean }>('DELETE', `${BASE}/albums/${enc(id)}`),
  /** Whose drawings an album holds (#240); an empty name makes it an album of photos again. */
  setAlbumDrawings: (id: string, by: string) =>
    request<{ ok: boolean; drawings_by: string }>('PUT', `${BASE}/albums/${enc(id)}/drawings`, { by }),
  /** The server resizes for the TVs; send originals, a few per request. */
  uploadImages: (albumId: string, files: File[]) =>
    requestForm<{ saved: unknown[]; skipped?: { name: string; reason: string }[] }>(
      'POST', `${BASE}/albums/${enc(albumId)}/images`, form('files', files)),
  /** `id` is the part after `u/`. */
  deleteImage: (id: string) => request<{ ok: boolean }>('DELETE', `${BASE}/images/${enc(id)}`),
  immichStatus: () => request<{ configured: boolean; url?: string }>('GET', `${BASE}/immich/status`),
  immichAlbums: () => request<ImmichAlbum[]>('GET', `${BASE}/immich/albums`),
  immichPeople: () => request<ImmichPerson[]>('GET', `${BASE}/immich/people`),
  /** A preview URL for an image ref (`u/…`, `b/…`, `i/…`), same file the TVs get. */
  imageUrl: (ref: string, size: 'hd' | '4k' = 'hd') => `${BASE}/img/${ref}?size=${size}`,

  // --- app icons ----------------------------------------------------------
  listIcons: () => request<{ apps: TvIconApp[]; custom: string[] }>('GET', `${BASE}/icons`),
  uploadIcon: (pkg: string, file: File) =>
    requestForm<{ ok: boolean }>('POST', `${BASE}/icons/${enc(pkg)}`, form('file', [file])),
  deleteIcon: (pkg: string) => request<{ ok: boolean }>('DELETE', `${BASE}/icons/${enc(pkg)}`),
  /** `bust` defeats the browser cache after a replace. */
  iconUrl: (pkg: string, bust: number) => `${BASE}/icon/${enc(pkg)}?v=${bust}`,

  // --- notes --------------------------------------------------------------
  listNotes: () => request<TvNote[]>('GET', `${BASE}/notes`),
  /** `hours` 0 keeps it until removed. */
  addNote: (body: { text: string; rooms: string[]; hours: number }) =>
    request<{ id: string }>('POST', `${BASE}/notes`, body),
  deleteNote: (id: string) => request<{ ok: boolean }>('DELETE', `${BASE}/notes/${enc(id)}`),

  // --- seasons: the holiday movie rows (homeframe/seasons) -------------------
  /** `date` (YYYY-MM-DD) previews another day; today otherwise. */
  getSeasons: (date?: string) =>
    request<SeasonsView>('GET', `${BASE}/seasons${date ? `?date=${enc(date)}` : ''}`),
  saveSeasons: (seasons: Season[]) => request<SeasonsView>('PUT', `${BASE}/seasons`, { seasons }),
  /** `token` omitted keeps the stored one. */
  savePlex: (body: { base_url: string; token?: string }) =>
    request<SeasonsView & { ok: boolean; error?: string; server?: { name: string; version: string } }>(
      'PUT', `${BASE}/seasons/plex`, body),
  savePlexRows: (source: PlexRowsChoice) =>
    request<SeasonsView>('PUT', `${BASE}/seasons/plex-rows`, { source }),
  rescanPlex: () => request<SeasonsView & { ok: boolean; error?: string }>('POST', `${BASE}/seasons/refresh`),
  /** Look the suggested titles up in Overseerr/Seerr again (after its connection changed). */
  recheckRequests: () => request<SeasonsView>('POST', `${BASE}/seasons/requests`),
  searchPlex: (q: string) => request<PlexTitle[]>('GET', `${BASE}/seasons/search?q=${enc(q)}`),

  // --- Home Assistant, for the editor's pickers ---------------------------
  haEntities: () => request<HaEntityLite[]>('GET', `${BASE}/ha/entities`),

  // --- health -------------------------------------------------------------
  /** `today` is the house's date (the server's zone), the one a check-in's `day` is named in. */
  health: () => request<{ tvs: TvHealthInfo[]; checkin: TvCheckin | null; today?: string }>('GET', `${BASE}/health`),
  /** Runs the overnight check now (no notification) and stores it as today's. */
  runCheckin: () => request<TvCheckin>('POST', `${BASE}/health/checkin`),
};
