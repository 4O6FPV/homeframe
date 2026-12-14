/** Admin API: rooms and people — groups, cover limits, ignored entities, people, phone users, rooms and their windows. */

import { ApiError, csrfToken, ifRevision, request } from './http';
import { withBase } from '../lib/base';
import type { RoomPhotos } from './frames';

export const groupsApi = {
  // --- groups -----------------------------------------------------------
  listGroups: () => request<{ groups: GroupInfo[] }>('GET', '/api/groups'),
  suggestedGroups: () =>
    request<{ synced: boolean; suggestions: GroupInfo[] }>('GET', '/api/groups/suggested'),
  acceptGroups: (groupIds: string[]) =>
    request<{ created: GroupInfo[] }>('POST', '/api/groups/suggested', { group_ids: groupIds }),
  saveGroup: (id: string, body: { name: string; members: string[]; domain?: string | null }) =>
    request<GroupInfo>('PUT', `/api/groups/${id}`, body),
  /** Only what is sent changes; `domain: null` goes back to the members' own. */
  patchGroup: (id: string, patch: { name?: string; members?: string[]; domain?: string | null }) =>
    request<GroupInfo>('PATCH', `/api/groups/${id}`, patch),
  deleteGroup: (id: string) => request<{ deleted: string }>('DELETE', `/api/groups/${id}`),
};

export const coverLimitsApi = {
  // --- cover limits -----------------------------------------------------
  coverLimits: () => request<CoverLimits>('GET', '/api/cover-limits'),
  saveCoverLimits: (body: CoverLimits) => request<CoverLimits>('PUT', '/api/cover-limits', body),
};

export const ignoredApi = {
  // --- ignored ----------------------------------------------------------
  ignored: () => request<{ entity_ids: string[] }>('GET', '/api/ignored'),
  saveIgnored: (entityIds: string[]) =>
    request<{ entity_ids: string[] }>('PUT', '/api/ignored', { entity_ids: entityIds }),
};

/** The calendar feed (backend api/calendar_feed.py): on or off, and who has a link. */
export interface CalendarFeedStatus {
  enabled: boolean;
  house: boolean;
  /** The ids of the people who have a link of their own. */
  people: string[];
  /** The household link's calendars as an admin chose them (#174); `null`: no choice
   *  made, so `default_calendars`. Absent on a server from before the choice. */
  calendars?: string[] | null;
  /** What the household link shares with no choice made: what the screens show. */
  default_calendars?: string[];
  /** Every calendar that can be chosen; `owner` names whose own calendar it is. */
  choices?: Array<{ id: string; name: string; owner: string | null; /** It no longer exists: left out of the link. */ gone?: boolean }>;
}

export const calendarFeedApi = {
  calendarFeed: () => request<CalendarFeedStatus>('GET', '/api/calendar-feed'),
  setCalendarFeed: (enabled: boolean) => request<CalendarFeedStatus>('PUT', '/api/calendar-feed', { enabled }),
  /** Makes or resets a link (`null`: the household's). `path` is sent this once and never again. */
  newCalendarFeedLink: (person: string | null) =>
    request<CalendarFeedStatus & { path: string }>('POST', '/api/calendar-feed/link', { person }),
  removeCalendarFeedLink: (person: string | null) =>
    request<CalendarFeedStatus>('DELETE', `/api/calendar-feed/link${person ? `?person=${encodeURIComponent(person)}` : ''}`),
  /** Which calendars the household's link shares; `null` goes back to what the screens show. */
  setCalendarFeedCalendars: (calendars: string[] | null) =>
    request<CalendarFeedStatus>('PUT', '/api/calendar-feed/calendars', { calendars }),
};

