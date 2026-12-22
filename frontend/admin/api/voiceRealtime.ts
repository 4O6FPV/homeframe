/** Admin API: realtime voice (backend api/voice_realtime.py, #241). */

import { request } from './http';

export type VoiceMode = 'realtime' | 'fast';

export interface VoiceProvider {
  id: string;
  name: string;
  mode: VoiceMode;
  via: 'homeframe' | 'home_assistant';
  models: string[];
  voices: string[];
  free_tier: boolean;
}

export interface RealtimeSettings {
  enabled: boolean;
  provider: 'openai' | 'gemini';
  model: string;
  voice: string;
  screens: string[];
  /** After an answer, listen again without the wake word: when it asked something back, or always. */
  follow_up: 'asked' | 'always';
  /** An adult's yes to locks, the garage and the alarm: when, never who by id on screen. */
  sensitive: { by: string; at: string } | null;
  has_key: Record<string, boolean>;
  providers: VoiceProvider[];
  /** Wall screens: whether their voice assistant is on, and whether they hand the wake word over now. */
  screen_choices: { id: string; name: string; kind: string; voice_on: boolean; hands_over: boolean | null }[];
  /** Picked screens are on Home Assistant's pipeline instead, and why. */
  fallback: { why: 'no_key' | 'failing'; at?: string; detail?: string } | null;
  /** Screens with a realtime connection opened ahead now. */
  warm?: string[];
}

export interface RealtimeSave {
  enabled: boolean;
  provider: 'openai' | 'gemini';
  model: string;
  voice: string;
  screens: string[];
  follow_up: 'asked' | 'always';
  allow_sensitive: boolean;
  /** null keeps the stored key; '' forgets it. */
  keys: Record<string, string | null>;
}

export const voiceRealtimeApi = {
  get: () => request<RealtimeSettings>('GET', '/api/voice/realtime'),
  save: (body: RealtimeSave) => request<RealtimeSettings>('PUT', '/api/voice/realtime', body),
  test: () => request<{ ok: boolean; message: string; first_audio_s?: number }>('POST', '/api/voice/realtime/test'),
};
