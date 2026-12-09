/**
 * Admin API: look inside a screen (#235; backend api/screen_support.py): its
 * device report and remote access (SSH). Kept out of `api` on purpose: only
 * the screen's support section uses it, and that section loads on demand.
 */

import { request } from './http';

export interface ReportSection { id: string; text: string }
export interface DeviceReport {
  id: string;
  state: 'running' | 'done';
  ok?: boolean;
  /** Why not, when it is not ok: `busy`, `failed` or `no_answer`. */
  result?: string | null;
  sections?: ReportSection[];
  agent_version?: string | null;
  at?: string;
}
export interface RemoteAccess {
  state: 'off' | 'installing' | 'on' | 'failed';
  method?: 'key' | 'password' | null;
  /** When it turns itself off (ISO); null for "until I turn it off". */
  until: string | null;
  reason?: string | null;
  refused?: string | null;
  /** A request to turn it off that the screen has not answered yet. */
  pending?: 'off';
  address?: string | null;
  host?: string | null;
  user: string;
}
export interface SupportView {
  connected: boolean;
  /** Whether the screen's software knows these; null before it said its version. */
  supported: boolean | null;
  report: DeviceReport | null;
  ssh: RemoteAccess;
  max_hours: number;
}
export interface SshAnswer {
  delivered: boolean;
  ssh: RemoteAccess;
  /** The one-time password, in this answer and nowhere else. */
  password?: string;
}

const path = (id: string) => `/api/panels/${encodeURIComponent(id)}/support`;

export const screenSupportApi = {
  get: (id: string) => request<SupportView>('GET', path(id)),
  startReport: (id: string) => request<DeviceReport>('POST', `${path(id)}/report`),
  report: (id: string) => request<{ report: DeviceReport | null }>('GET', `${path(id)}/report`),
  sshOn: (id: string, body: { public_key?: string; hours?: number; until_off?: boolean }) =>
    request<SshAnswer>('POST', `${path(id)}/ssh`, body),
  sshOff: (id: string) => request<SshAnswer>('DELETE', `${path(id)}/ssh`),
};