export const peopleApi = {
  // --- people -----------------------------------------------------------
  listPeople: () => request<{ people: PersonInfo[] }>('GET', '/api/people'),
  /** Someone with no Home Assistant person: a name and a color (docs/STANDALONE.md). */
  addPerson: (body: { name: string; kid?: boolean; colour?: string }) =>
    request<PersonInfo>('POST', '/api/people', body),
  /** Reframing is a metadata write, so it costs no upload and no re-download. */
  updatePerson: (
    id: string,
    patch: {
      display_name?: string; crop?: PhotoCrop; frigate_face?: string; calendar?: string; entity_id?: string;
      /** Their calendars (replaces `calendar`); [] is the screen's. */
      calendars?: string[];
      /** Their morning brief's sources and reach: replaces the whole of it. */
      brief?: PersonBrief;
      kid?: boolean;
      /** Their color on the screens (#rrggbb); '' picks one from their name. */
      colour?: string;
      /** Larger text on their own phone; '' is each screen's own. */
      text_size?: 'standard' | 'large' | 'larger' | '';
      /** Where is everyone: replaces the whole of it. */
      where?: PersonWhere;
      /** Where a message to them goes when it does not say. */
      deliver?: 'auto' | 'phone' | 'both';
      /** Notifications to their phone: replaces the whole of it. */
      push?: PersonPush;
      /** Their shift rotation (#129): replaces the whole of it. */
      rotation?: ShiftRotation;
      /** Removes their shift rotation. */
      clear_rotation?: boolean;
      /** Their ok-to-wake clock (#136): replaces the whole of it. */
      wake?: PersonWake;
      /** Removes their ok-to-wake clock. */
      clear_wake?: boolean;
      /** ntfy's access token, kept encrypted; '' forgets it. Never read back. */
      ntfy_token?: string;
    },
    /** The `revision` the page loaded; a save from an older copy is refused. */
    revision?: number,
  ) =>
    request<PersonInfo>('PATCH', `/api/people/${id}`, patch, ifRevision(revision)),
  deletePersonPhoto: (id: string) =>
    request<PersonInfo>('DELETE', `/api/people/${id}/photo`),
  /** Drops the stored record and its picture. HA keeps the person. */
  deletePerson: (id: string) => request<{ deleted: string }>('DELETE', `/api/people/${id}`),
  /** The Home Assistant app's notify services, the one that looks like theirs, and whether an ntfy token is kept. */
  personPush: (id: string, entityId?: string) =>
    request<PushChoices>('GET', `/api/people/${id}/push${entityId ? `?entity_id=${encodeURIComponent(entityId)}` : ''}`),
  /**
   * Multipart, so it cannot go through `request` — that helper sets a JSON
   * content type, and letting the browser set its own boundary is the whole
   * point of a multipart body.
   */
  uploadPersonPhoto: async (id: string, entityId: string, blob: Blob, filename: string) => {
    const form = new FormData();
    form.append('file', blob, filename);
    form.append('entity_id', entityId);
    const response = await fetch(withBase(`/api/people/${id}/photo`), {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'X-CSRF-Token': csrfToken() },
      body: form,
    });
    if (!response.ok) {
      let detail: unknown;
      try { detail = await response.json(); } catch { detail = await response.text(); }
      const message =
        typeof detail === 'object' && detail !== null && 'detail' in detail
          ? String((detail as { detail: unknown }).detail)
          : `${response.status} ${response.statusText}`;
      throw new ApiError(message, response.status, detail);
    }
    return (await response.json()) as PersonInfo;
  },
};

export const usersApi = {
  // --- users (phones) -----------------------------------------------------
  //
  // Accounts never carry a password out of the server, and this client never
  // shows one going in: a viewer is created with a throwaway the component
  // generates and immediately buries under an invite — the enroll page is
  // where the real password gets chosen, by its owner.
  listUsers: () => request<{ users: AccountInfo[] }>('GET', '/api/users'),
  createViewer: (body: {
    id: string;
    name: string;
    password: string;
    person_entity_id?: string;
    dashboard_id?: string;
    away_dashboard_id?: string;
  }) => request<{ user: AccountInfo }>('POST', '/api/users', body),
  /** `null` clears a link; an omitted field is left alone. */
  updateUser: (
    id: string,
    patch: {
      name?: string;
      person_entity_id?: string | null;
      dashboard_id?: string | null;
      away_dashboard_id?: string | null;
    },
  ) => request<{ user: AccountInfo }>('PATCH', `/api/users/${id}`, patch),
  /** Viewers only — the server refuses admins, and the UI does not offer it. */
  deleteUser: (id: string) => request<{ ok: boolean }>('DELETE', `/api/users/${id}`),
  /**
   * A one-time enrollment URL, built by the server from this request's own
   * scheme and host — mint it from the address the phone will use. Re-minting
   * silently replaces any outstanding invite for the account, which is also
   * the supported way to reset a phone's password.
   */
  mintInvite: (id: string) =>
    request<{ url: string; expires_at: string }>('POST', `/api/users/${id}/invite`),
};

