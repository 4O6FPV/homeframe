/**
 * Device health (#123, backend api/device_health.py): every screen's health
 * on one page, Diagnose, and Restart.
 *
 * Facts, not sentences: the page says them in the house's language
 * (lib/deviceHealth.ts, the `admin.health.*` catalog). A reading the device
 * did not send is `null`, which the page leaves out.
 */

import { request } from './http';
import type { ScreenKind, ScreenStatus } from './status';

export type HealthSource = 'panel' | 'tv' | 'eink' | 'esp';

export interface HealthVitals {
  /** dBm: -30 is beside the access point, -80 barely holding on. */
  wifi_rssi_dbm: number | null;
  network: 'wifi' | 'ethernet' | null;
  battery: number | null;
  charging: boolean | null;
  plugged: boolean | null;
  battery_health: string | null;
  temp_c: number | null;
  /** Whose temperature: the processor's, or (a tablet) its battery's. */
  temp_source: 'cpu' | 'battery' | null;
  storage_free_mb: number | null;
  uptime_s: number | null;
  memory_mb: number | null;
}

export interface HealthSoftware {
  /** What runs it: the Homeframe app (tablet, TV), or a Pi's agent. */
  label: 'app' | 'agent' | null;
  version: string | null;
  latest: string | null;
  behind: boolean | null;
  /** From a store (Google Play, the Amazon Appstore), which updates it: Homeframe never does. */
  via_play: boolean;
  /** Which store, when `via_play`; absent from an older server (then Google Play). */
  store?: 'play' | 'amazon' | null;
  /** A Pi's update in progress, or how the last one ended. */
  update: 'updating' | 'queued' | 'failed' | null;
  updated_at: string | null;
}

export interface HealthError {
  at: string;
  /** `disk_full`, `safe_mode`, `page_painting`, `crash`, `restart`, … */
  kind: string;
  /** A crash's first line, an update's reason; may be empty. */
  text: string;
}

export interface HealthRestarts {
  /** Restarts it made on its own in the last week. */
  week: number;
  /** Running totals since it was set up, where the device counts them (#134). */
  total: number | null;
  last: { at: string; kind: string; reason: string } | null;
}

export interface ScreenHealth {
  id: string;
  source: HealthSource;
  kind: ScreenKind;
  name: string;
  room_id: string | null;
  href: string;
  status: ScreenStatus;
  /** Higher is worse: the page sorts on it. */
  trouble: number;
  last_seen: string | null;
  seen_ago_s: number | null;
  board: { id: string; name: string | null } | null;
  /** The board its page says it is showing. */
  showing: string | null;
  render_errors: number | null;
  /** Whether the glass is drawing the board; null while asleep or not measured. */
  drawing: boolean | null;
  software: HealthSoftware;
  vitals: HealthVitals;
  safe_mode: boolean;
  /** Remote access (SSH) is on for this screen; absent otherwise. */
  remote_access?: boolean;
  ha_connected?: boolean | null;
  last_error: HealthError | null;
  restarts: HealthRestarts | null;
  actions: {
    refresh: boolean;
    restart: boolean;
    update: boolean;
    /** A Pi whose agent predates Restart (before 0.6.0): it says "Update this screen first". */
    restart_needs_update?: boolean;
  };
}

export interface DeviceHealthFleet {
  screens: ScreenHealth[];
  counts: { total: number; working: number; attention: number; setup: number };
  ha: { configured: boolean; connected: boolean };
}

export type CheckId =
  | 'reachable' | 'drawing' | 'board' | 'ha' | 'storage' | 'update'
  | 'battery' | 'wifi' | 'temperature' | 'restarts';
export type CheckResult = 'ok' | 'warn' | 'fail' | 'unknown';

export interface HealthCheck {
  id: CheckId;
  result: CheckResult;
  /** With `id`, which sentence and fix to say (`admin.health.check.<id>.<reason>`). */
  reason: string;
  params: Record<string, string | number>;
}

export interface Diagnosis {
  screen: ScreenHealth;
  checks: HealthCheck[];
  /** The first problem, else the first warning; null when all is well. */
  verdict: HealthCheck | null;
  at: string;
}

export type RestartHow = 'browser' | 'tablet_app' | 'tv_app';

const path = (source: HealthSource, id: string) =>
  `/api/device-health/${source}/${encodeURIComponent(id)}`;

export const deviceHealthApi = {
  deviceHealth: () => request<DeviceHealthFleet>('GET', '/api/device-health'),
  diagnose: (source: HealthSource, id: string) => request<Diagnosis>('POST', `${path(source, id)}/diagnose`),
  restartDevice: (source: HealthSource, id: string) =>
    request<{ ok: boolean; how: RestartHow }>('POST', `${path(source, id)}/restart`),
};
