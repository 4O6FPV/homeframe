/** Admin API: the session, appearance and backup. */

import type { Appearance, TripList } from '../types';
import { ifRevision, request } from './http';

export const sessionApi = {
  // --- session ----------------------------------------------------------
  setupStatus: () =>
    request<{ setup_complete: boolean; ha_configured: boolean }>('GET', '/api/setup/status'),
  /** First run only: the first admin account, signed straight in. Refused (409) once any account exists. */
  createAdmin: (body: { username: string; display_name: string; password: string }) =>
    request<{ user: { id: string; name: string }; csrf_token: string }>('POST', '/api/setup/admin', body),
  /** The backend's own vitals — its version, the bundle it serves, whether HA is up. */
  health: () =>
    request<{
      status: string;
      version: string;
      build?: string;
      setup_complete: boolean;
      ha: { configured: boolean; connected: boolean };
    }>('GET', '/healthz'),
  me: () =>
    request<{ user: AdminUser }>('GET', '/api/auth/me'),
  /** Changes the password, and the username with it when one is given. */
  changePassword: (body: {
    current_password: string;
    new_password: string;
    new_username?: string;
  }) => request<{ user: AdminUser }>('POST', '/api/auth/password', body),
  login: (username: string, password: string) =>
    request<{ user: { id: string; name: string }; csrf_token: string }>(
      'POST',
      '/api/auth/login',
      { username, password },
    ),
  /** `redirect`: a proxy sign-in, whose own sign-out the page goes on to. */
  logout: () => request<{ ok: boolean; redirect?: string }>('POST', '/api/auth/logout'),
  /**
   * Revoke every session this account holds, this browser's included — the
   * server bumps the token version and clears the cookie, so the caller
   * should send the page to `/login` afterwards.
   */
  logoutEverywhere: () => request<{ ok: boolean; redirect?: string }>('POST', '/api/auth/logout-everywhere'),
  /**
   * The PIN that guards sensitive actions (FR-SEC-5). Only its hash is
   * stored and nothing reads it back: the status says whether one is set,
   * the put replaces it, the delete clears it.
   */
  /** `household_pin`: walls still take the one PIN from before each adult had their own (#239). */
  pinStatus: () => request<{ pin_set: boolean; household_pin?: boolean }>('GET', '/api/auth/pin'),
  setPin: (pin: string) => request<{ ok: boolean; pin_set: boolean }>('PUT', '/api/auth/pin', { pin }),
  clearPin: () => request<{ ok: boolean; pin_set: boolean }>('DELETE', '/api/auth/pin'),
  /** The signed-in person's own language; null goes back to the house's. */
  setMyLocale: (locale: string | null) => request<{ user: AdminUser }>('PUT', '/api/auth/me/locale', { locale }),
};

export const appearanceApi = {
  // --- appearance -------------------------------------------------------
  getAppearance: () => request<Appearance>('GET', '/api/appearance'),
  /** Saving reloads every panel: the runtime reads this once per boot. */
  saveAppearance: (body: Appearance) =>
    request<Appearance & { panels_reloaded: number }>('PUT', '/api/appearance', body, ifRevision(body.revision)),
  /** The trips the countdown found in the saved travel calendars (backend trips/), within the horizon. */
  listTrips: () => request<TripList>('GET', '/api/trips'),
  /** Read the travel calendars again now, then as `listTrips`. */
  refreshTrips: () => request<TripList>('POST', '/api/trips/refresh'),
};

export const backupApi = {
  // --- backup (NFR-10, #116) ----------------------------------------------
  /** The full instance export — everything needed to rebuild it, minus credentials. */
  exportBackup: () => request<BackupExport>('GET', '/api/backup'),
  /**
   * Restore an export onto this instance. Without `replace` the server
   * refuses with 409 when dashboards already exist — the confirm step.
   */
  restoreBackup: (backup: BackupExport, replace: boolean) =>
    request<RestoreResult>('POST', '/api/backup/restore', { ...backup, replace }),
  /** FR-SEC-7: who did what, newest first. The server caps `limit` at 500. */
  auditTrail: (limit = 50) =>
    request<{ entries: AuditEntry[] }>('GET', '/api/backup/audit', undefined, { limit }),
};

/** One line of the audit trail, as `AuditLog.record` writes it. */
export interface AuditEntry {
  at: string;
  actor: string;
  action: string;
  target: string | null;
  outcome: string;
  detail: Record<string, unknown>;
  ip?: string | null;
}

export interface AdminUser {
  id: string;
  name: string;
  role: string;
  /** Set when the password was issued rather than chosen. Gates the builder. */
  must_change_password: boolean;
  /** Their own language ("en-US", "en-GB"); null is the house's. Absent on an old server. */
  locale?: string | null;
}

/**
 * The backup file's contents. Deliberately loose: the server owns the shape
 * and validates on restore; the client only carries it between a download
 * and an upload.
 */
export type BackupExport = Record<string, unknown>;

export interface RestoreResult {
  ok: boolean;
  /** How many records of each kind came back (dashboards, profiles, …). */
  restored: Record<string, number>;
  /** What did not come back, one operator-readable line each. */
  problems: string[];
  /** Restored panels have no tokens — each needs a new one issued. */
  panels_need_reprovisioning: boolean;
}