export const roomsApi = {
  // --- rooms (occupancy targeting, FR-R-3) --------------------------------
  listRooms: () => request<{ rooms: RoomInfo[] }>('GET', '/api/rooms'),
  /** The URL id must match `id` in the body; the server refuses a mismatch with 400. */
  /** Leave `board_id`, `floor` or `cameras` out to keep the room's own; null clears a board or floor. */
  saveRoom: (id: string, body: {
    name: string; occupancy_sources: string[]; board_id?: string | null;
    floor?: string | null; cameras?: string[];
    /** The room's photos (#122): left out, the room keeps its own; null clears them. */
    photos?: RoomPhotos | null;
    /** The screen voice uses in the room (#241): left out, the room keeps its own; null clears it. */
    main_screen?: string | null;
  }, revision?: number) =>
    request<RoomInfo>('PUT', `/api/rooms/${id}`, { id, ...body }, ifRevision(revision)),
  whoSeesWhat: () => request<WhoSeesWhat>('GET', '/api/boards/who-sees-what'),
  deleteRoom: (id: string) => request<{ ok: boolean; undo?: string | null }>('DELETE', `/api/rooms/${id}`),
};

export const whereApi = {
  // --- where is everyone (backend where/, api/where.py) ---------------------
  where: () => request<WhereNow>('GET', '/api/where'),
  /** One lane per source, `hours` back (24 at most). */
  whereTimeline: (hours: number) =>
    request<WhereTimeline>('GET', `/api/where/timeline?hours=${encodeURIComponent(String(hours))}`),
  saveWhereSettings: (body: WhereSettings) =>
    request<WhereSettings>('PUT', '/api/where/settings', body),
};

export const roomWindowApi = {
  // --- a room's window, from Home Assistant (api/window.py) ----------------
  /** With `template`, the pick that board template makes from the room's candidates. */
  roomWindow: (id: string, template?: string) =>
    request<RoomWindowPlan>(
      'GET',
      `/api/window/rooms/${encodeURIComponent(id)}${template ? `?template=${encodeURIComponent(template)}` : ''}`,
    ),
  windowTemplates: () => request<{ templates: BoardTemplate[] }>('GET', '/api/window/templates'),
  /** With a `template` and no tiles, the server makes the template's pick itself. */
  publishRoomWindow: (id: string, body: RoomWindowPick & { assign: boolean; template?: string | null }) =>
    request<{ ok: boolean; board_id: string; version: number; assigned: string[]; panels_reloaded?: number }>(
      'PUT', `/api/window/rooms/${encodeURIComponent(id)}`, body),
};

/** An account as `/api/users` lists it — `User.public()`, nothing more. */
export interface AccountInfo {
  id: string;
  name: string;
  role: 'admin' | 'viewer' | string;
  /** True while the password was issued rather than chosen by its owner. */
  must_change_password: boolean;
  /** WHO this account is, as Home Assistant knows them. */
  person_entity_id: string | null;
  /** The board their phone lands on from `/panel` while they are home. */
  dashboard_id: string | null;
  /** The board it shows instead while they are away; null = the home board. */
  away_dashboard_id?: string | null;
}

export interface WindowCandidate {
  key: string;
  kind: string;
  label: string;
  entity?: string;
  entities?: string[];
  camera?: string;
  tv_room?: string;
  default?: boolean;
}

export interface RoomWindowPick {
  tiles: { key: string; label?: string | null }[];
  scenes: string[];
}

/** A starting point for a room's window (backend core/board_templates.py). */
export interface BoardTemplate {
  id: string;
  name: string;
  description: string;
}

export interface RoomWindowPlan {
  room: { id: string; name: string };
  /** The template this pick came from, when one was asked for. */
  template?: string | null;
  /** The template the room's name suggests ("Kitchen" → kitchen), or null. */
  suggested_template?: string | null;
  /** The job the board was last given (a template's id), or null. */
  job?: string | null;
  board_id: string;
  exists: boolean;
  candidates: WindowCandidate[];
  scenes: { entity: string; label: string }[];
  pick: RoomWindowPick;
  /** On the board now and matched by nothing Home Assistant offers: publishing drops them. */
  unmatched: string[];
  panels: { id: string; name: string; dashboard_id: string | null; board?: string | null; reason?: string }[];
}

