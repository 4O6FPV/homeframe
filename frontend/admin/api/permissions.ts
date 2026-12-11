/** Admin API: who may do what on the screens (backend api/permissions.py; docs/PERMISSIONS.md). */

import { request } from './http';

export type ProfileId = 'admin' | 'adult' | 'kid' | 'guest' | 'simple';
/** How much of the music (#67): full control, queue only (see and add), none. */
export type MusicLevel = 'full' | 'queue' | 'none';

/** Whom a profile may call on the intercom (#197): everyone, rooms and people, or nobody (it answers only). */
export type IntercomLevel = 'everyone' | 'rooms' | 'none';

export interface Assignment {
  profile: ProfileId;
  /** A Guest profile's last day (YYYY-MM-DD). */
  expires?: string | null;
  /** This screen's or person's music; unset: the profile's. */
  music?: MusicLevel | null;
  /** With queue only: guests here may put a song next. */
  play_next?: boolean;
  /** A person's own rooms (#126): allowed for what their profile may switch. People only. */
  rooms?: string[];
  /** An Adult tablet's unknown voices (#126): held to this profile when the voice ID knows nobody. */
  unknown_voice?: 'kid' | 'guest' | null;
}

export interface Hours {
  start: string;
  end: string;
  days?: number[];
}

/** What a Kid or Guest tablet's voice assistant may do (#68). */
export type VoiceCategory =
  | 'lights' | 'fans' | 'covers' | 'climate' | 'timers' | 'weather' | 'time' | 'music' | 'lists' | 'messages'
  | 'cameras';

/** A Kid or Guest profile's voice assistant (#68); unset fields keep the profile's own. */
export interface VoiceOptions {
  /** Off: no voice assistant at all on this profile's tablets. */
  enabled?: boolean;
  /** The categories allowed; unset: the profile's defaults. */
  allow?: VoiceCategory[] | null;
  /** Before #65 only: the approved list is the profile's own now (`ProfileOptions.scenes`). */
  scenes?: string[];
  /** Kid only: a grown-up the house's voice ID knows gets full access. */
  adult_voice?: boolean;
}

export interface ProfileOptions {
  kinds?: string[] | null;
  rooms?: string[] | null;
  here?: boolean | null;
  media_hours?: Hours[];
  music?: MusicLevel | null;
  /** Whom it may call on the intercom (#197); unset: as the profile comes. */
  intercom?: IntercomLevel | null;
  /** Kid and Guest only (#68). */
  voice?: VoiceOptions | null;
  /** Kid and Guest only (#65): scenes and scripts an admin approved, for taps and voice. */
  scenes?: string[];
}

/** Why an approved scene or script is refused (#65; backend permissions/scenes.py WHY). */
export type SceneWhy = 'sensitive' | 'template' | 'target' | 'unreadable' | 'blueprint' | 'missing' | 'offline' | 'deep';

/** An approved scene's or script's last check against Home Assistant (#65). */
export interface SceneStatus {
  ok: boolean;
  why: SceneWhy | null;
  /** The entity that made it refused. */
  touches: string | null;
  touches_name?: string;
  /** The scripts, scenes and automations between it and that entity. */
  via: string[];
  checked_at: number | null;
  name: string;
}

export interface PermissionsConfig {
  screens: Record<string, Assignment>;
  people: Record<string, Assignment>;
  options: Record<string, ProfileOptions>;
  simple_locks: boolean;
  /** At most this many guest songs waiting in a room's queue (#67). */
  guest_queue_limit: number;
  /** "Guest added · Kitchen" on the queue, for the hosts (#67). */
  guest_badges: boolean;
  /** The house's voice ID: an entity whose state names who spoke last (#68). */
  voice_speaker_entity?: string;
  /** One person's overrides (#150): person id, then capability, then allow or deny. Absent from an older server. */
  overrides?: Record<string, Partial<Record<OverrideCapability, OverrideEffect>>>;
  revision: number;
}

/** What one person can be allowed or denied over their profile (#150; backend model.py OVERRIDE_CAPABILITIES). */
export type OverrideCapability =
  | 'lights' | 'switches' | 'fans' | 'covers' | 'climate' | 'media' | 'lists' | 'calendars' | 'vacuums'
  | 'cameras' | 'music';
/** `deny` wins over the profile, an allow and a temporary grant. */
export type OverrideEffect = 'allow' | 'deny';

/** A profile as the server describes it; its words are the admin catalog's. */
export interface ProfileInfo {
  id: ProfileId;
  restricted: boolean;
  never_locks: boolean;
  kinds: string[] | null;
  /** The profile's music as it comes. */
  music: MusicLevel;
  /** Whom the profile may call as it comes (#197); absent from an older server. */
  intercom?: IntercomLevel;
}

export interface KindInfo {
  id: string;
  domains: string[];
  forbidden_for: ProfileId[];
}

export interface PermissionScreen {
  key: string;
  name: string;
  kind: 'panel' | 'tv' | 'visitors';
  room: string | null;
  board_id: string | null;
}

export interface PermissionPerson {
  id: string;
  name: string;
  kid: boolean;
  accounts: string[];
  /** Signs in with an admin account. */
  admin?: boolean;
}

/** The who-can-do-what columns (#126; backend permissions/matrix.py). */
export type MatrixCapability = 'lights' | 'climate' | 'cameras' | 'locks' | 'alarm' | 'music' | 'calendar' | 'admin';

