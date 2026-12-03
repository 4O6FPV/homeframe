/** Admin API: who may do what on the screens (backend api/permissions.py; docs/PERMISSIONS.md). */

import { request } from './http';

export type ProfileId = 'admin' | 'adult' | 'kid' | 'guest' | 'simple';

export interface Assignment {
  profile: ProfileId;
  /** A Guest profile's last day (YYYY-MM-DD). */
  expires?: string | null;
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
}

export interface PermissionsConfig {
  screens: Record<string, Assignment>;
  people: Record<string, Assignment>;
  options: Record<string, ProfileOptions>;
  simple_locks: boolean;
  revision: number;
}

/** A profile as the server describes it; its words are the admin catalog's. */
export interface ProfileInfo {
  id: ProfileId;
  restricted: boolean;
  never_locks: boolean;
  kinds: string[] | null;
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