export interface RoomInfo {
  id: string;
  name: string;
  /** Entities whose "on" state means someone is in this room. */
  occupancy_sources: string[];
  /** The board the room's screens show unless one picks its own. */
  board_id?: string | null;
  /** Where is everyone: the room's floor ("1", "upstairs"); rooms sharing one share a floor. */
  floor?: string | null;
  /** Frigate cameras that look into the room: a face they recognize puts that person here. */
  cameras?: string[];
  /** The room's photos and photo rules (#122): what its screens show unless one has its own. */
  photos?: RoomPhotos | null;
  /** The screen voice uses when a request said in the room names none (#241); null: every screen. */
  main_screen?: string | null;
  /** The room's walls, tablets and TVs (a TV as `tv:<id>`), as the main screen is picked from. */
  screens?: { id: string; name: string }[];
  schema_version?: number;
  /** Moved on by each save; sent back so a save from an older copy is refused (api/http.ts `ifRevision`). */
  revision?: number;
}

/** One place a person goes (models/person.py `Commute`). */
export interface Commute {
  /** What the brief calls it. */
  name: string;
  /** A travel-time sensor to it (minutes). */
  sensor: string;
  /** Words in a calendar event's place or title meaning they go there today; the name always counts. */
  keywords: string[];
}

/** A person's morning brief beyond their calendars (models/person.py `PersonBrief`). */
export interface PersonBrief {
  /** A travel-time sensor (minutes): when to leave for their first event with a place. */
  travel_time: string | null;
  /** The places they go, each with its own drive-time sensor (several allowed). */
  commutes?: Commute[];
  /** A sleep duration sensor: how they slept. */
  sleep_duration: string | null;
  /** Their brief may show on every screen, not only in their room and on their phone. */
  everywhere: boolean;
}

/** A person's devices for where is everyone (models/where.py `PersonWhere`). */
export interface PersonWhere {
  /** Bluetooth area sensors: their state is a Home Assistant area (a room). */
  watch: string | null;
  phone: string | null;
  /** Home or away; null is the person entity itself. */
  presence: string | null;
  sleep: string | null;
  sleep_states: string[];
  /** A room id. */
  bedroom: string | null;
}

/** The house-wide half (models/where.py `WhereSettings`). */
export interface WhereSettings {
  publish: boolean;
  transition_sources: string[];
  face_min_score: number;
  face_seconds: number;
  dwell_seconds: number;
  dwell_unsensed_seconds: number;
  floor_dwell_seconds: number;
  transition_seconds: number;
  arrival_seconds: number;
  quiet_seconds: number;
  empty_seconds: number;
  override_seconds: number;
  presence_dwell_seconds: number;
  [key: string]: unknown;
}

export type WhereConfidence = 'high' | 'medium' | 'low';

export interface WherePerson {
  id: string;
  entity_id: string;
  name: string;
  /** The Home Assistant sensor this answer is published as. */
  sensor: string;
  /** A room id, "away", or null (not known yet). */
  room: string | null;
  room_name: string;
  confidence: WhereConfidence;
  reason: string;
  /** Epoch seconds. */
  since: number | null;
  candidate: string | null;
  sources: Record<string, { entity_id: string; state: string | null; room: string | null }>;
  face: { room: string; camera: string; age: number } | null;
}

export interface WhereNow {
  now: number;
  people: WherePerson[];
  rooms: { id: string; name: string; floor: string | null; cameras: string[]; occupancy: string[]; occupied: boolean | null }[];
  transition: { entities: string[]; age: number | null };
  publishing: boolean;
  settings: WhereSettings;
}

export interface WhereTimeline {
  start: number;
  end: number;
  /** `<person>:room|watch|phone|face|sleep|presence`, `room:<id>`, `transition`. */
  lanes: Record<string, [number, string | null][]>;
}

/** Where a screen's board comes from (rules/presence.py, the one rule). */
export type BoardSource = 'screen' | 'room' | 'person' | 'person_away' | 'guest' | 'none';

