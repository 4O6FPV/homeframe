/**
 * Admin API: a wall screen's microphone, speaker and camera, and its voice
 * satellite (#232; backend api/screen_av.py). Kept out of `api` on purpose:
 * only the screen's sound section uses it, and that section loads on demand.
 */

import { withBase } from '../lib/base';
import { request } from './http';
import type { TabletVoice } from './panels';

export type AvBus = 'usb' | 'bluetooth' | 'built_in' | 'hdmi';
export interface AvDevice { id: string; name: string; bus: AvBus; picture?: CameraPicture | null }
/** What a camera offers for its picture (agent picture.py): Motion-JPEG sizes, and a sharpness range when it has one. */
export interface CameraPicture {
  sizes?: string[];
  sharpness?: { min: number; max: number; default?: number | null; value?: number | null } | null;
}
export interface AvDevices {
  audio: {
    ok: boolean;
    why?: 'no_tools' | 'no_service' | null;
    inputs: AvDevice[];
    outputs: AvDevice[];
    /** The kernel's sound cards, while the sound server is not set up. */
    hardware?: Array<{ name: string; bus: AvBus; capture: boolean }>;
  };
  cameras: AvDevice[];
  picked: {
    microphone: string | null; microphone_auto: boolean;
    speaker: string | null; speaker_auto: boolean;
    camera: string | null; camera_auto: boolean;
  };
}
export interface AvSettings {
  microphone: string | null;
  speaker: string | null;
  camera: string | null;
  speaker_volume: number | null;
  microphone_volume: number | null;
  voice_muted: boolean;
  /** How readily the wake word wakes the screen; null is each wake word's own. */
  wake_sensitivity?: 'less' | 'more' | 'most' | null;
  /** Live intercom calls on this wall, with its microphone and speaker (#242). Off as it comes. */
  intercom?: boolean;
  /** ... and its camera shown to the other end while a call is live. Off as it comes. */
  intercom_camera?: boolean;
}
export type AvTestKind = 'microphone' | 'speaker' | 'camera';
export interface AvTest {
  id: string;
  test: AvTestKind;
  state: 'running' | 'done';
  ok?: boolean;
  result?: string;
  device?: string | null;
  peak_db?: number | null;
  rms_db?: number | null;
  series?: number[];
  volume?: number | null;
  /** The speaker test: the voice assistant's own level the sound was played at. */
  voice_volume?: number | null;
  still?: boolean;
  at?: string;
  /** `fixing`: the microphone sent no data; the screen restarts it and tests again. */
  stage?: 'fixing';
}
/** How the screen's sound setup stands (the root helper's `sound` job). */
export interface AvSetup {
  state: 'asked' | 'running' | 'done' | 'failed';
  reason?: string | null;
  voice?: boolean;
  at?: string | null;
}
export interface WallVoiceStatus {
  service: 'off' | 'not_installed' | 'installing' | 'starting' | 'running' | 'error';
  why?: string | null;
  connected?: boolean | null;
  installed?: boolean | null;
  supported?: boolean | null;
  /** The assistant's own playback level, percent, while it runs. */
  volume?: number | null;
}
export type WallVoice = TabletVoice & {
  device_name?: string;
  held_by?: string;
  held_why?: string;
  scoped?: string;
  status?: WallVoiceStatus | null;
};
export interface AvView {
  settings: AvSettings;
  devices: AvDevices | null;
  devices_at?: string | null;
  connected: boolean;
  voice: WallVoice;
  test: AvTest | null;
  setup?: AvSetup | null;
}

const path = (id: string) => `/api/panels/${encodeURIComponent(id)}`;

export const screenAvApi = {
  get: (id: string) => request<AvView>('GET', `${path(id)}/av`),
  save: (id: string, body: Partial<AvSettings>) => request<AvView>('PUT', `${path(id)}/av`, body),
  startTest: (id: string, body: { test: AvTestKind; device?: string; volume?: number }) =>
    request<AvTest>('POST', `${path(id)}/av/test`, body),
  test: (id: string) => request<{ test: AvTest | null }>('GET', `${path(id)}/av/test`),
  /** The camera test's still, by the test's id so a new one is never a cached one. */
  stillUrl: (id: string, testId: string) => withBase(`${path(id)}/av/still?t=${encodeURIComponent(testId)}`),
  setup: (id: string) => request<{ delivered: boolean; setup?: AvSetup | null }>('POST', `${path(id)}/av/setup`),
  setVoice: (id: string, body: Partial<TabletVoice>) => request<WallVoice>('PUT', `${path(id)}/voice`, body),
};
