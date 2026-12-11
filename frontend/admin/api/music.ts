/**
 * Music mode (backend api/music_mode.py, docs/MUSIC-MODE.md), for the admin's
 * Rooms & people → Music page, spread into `api` (api.ts) like every area.
 *
 * The settings carry no revision (the backend's `music_mode` record is written
 * whole by this one page), so a save is a plain PUT of the whole object.
 */

import { request } from './http';

export type MusicAudio = 'speaker' | 'tv';

/** One room of the registry (`settings.rooms[]`). */
export interface MusicRoomSetting {
  /** `^[a-z0-9_-]{1,64}$`, unique. */
  id: string;
  name: string;
  /** The Music Assistant player that makes this room's sound; one room per player. */
  player_id: string;
  audio: MusicAudio;
  /** A Homeframe TV id, or none. */
  tv: string | null;
  /** 0-100; null is no cap. */
  normal_volume: number | null;
  /** 0-100, or keep what it was at. */
  start_volume: number | 'keep';
  /** Adding the room turns its TV on. */
  wake_tv: boolean;
  /** Part of `rooms: "all"`. */
  everywhere: boolean;
}

/** "Follow me" (docs/help/music-follow.md): where the music may follow a person, and how. */
export interface MusicFollowSettings {
  dwell_seconds: number;
  flap_seconds: number;
  overlap_seconds: number;
  grace_seconds: number;
  fade_seconds: number;
  /** Room id -> the loudest it plays while followed. */
  caps: Record<string, number>;
  default_cap: number;
  excluded_rooms: string[];
  /** HH:MM, local. */
  night_start: string;
  night_end: string;
  /** Bedrooms the music may follow into at night. */
  night_rooms: string[];
  tv_rooms: boolean;
}

export interface MusicModeSettings {
  /** null: the discovered rooms. */
  rooms: MusicRoomSetting[] | null;
  /** Room ids, preferred leader first. */
  leader_order: string[];
  /** 0-1440; 0 is never. */
  idle_minutes: number;
  tv_in_speaker_rooms: boolean;
  /** 0.5-10. */
  pushes_per_second: number;
  /** 0.5-30. */
  tv_drift_seconds: number;
  /** 0-100 or null: what discovered rooms get. */
  default_normal_volume: number | null;
  /** Absent from a server older than the feature: then it is not sent back either. */
  follow?: MusicFollowSettings;
}

export interface MusicModeSettingsBody {
  settings: MusicModeSettings;
  /** The rooms the session actually uses: the stored ones, or the discovered. */
  rooms: MusicRoomSetting[];
  /** True while `settings.rooms` is null. */
  discovered: boolean;
}

export interface MusicPlayer {
  id: string;
  name: string;
  provider: string;
  type: string;
  available: boolean;
  /** Empty: it cannot join a speaker group (a Cast TV, say). */
  can_group_with: string[];
  volume: number | null;
}

export interface MusicModeDiscovered {
  players: MusicPlayer[];
  tvs: { id: string; name: string; room: string | null; online: boolean }[];
  house_rooms: { id: string; name: string }[];
  /** The registry these would make. */
  rooms: MusicRoomSetting[];
}

export interface MusicModeRoomState {
  id: string;
  name: string;
  in: boolean;
  available: boolean;
  audio: MusicAudio;
  tv: string | null;
  volume: number | null;
  muted: boolean;
  playing: boolean;
}

/** The session (`GET /api/music/mode`); only what the admin draws is typed. */
export interface MusicModeState {
  active: boolean;
  rooms: MusicModeRoomState[];
  volume?: number | null;
  now_playing?: { state: string; title?: string | null; artist?: string | null } | null;
  started_at?: number | null;
}

export const musicModeApi = {
  musicModeSettings: () => request<MusicModeSettingsBody>('GET', '/api/music/mode/settings'),
  saveMusicModeSettings: (settings: MusicModeSettings) =>
    request<MusicModeSettingsBody>('PUT', '/api/music/mode/settings', settings),
  musicModeDiscovered: () => request<MusicModeDiscovered>('GET', '/api/music/mode/discovered'),
  musicModeState: () => request<MusicModeState>('GET', '/api/music/mode'),
  endMusicMode: () => request<MusicModeState>('POST', '/api/music/mode/end'),
};