/** GET /api/boards/who-sees-what */
export interface WhoSeesWhat {
  screens: {
    id: string; name: string; room_id: string | null; board_id: string | null; entry_id: string | null;
    source: BoardSource; reason: string; showing: string | null; matches: boolean | null;
  }[];
  people: {
    id: string; name: string; board_id: string | null; source: BoardSource; reason: string;
    /** The entry the answer came from, and the person's two picks. */
    entry_id?: string | null; home_board_id?: string | null; away_board_id?: string | null;
  }[];
  guest_board_id: string | null;
}

export interface PositionRange {
  min: number;
  max: number;
}

export interface CoverLimits {
  /** Applies to every cover that has no override. */
  default: PositionRange;
  per_entity: Record<string, PositionRange>;
}

export interface GroupInfo {
  id: string;
  name: string;
  /** Entity ids and `group:` references, in display order. */
  members: string[];
  domain: string | null;
  icon: string | null;
  source: 'manual' | 'area';
  area_id: string | null;
  /** Members flattened through any nesting — what the group actually controls. */
  entity_ids: string[];
  member_count: number;
  resolved_domain: string | null;
}

export interface PhotoCrop {
  focal_x: number;
  focal_y: number;
  zoom: number;
}

export interface PersonInfo {
  id: string;
  /** Their color on the screens (#rrggbb), or null for one picked from their name. */
  colour?: string | null;
  /** Moved on by each save; sent back so a save from an older copy is refused (api/http.ts `ifRevision`). */
  revision?: number;
  entity_id: string;
  /** What the panel prints — the override if there is one, else HA's name. */
  name: string;
  ha_name: string;
  display_name: string;
  has_photo: boolean;
  photo_url: string | null;
  crop: PhotoCrop;
  /** Who's looking: the name in Frigate's face library (null: `frigate_face_default`). */
  frigate_face?: string | null;
  frigate_face_default?: string;
  /** Their own calendar for a screen's greeting (null: the screen's calendars). */
  calendar?: string | null;
  /** Their calendars, for their morning brief and greeting (the single `calendar` folded in). */
  calendars?: string[];
  /** Their morning brief: travel time, sleep, and who may see it. */
  brief?: PersonBrief;
  /** Where is everyone: the devices that say where they are. */
  where?: PersonWhere;
  uploaded_at: string | null;
  /** False for a stored person whose HA entity has since gone away. */
  in_ha: boolean;
  /** Chores: a child (picked by face on a wall, never an approver). */
  kid?: boolean;
  /** Larger text on their own phone; null is each screen's own. */
  text_size?: 'standard' | 'large' | 'larger' | null;
  /** Where a message to them goes when it does not say (docs/MESSAGES.md). */
  deliver?: 'auto' | 'phone' | 'both';
  /** Notifications to their phone for a message to them. */
  push?: PersonPush;
  /** A kid profile: a person with no Home Assistant entity at all. */
  local?: boolean;
  /** Their shift rotation on the family calendar (#129), or null. */
  rotation?: ShiftRotation | null;
  /** Their ok-to-wake clock (#136), shown on the screens in their room; null: none. */
  wake?: PersonWake | null;
}

/** A child's ok-to-wake clock (backend models/person.py `PersonWake`). Times are HH:MM. */
export interface PersonWake {
  /** The room they sleep in: its screens, e-ink displays and basic views show it. */
  room_id: string;
  weekday_time: string;
  weekend_time: string;
  /** When the moon comes up. */
  start: string;
  almost_minutes: number;
  ok_minutes: number;
}

/** A repeating work pattern (backend models/shift_rotation.py): parts of whole days from `start`. */
export interface ShiftRotation {
  /** The first day of the first part, YYYY-MM-DD. */
  start: string;
  steps: { label: string; days: number }[];
}

/** Notifications to a person's phone (backend models/person.py `PersonPush`). */
export interface PersonPush {
  /** `notify.mobile_app_<device>`: the Home Assistant app. */
  ha_notify: string | null;
  ntfy_url: string | null;
  ntfy_topic: string | null;
  /**
   * Send to the phone: every time, only while they are not home (the default
   * for a new setup), or only an urgent message. A message sent to their
   * phone on purpose always goes.
   */
  when?: PushWhen;
}

export type PushWhen = 'always' | 'away' | 'urgent';

export interface PushChoices {
  services: string[];
  suggested: string | null;
  ntfy_token_set: boolean;
}
