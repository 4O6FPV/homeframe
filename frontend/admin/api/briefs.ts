/** Admin API: morning briefs (backend api/briefs.py), in shadow mode only. */

import { request } from './http';

export type BriefSectionId = 'weather' | 'events' | 'leave_by' | 'doors' | 'car' | 'bins' | 'reminders' | 'sleep';
export type BriefTriggerKind = 'left_bedroom' | 'off_charger' | 'awake' | 'first_motion' | 'time';
export type BriefGuardKind = 'away' | 'vacation' | 'guests' | 'asleep';

export interface BriefTrigger {
  kind: BriefTriggerKind;
  entity: string | null;
  from_states: string[];
  to_states: string[];
  hold_s: number;
  at: string | null;
  person: string | null;
  on_days: 'any' | 'workdays' | 'days_off';
}

export interface Brief {
  id: string;
  name: string;
  on: boolean;
  /** Person entities; empty is whoever is up. */
  people: string[];
  sections: Array<{ id: BriefSectionId; on: boolean }>;
  speaks: { on: boolean; voice: 'short' | 'full' };
  when: {
    start: string;
    end: string;
    days: 'workdays' | 'every_day';
    workday_entity: string | null;
    once_a_day: boolean;
    triggers: BriefTrigger[];
    never_when: Array<{ kind: BriefGuardKind; entity: string | null }>;
    follow_entity: string | null;
  };
  where: {
    screens: boolean;
    screen_rooms: string[];
    tv_minutes: number | null;
    speakers: boolean;
    speaker_rooms: string[];
    default_room: string | null;
    /** A room without a speaker → the room it speaks in. */
    speak_for: Record<string, string>;
    /** Where the person is, for the speaker, read in this order (from Home Assistant's rule). */
    room_from: Array<{ entity: string; unless: string | null }>;
    phones: boolean;
  };
  mode: 'shadow';
  source: { kind: 'home_assistant'; automation: string | null; name: string | null; done_entity: string | null; imported_at: string | null } | null;
  revision: number;
}

export interface BriefPreview {
  person: string | null;
  voice: 'short' | 'full';
  words: { full: string; short: string };
  facts: string[];
  now: { would: boolean; reason: string; sentence: string };
}

export interface ShadowEntry {
  kind: 'homeframe' | 'home_assistant';
  at: string;
  date: string;
  person: string | null;
  name: string;
  would?: boolean;
  reason?: string;
  trigger?: BriefTriggerKind;
  room?: string | null;
  speak_room?: string | null;
  sentence: string;
}

/** One person's sensors from the import: what it set, what it left (the admin's pick), what it found. */
export interface BriefImportedSensors {
  person: string;
  set: { travel_time?: string; sleep_duration?: string };
  kept: { travel_time?: string; sleep_duration?: string };
  found: { travel_time?: string; sleep_duration?: string };
}

export const briefsApi = {
  listBriefs: () => request<{ briefs: Brief[] }>('GET', '/api/briefs'),
  createBrief: (body: { name: string; people: string[] }) => request<{ brief: Brief }>('POST', '/api/briefs', body),
  saveBrief: (brief: Brief) => request<{ brief: Brief }>('PUT', `/api/briefs/${encodeURIComponent(brief.id)}`, brief),
  deleteBrief: (id: string) => request<void>('DELETE', `/api/briefs/${encodeURIComponent(id)}`),
  briefPreview: (id: string, person?: string | null) =>
    request<BriefPreview>('GET', `/api/briefs/${encodeURIComponent(id)}/preview`, undefined, { person: person ?? undefined }),
  briefShadow: (id: string) =>
    request<{ entries: ShadowEntry[]; summary: { mornings: number; matched: number } }>('GET', `/api/briefs/${encodeURIComponent(id)}/shadow`),
  /** Saves the briefs not already here, and fills each person's empty travel-time and sleep
   *  sensors with the ones Home Assistant's brief reads (`set`); the admin's own picks stay (`kept`). */
  importBriefs: () => request<{ added: Brief[]; kept: string[]; people?: BriefImportedSensors[] }>('POST', '/api/briefs/import'),
};