/** One cell: what the server's check would decide now. */
export interface MatrixCell {
  /** all, some or none; music: full, queue or none. */
  level: 'all' | 'some' | 'none' | 'full' | 'queue';
  /** Room-scoped columns: the rooms (null: every room). */
  rooms?: string[] | null;
  /** Things a grant names. */
  things?: string[];
  /** The live grants behind it. */
  grants: { id: string; until: string }[];
  /** Calendar: may delete events too. */
  delete?: boolean;
  /** Music: only in TV and music hours. */
  hours?: boolean;
  /** An override for this person decides the cell (#150). */
  override?: OverrideEffect;
}

export interface MatrixRow {
  key: string;
  kind: 'person' | 'panel' | 'tv' | 'visitors';
  name: string;
  profile: ProfileId;
  ended: boolean;
  /** A person's own rooms. */
  rooms?: string[];
  /** A screen's room. */
  room?: string | null;
  unknown_voice?: 'kid' | 'guest' | null;
  /** A person's overrides, as the server read them (#150). */
  overrides?: Partial<Record<OverrideCapability, OverrideEffect>>;
  cells: Record<MatrixCapability, MatrixCell>;
}

export interface Matrix {
  capabilities: MatrixCapability[];
  rows: MatrixRow[];
}

/** What a temporary grant gives (#126; backend permissions/grants.py). */
export type GrantCapability =
  | 'lights' | 'switches' | 'fans' | 'covers' | 'climate' | 'media' | 'lists' | 'calendars' | 'vacuums'
  | 'cameras' | 'music' | 'things';

export interface Grant {
  id: string;
  /** `person:<id>`, `panel:<id>`, `tv:<id>` or `visitors`. */
  to: string;
  capability: GrantCapability;
  rooms: string[];
  entities: string[];
  /** ISO instant. */
  until: string;
  /** Names a lock, the alarm or a garage door, and was confirmed. */
  sensitive: boolean;
  note: string;
  created_at: string | null;
  created_by: string | null;
  revoked_at: string | null;
  revoked_by: string | null;
}

export interface NewGrant {
  to: string;
  capability: GrantCapability;
  rooms?: string[];
  entities?: string[];
  until: string;
  note?: string;
  /** The token a 428 handed back: the admin confirmed exactly this grant. */
  confirm?: string;
}

/** A lock, alarm panel, garage door, gate or door a grant can name. */
export interface DoorThing {
  id: string;
  name: string;
  kind: 'locks' | 'alarm';
  room: string;
}

/** How a Kid or Guest tablet's voice works now (#68). */
export interface VoiceTablet {
  key: string;
  name: string;
  esphome: string;
  mode: 'full' | 'scoped' | 'off';
  profile: 'kid' | 'guest' | null;
  why: 'profile_off' | 'ended' | 'routing' | null;
}

/** A Home Assistant automation with a Sentence trigger that a Kid or Guest tablet's voice would still run (#109). */
export interface SentenceAutomation {
  entity_id: string;
  name: string;
  sentences: string[];
  /** sensitive: it reaches `touches`; unreadable: Homeframe could not read everything it does. */
  why: 'sensitive' | 'unreadable';
  touches: string | null;
  touches_name: string | null;
}

/** The voice catalog and the integration's routing (#68). */
export interface VoiceView {
  categories: VoiceCategory[];
  defaults: Record<string, VoiceCategory[]>;
  /** The categories that switch things, only in the screen's own room. */
  rooms: VoiceCategory[];
  integration: { reported: boolean; at: string | null; agent: string | null; pipeline: string | null; problem: string | null };
  tablets: VoiceTablet[];
  /** Absent from a server before #109. `checked_at` null: not looked for yet. */
  sentence_automations?: { checked_at: number | null; automations: SentenceAutomation[] };
}

export interface PermissionsView {
  config: PermissionsConfig;
  profiles: ProfileInfo[];
  kinds: KindInfo[];
  /** Absent from a server before scoped voice. */
  voice?: VoiceView;
  screens: PermissionScreen[];
  people: PermissionPerson[];
  rooms: { id: string; name: string }[];
  refusals: { at: string | null; sentence: string; profile: string | null }[];
  today: string;
  /** Each approved scene and script, as last checked; absent from a server before #65. */
  scenes?: Record<string, SceneStatus>;
  /** Who can do what (#126); absent from an older server. */
  matrix?: Matrix;
  /** Temporary grants: the live ones, then the recently ended (#126). */
  grants?: Grant[];
  grant_capabilities?: GrantCapability[];
  door_things?: DoorThing[];
  /** What an override can be (#150); absent from an older server, which has none. */
  override_capabilities?: OverrideCapability[];
}

export const permissionsApi = {
  getPermissions: () => request<PermissionsView>('GET', '/api/permissions'),
  savePermissions: (config: PermissionsConfig) => request<PermissionsView>('PUT', '/api/permissions', config),
  /** Who can do what for an unsaved copy (#126): nothing is saved. */
  previewMatrix: (config: PermissionsConfig) => request<Matrix>('POST', '/api/permissions/matrix', config),
  /** A 428 (`detail.code` confirm) asks to confirm a lock, the alarm or a garage door. */
  createGrant: (grant: NewGrant) => request<PermissionsView & { grant: Grant }>('POST', '/api/permissions/grants', grant),
  revokeGrant: (id: string) =>
    request<PermissionsView & { grant: Grant }>('DELETE', `/api/permissions/grants/${encodeURIComponent(id)}`),
};
