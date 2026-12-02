/**
 * Chores, routines and rewards (backend api/chores.py), for the admin's
 * Chores page. Its own table beside the shared client, like `tvhub.ts`.
 */

import { request } from './http';

export type ScheduleKind = 'daily' | 'weekdays' | 'weekly' | 'once';

export interface Schedule {
  kind: ScheduleKind;
  /** 0 Monday … 6 Sunday, for `weekly`. */
  days: number[];
  /** YYYY-MM-DD, for `once`. */
  date: string | null;
  /** `weekly` only: 2 is every other week. Missing means every week. */
  every?: number;
  /** YYYY-MM-DD, a day in the first week an every-few-weeks schedule runs. */
  starts?: string | null;
}

export interface DueWindow {
  start: string | null;
  end: string | null;
}

export interface Chore {
  id: string;
  name: string;
  assignee: string;
  schedule: Schedule;
  window: DueWindow;
  points: number;
  active: boolean;
}

export interface Routine {
  id: string;
  name: string;
  person: string;
  steps: string[];
  schedule: Schedule;
  window: DueWindow;
  points: number;
  active: boolean;
}

export interface Reward {
  id: string;
  name: string;
  cost: number;
  /** Empty: anybody may spend on it. */
  people: string[];
  active: boolean;
}

export interface ChoreMember {
  id: string;
  name: string;
  kid: boolean;
  /** A kid profile: a person with no Home Assistant entity. */
  local: boolean;
  photo_url: string | null;
  points: number;
  /** Its balance in Home Assistant: `sensor.homeframe_<person>_points`. */
  sensor: string;
}

export interface ChoreSetup {
  chores: Chore[];
  routines: Routine[];
  rewards: Reward[];
  people: ChoreMember[];
}

export interface LedgerEntry {
  id: string;
  at: string;
  day: string;
  person: string;
  points: number;
  kind: 'chore' | 'routine' | 'reward' | 'undo' | 'adjust';
  ref: string | null;
  label: string;
  by: string;
  approved_by: string | null;
}

export type ChoreKind = 'chores' | 'routines' | 'rewards';

export const choresApi = {
  choreSetup: () => request<ChoreSetup>('GET', '/api/chores/setup'),
  saveChore: (item: Chore) => request<Chore>('PUT', `/api/chores/setup/chores/${item.id}`, item),
  saveRoutine: (item: Routine) => request<Routine>('PUT', `/api/chores/setup/routines/${item.id}`, item),
  saveReward: (item: Reward) => request<Reward>('PUT', `/api/chores/setup/rewards/${item.id}`, item),
  deleteChoreItem: (kind: ChoreKind, id: string) =>
    request<{ deleted: string }>('DELETE', `/api/chores/setup/${kind}/${id}`),
  /** An unused id for a new item called `name`. */
  newChoreId: (name: string) => request<{ id: string }>('POST', '/api/chores/setup/new-id', { name }),
  ledger: (person?: string) =>
    request<{ entries: LedgerEntry[] }>('GET', '/api/chores/ledger', undefined, { person, limit: 50 }),
  adjustPoints: (person: string, points: number, note: string) =>
    request<LedgerEntry>('POST', '/api/chores/adjust', { person, points, note }),
  addKidProfile: (name: string) =>
    request<{ id: string; name: string; kid: boolean }>('POST', '/api/chores/profiles', { name }),
};
