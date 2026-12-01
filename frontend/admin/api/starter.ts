/** Admin API: starter boards and "What do you have?" (backend api/starter.py). */

import { request } from './http';

export type StarterChoice = 'starter' | 'blank';
/** none: no board yet; starter: made by Homeframe and untouched; edited / own: the household's, kept. */
export type StarterState = 'none' | 'starter' | 'edited' | 'own';

/** What a room's (or the house's) starter board would be. */
export interface StarterPreview {
  scope: 'room' | 'house';
  room: { id: string; name: string } | null;
  board_id: string;
  kind: string | null;
  template: string | null;
  tiles: { kind: string; label: string }[];
  scenes: string[];
  /** What it does beyond its tiles: ids the admin words (`admin.starter.note.<id>`). */
  notes: string[];
  house: { weather: boolean; calendars: number; people: number; doors: number; cameras: number };
  state: StarterState;
  current_board: string | null;
  choice: StarterChoice | null;
  accepted: boolean;
  can_make: boolean;
}

export interface StarterMade extends Omit<StarterPreview, 'state' | 'current_board' | 'accepted' | 'can_make'> {
  ok: true;
  state: 'starter';
  choice: StarterChoice;
  version: number;
  assigned: string[];
  unchanged?: boolean;
}

/** One line of the checklist. */
export interface HaveItem {
  id: string;
  /** Home Assistant (or this server) shows it is there. */
  detected: boolean;
  chosen: boolean;
  features: string[];
  steps: string[];
}

export interface HaveChecklist {
  items: HaveItem[];
  /** What Home Assistant already has: lights, climate…, with counts. */
  basics: { id: string; count: number }[];
  saved: boolean;
  /** The guide's connection steps the answers ask for. */
  steps: string[];
}

const scopePath = (scope: string) => (scope === 'house' ? '/api/starter/house' : `/api/starter/rooms/${encodeURIComponent(scope)}`);

export const starterApi = {
  /** `scope`: a room's id, or 'house' for screens in no room. */
  starterPreview: (scope: string, choice: StarterChoice = 'starter') =>
    request<StarterPreview>('GET', `${scopePath(scope)}?choice=${choice}`),
  makeStarter: (scope: string, choice: StarterChoice, panelId?: string) =>
    request<StarterMade>('POST', scopePath(scope), { choice, ...(panelId ? { panel_id: panelId } : {}) }),
  getHave: () => request<HaveChecklist>('GET', '/api/setup/have'),
  saveHave: (chosen: string[]) =>
    request<{ chosen: string[]; turned_on: string[]; steps: string[] }>('PUT', '/api/setup/have', { chosen }),
};
