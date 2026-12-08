/** Admin API: dashboards, device profiles and plugins. */

import type { Arrange, ArrangeContext, Dashboard, DeviceProfile } from '../types';
import { ifRevision, request } from './http';

export const dashboardsApi = {
  // --- dashboards -------------------------------------------------------
  listDashboards: () =>
    request<{ dashboards: DashboardSummary[] }>('GET', '/api/dashboards'),
  getDashboard: (id: string) => request<Dashboard>('GET', `/api/dashboards/${id}`),
  /**
   * `revision` enables optimistic concurrency: pass the revision the editor
   * loaded and a stale save is refused with 409 rather than silently
   * discarding the other editor's work.
   */
  saveDashboard: (dashboard: Dashboard, revision?: number) =>
    request<Dashboard>(
      'PUT',
      `/api/dashboards/${dashboard.id}`,
      dashboard,
      ifRevision(revision),
    ),
  deleteDashboard: (id: string) => request<{ ok: boolean; undo?: string | null }>('DELETE', `/api/dashboards/${id}`),
  /**
   * Import one dashboard from an exported record (the file `getDashboard`
   * downloads to). Lands as a draft; 409 unless `overwrite` when the id exists.
   */
  importDashboard: (dashboard: unknown, overwrite = false) =>
    request<{ ok: boolean; dashboard: Dashboard; warnings: string[] }>(
      'POST',
      '/api/dashboards/import',
      { dashboard, overwrite },
    ),
  /** Refused with 422 and `detail.issues` when the board has errors, unless
   *  `force` — the server validates before anything reaches a wall. */
  publishDashboard: (id: string, force = false) =>
    request<{
      ok: boolean;
      version: number;
      dashboard: Dashboard;
      warnings?: { message: string }[];
      watching?: boolean;
    }>(
      'POST',
      `/api/dashboards/${id}/publish${force ? '?force=true' : ''}`,
    ),
  listVersions: (id: string) =>
    request<{ versions: VersionSummary[] }>('GET', `/api/dashboards/${id}/versions`),
  rollback: (id: string, version: number) =>
    request<{ ok: boolean; version: number }>('POST', `/api/dashboards/${id}/rollback/${version}`),
  validate: (id: string) =>
    request<DashboardValidation>('GET', `/api/dashboards/${id}/validate`),
  /** Arrange mode (#121): the people and the rooms' sensors a tile's rule can name. */
  arrangeContext: (id: string) =>
    request<ArrangeContext>('GET', `/api/dashboards/${id}/arrange`),
  /** The change an assistant proposed for this board (#71), waiting for a person; null when none. */
  getBoardProposal: (id: string) =>
    request<{ proposal: BoardProposal | null }>('GET', `/api/dashboards/${id}/proposal`),
  /** Discard it. Publishing one is the board's own publish, with it in the draft. */
  discardBoardProposal: (id: string) =>
    request<{ ok: boolean }>('DELETE', `/api/dashboards/${id}/proposal`),
  /** A copy of the board's draft, arrangement and all, as a new unpublished board. */
  duplicateDashboard: (id: string, name?: string) =>
    request<Dashboard>('POST', `/api/dashboards/${id}/duplicate`, name ? { name } : {}),
};

export const profilesApi = {
  // --- profiles ---------------------------------------------------------
  listProfiles: () => request<{ profiles: DeviceProfile[] }>('GET', '/api/profiles'),
  /**
   * Saving a profile relays out every dashboard that targets it, so the server
   * reports how many panels it reloaded — the admin says the count rather than
   * leaving the user to walk to a wall and check.
   */
  saveProfile: (profile: DeviceProfile) =>
    request<DeviceProfile & { panels_reloaded: number }>(
      'PUT',
      `/api/profiles/${profile.id}`,
      profile,
    ),
  deleteProfile: (id: string) => request<{ ok: boolean }>('DELETE', `/api/profiles/${id}`),
};

export const pluginsApi = {
  // --- plugins (FR-W-16) ------------------------------------------------
  listPlugins: () => request<{ plugins: PluginInfo[] }>('GET', '/api/plugins'),
};

export interface DashboardSummary {
  id: string;
  name: string;
  profile_id: string;
  type: string;
  version: number;
  updated_at: string;
  published: boolean;
  /** Which version the wall is showing; `null` until the first publish. */
  published_version?: number | null;
  /**
   * Whether the draft differs from what is published — by content, not by
   * timestamp, since publish itself re-saves the draft one version ahead.
   * `undefined` from a server too old to say.
   */
  has_unpublished_changes?: boolean;
  widget_count: number;
  /** An assistant's proposed change is waiting for a person (#71). */
  proposal?: boolean;
  /** The board's pages, by name, so the list can say what is on it. */
  pages?: Array<{ id: string; name: string }>;
  /**
   * `window` for every board a screen may show; `grid` for a retired grid board
   * still on disk, listed so it can be deleted and never offered to a screen.
   */
  kind?: 'window' | 'grid';
}

/** What an assistant asked for on one board (`GET /api/dashboards/{id}/proposal`). */
export interface BoardProposal {
  by: { key: string; via: string; client: string };
  reasons: string[];
  created_at: string;
  updated_at: string;
  /** What publishing it changes on the screens, by tile label. */
  summary: {
    added: string[];
    removed: string[];
    moved: string[];
    resized: { tile: string; size: string }[];
    hidden: string[];
    shown: string[];
    pinned: string[];
    unpinned: string[];
    count: number;
  };
  /** The board's draft has changed since it was proposed. */
  outdated: boolean;
  /** The saved draft already holds it. */
  in_draft: boolean;
  tiles: unknown[];
  arrange: Arrange | null;
}

export interface VersionSummary {
  version: number;
  updated_at: string;
  name: string;
}

export interface ValidationIssue {
  severity: 'error' | 'warning';
  code: string;
  message: string;
  widget_id?: string | null;
  entity_id?: string | null;
}

export interface DashboardValidation {
  ok: boolean;
  issues: ValidationIssue[];
  widget_count: number;
  entity_count: number;
  stream_count: number;
}

export interface PluginInfo {
  name: string;
  url: string;
}
