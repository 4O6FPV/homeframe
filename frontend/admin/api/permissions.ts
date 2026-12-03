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

export interface ProfileOptions {
  kinds?: string[] | null;
  rooms?: string[] | null;
  here?: boolean | null;
  media_hours?: Hours[];
  music?: MusicLevel | null;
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

export interface PermissionsView {
  config: PermissionsConfig;
  profiles: ProfileInfo[];
  kinds: KindInfo[];
  screens: PermissionScreen[];
  people: PermissionPerson[];
  rooms: { id: string; name: string }[];
  refusals: { at: string | null; sentence: string; profile: string | null }[];
  today: string;
}

export const permissionsApi = {
  getPermissions: () => request<PermissionsView>('GET', '/api/permissions'),
  savePermissions: (config: PermissionsConfig) => request<PermissionsView>('PUT', '/api/permissions', config),
};
