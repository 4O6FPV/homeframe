/**
 * Alarm clocks (backend api/alarms.py), for the admin's Alarms page, spread
 * into `api` (api.ts) like every area. Every alarm call answers with the whole
 * alarms state, the same body the screens are pushed. The sound library and
 * the defaults new alarms start from answer with themselves.
 */

import { request, requestUpload } from './http';

/** A sound's id in the library (`SoundInfo.id`); the first screens' `gentle` and `classic` still are. */
export type AlarmSound = string;

export type SoundKind = 'alarm' | 'sleep';
/** `builtin`: made for Homeframe; `recorded`: a free recording, credited; `upload`: the household's own. */
export type SoundSource = 'builtin' | 'recorded' | 'upload';

/** One sound in the library (backend alarms/sounds.py). */
export interface SoundInfo {
  id: string;
  name: string;
  description: string;
  kind: SoundKind;
  source: SoundSource;
  /** Its length; null when the server does not know (an upload). */
  seconds: number | null;
  /** Who recorded it and its license, for a recording. */
  credit: string | null;
  /** Where its file plays from, no sign-in needed. */
  url: string;
}

/**
 * What every new alarm set on a screen starts from (GET/PUT /api/alarms/defaults):
 * a screen then only asks for the time and the days.
 */
export interface AlarmDefaults {
  sound: AlarmSound;
  sounds: AlarmSound[];
  rise_seconds: number;
  volume: number;
  snooze_minutes: number;
  skip_when_away: boolean;
  wake: AlarmWake;
  speakers: string[];
  /** A screen's id → the person whose an alarm set on it is. */
  person_by_panel: Record<string, string>;
  /** A screen's id → the Home Assistant speaker its sleep sounds play on instead. */
  sleep_speaker_by_panel?: Record<string, string>;
  /** A sleep sound a bedside starts when its person gets into bed; off unless enabled. */
  bedtime_sound?: BedtimeSound;
}

export interface BedtimeSound {
  enabled: boolean;
  sound: string;
  volume: number;
  /** How long it plays; 0 is until the next alarm there. */
  minutes: number;
}

/** The optional wake routine: lights that rise before the alarm, covers that open at it. */
export interface AlarmWake {
  /** light.* ids, ramped up to `brightness`. */
  lights: string[];
  /** 1..100, the final percentage. */
  brightness: number;
  /** 0: no ramp; 1..60: the lights (and the screens, with `screen`) start this long before the alarm. */
  lead_minutes: number;
  /** cover.* ids, opened at alarm time. */
  covers: string[];
  /** The alarm's own screens brighten over `lead_minutes` too, under a warm glow. Absent from an older server. */
  screen?: boolean;
}

export interface Alarm {
  id: string;
  label: string;
  /** "HH:MM", 24 h, house time. */
  time: string;
  /** 0 Monday … 6 Sunday; empty rings once, then switches itself off. */
  days: number[];
  enabled: boolean;
  /** A person's id; null is nobody in particular. */
  person: string | null;
  /** The panels it rings on; never empty. */
  panels: string[];
  snooze_minutes: number;
  /** What it rings with when `sounds` is empty. */
  sound: AlarmSound;
  /** Sounds taken in turn, a different one each day; empty: always `sound`. */
  sounds: AlarmSound[];
  /** 0..1800: how long it takes to rise from quiet to `volume`; 0 rings at `volume` at once. */
  rise_seconds: number;
  /** 10..100, a share of the screen's (or speaker's) full volume. */
  volume: number;
  /** media_player.* ids that ring it too. */
  speakers: string[];
  skip_when_away: boolean;
  skip_next: boolean;
  wake: AlarmWake;
  /** A one-off on one calendar date ("2026-11-03"), only without `days`. */
  date?: string | null;
  /** `voice`: a mirror of a Home Assistant voice alarm, changed only there. */
  source?: 'homeframe' | 'voice';
}

export type AlarmFields = Omit<Alarm, 'id'>;

export interface AlarmUpcoming {
  alarm_id: string;
  /** Epoch ms. */
  at: number;
  panels: string[];
}

export interface AlarmRinging {
  alarm_id: string;
  occurrence_at: number;
  since: number;
  /** Set while snoozed: it rings again then. */
  snoozed_until: number | null;
  panels: string[];
}

export interface AlarmsState {
  type?: 'alarms';
  /** The server's clock, epoch ms. */
  now: number;
  revision: number;
  alarms: Alarm[];
  upcoming: AlarmUpcoming[];
  ringing: AlarmRinging[];
}

const at = (id: string) => `/api/alarms/${encodeURIComponent(id)}`;
const sound = (id: string) => `/api/alarms/sounds/${encodeURIComponent(id)}`;

export const alarmsApi = {
  alarms: () => request<AlarmsState>('GET', '/api/alarms'),
  createAlarm: (fields: AlarmFields) => request<AlarmsState>('POST', '/api/alarms', fields),
  updateAlarm: (id: string, patch: Partial<AlarmFields>) => request<AlarmsState>('PATCH', at(id), patch),
  deleteAlarm: (id: string) => request<AlarmsState>('DELETE', at(id)),
  snoozeAlarm: (id: string) => request<AlarmsState>('POST', `${at(id)}/snooze`),
  dismissAlarm: (id: string) => request<AlarmsState>('POST', `${at(id)}/dismiss`),
  toggleSkipNext: (id: string) => request<AlarmsState>('POST', `${at(id)}/skip-next`),

  alarmSounds: () => request<{ sounds: SoundInfo[] }>('GET', '/api/alarms/sounds'),
  /** MP3, OGG, M4A, AAC, WAV or FLAC up to 25 MB; a 422 says what was wrong with it. */
  uploadAlarmSound: (file: File, name: string, kind: SoundKind, onProgress?: (fraction: number) => void) => {
    const form = new FormData();
    form.append('file', file);
    form.append('name', name);
    form.append('kind', kind);
    return requestUpload<SoundInfo>('POST', '/api/alarms/sounds', form, onProgress);
  },
  /** Uploads only. */
  changeAlarmSound: (id: string, patch: { name?: string; kind?: SoundKind }) =>
    request<SoundInfo>('PATCH', sound(id), patch),
  /** Uploads only; a 409 names the alarms that still ring with it. */
  deleteAlarmSound: (id: string) => request<{ ok: boolean }>('DELETE', sound(id)),

  alarmDefaults: () => request<AlarmDefaults>('GET', '/api/alarms/defaults'),
  saveAlarmDefaults: (defaults: Partial<AlarmDefaults>) => request<AlarmDefaults>('PUT', '/api/alarms/defaults', defaults),
};
