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

/** A sensor makes the chore (#145): `entity_id` changing to one of `to`. */
export interface Trigger {
  entity_id: string;
  to: string[];
  /** How long whoever's turn it is has, in minutes. */
  due_minutes: number;
}

export interface Chore {
  id: string;
  name: string;
  assignee: string;
  /** Two or more people: it goes round them, moving on each time it is done. */
  rotation?: string[];
  schedule: Schedule;
  window: DueWindow;
  trigger?: Trigger | null;
  /** The pet it is for, and whether doing it is a feeding. */
  pet?: string | null;
  feeds?: boolean;
  points: number;
  active: boolean;
}

/** "When all of today's chores are done, turn on …" for one person. */
export interface Unlock {
  id: string;
  person: string;
  /** A `switch.*` or an `input_boolean.*`; the server refuses anything sensitive. */
  entity_id: string;
  off_at: string | null;
  active: boolean;
}

export type PetSpecies = 'dog' | 'cat' | 'bird' | 'fish' | 'rabbit' | 'other';

export interface Pet {
  id: string;
  name: string;
  species: PetSpecies;
}

export interface TriggerSuggestion {
  entity_id: string;
  name: string;
  kind: 'dishwasher' | 'washer' | 'dryer' | 'litter' | 'trash';
  /** The states that mean "finished", as far as the server can tell. */
  states: string[];
  /** Every state the entity says it has, when it says. */
  options: string[];
  state: string | null;
}

export interface ChoreSuggestions {
  triggers: TriggerSuggestion[];
  unlockable: Array<{ entity_id: string; name: string }>;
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
  unlocks?: Unlock[];
  pets?: Pet[];
  /** An away person's pressing chores are offered to people at home. */
  offer_away?: boolean;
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

export type ChoreKind = 'chores' | 'routines' | 'rewards' | 'unlocks' | 'pets';

export const choresApi = {
  choreSetup: () => request<ChoreSetup>('GET', '/api/chores/setup'),
  saveChore: (item: Chore) => request<Chore>('PUT', `/api/chores/setup/chores/${item.id}`, item),
  saveRoutine: (item: Routine) => request<Routine>('PUT', `/api/chores/setup/routines/${item.id}`, item),
  saveReward: (item: Reward) => request<Reward>('PUT', `/api/chores/setup/rewards/${item.id}`, item),
  saveUnlock: (item: Unlock) => request<Unlock>('PUT', `/api/chores/setup/unlocks/${item.id}`, item),
  savePet: (item: Pet) => request<Pet>('PUT', `/api/chores/setup/pets/${item.id}`, item),
  saveChoreOptions: (options: { offer_away: boolean }) =>
    request<{ offer_away: boolean }>('PUT', '/api/chores/setup/options', options),
  /** Likely appliances for a chore's trigger, and what finishing chores may switch. */
  choreSuggestions: () => request<ChoreSuggestions>('GET', '/api/chores/suggestions'),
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
