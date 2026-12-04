/** Admin API: who may do what on the screens (backend api/permissions.py; docs/PERMISSIONS.md). */

import { request } from './http';

export type ProfileId = 'admin' | 'adult' | 'kid' | 'guest' | 'simple';
/** How much of the music (#67): full control, queue only (see and add), none. */
export type MusicLevel = 'full' | 'queue' | 'none';

export interface Assignment {
  profile: ProfileId;
  /** A Guest profile's last day (YYYY-MM-DD). */
  expires?: string | null;
  /** This screen's or person's music; unset: the profile's. */
  music?: MusicLevel | null;
  /** With queue only: guests here may put a song next. */
  play_next?: boolean;
}

export interface Hours {
  start: string;
  end: string;
  days?: number[];
}

/** What a Kid or Guest tablet's voice assistant may do (#68). */
export type VoiceCategory =
  | 'lights' | 'fans' | 'covers' | 'climate' | 'timers' | 'weather' | 'time' | 'music' | 'lists' | 'messages';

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
  revision: number;
}

/** A profile as the server describes it; its words are the admin catalog's. */
export interface ProfileInfo {
  id: ProfileId;
  restricted: boolean;
  never_locks: boolean;
  kinds: string[] | null;
  /** The profile's music as it comes. */
  music: MusicLevel;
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

/** The voice catalog and the integration's routing (#68). */
export interface VoiceView {
  categories: VoiceCategory[];
  defaults: Record<string, VoiceCategory[]>;
  /** The categories that switch things, only in the screen's own room. */
  rooms: VoiceCategory[];
  integration: { reported: boolean; at: string | null; agent: string | null; pipeline: string | null; problem: string | null };
  tablets: VoiceTablet[];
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
}

export const permissionsApi = {
  getPermissions: () => request<PermissionsView>('GET', '/api/permissions'),
  savePermissions: (config: PermissionsConfig) => request<PermissionsView>('PUT', '/api/permissions', config),
};
