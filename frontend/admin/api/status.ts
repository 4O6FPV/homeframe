/** Admin API: the house's one status source (backend api/status.py, core/screen_status.py). */

import { request } from './http';

/** The five states every screen is in, whatever kind of device it is. */
export type ScreenState = 'working' | 'asleep' | 'offline' | 'attention' | 'setup';
export type ScreenTone = 'ok' | 'idle' | 'warn' | 'alert';
export type ScreenKind = 'wall' | 'tablet' | 'phone' | 'browser' | 'tv' | 'eink' | 'touch';

export interface ScreenStatus {
  state: ScreenState;
  /** "Working", "Asleep", "Offline", "Needs attention", "Setting up". */
  word: string;
  tone: ScreenTone;
  /** One sentence: what is wrong and what to do, or what it is doing. */
  detail: string;
  /** When it was last heard from (ISO 8601). */
  seen: string | null;
  /** The words before `seen`'s time when it is said beyond silence ("Last checked in"). */
  seen_label?: string | null;
}

export interface StatusScreen {
  id: string;
  source: 'panel' | 'tv' | 'eink' | 'esp';
  kind: ScreenKind;
  name: string;
  room_id: string | null;
  /** Where it is managed. */
  href: string;
  status: ScreenStatus;
}

export interface HouseStatus {
  screens: StatusScreen[];
  /** `total` leaves out screens still being set up; `working` counts asleep ones. */
  counts: { total: number; working: number; attention: number; setup: number };
  ha: { configured: boolean; connected: boolean };
}

export const statusApi = {
  houseStatus: () => request<HouseStatus>('GET', '/api/status'),
};
