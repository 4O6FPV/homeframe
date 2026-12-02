/** Admin API: Frames, screens that are photo frames and nothing else (backend api/frames.py). */

import { request } from './http';
import type { PanelInfo } from './panels';

export type FrameTransition = 'crossfade' | 'kenburns' | 'slide' | 'blur' | 'stack' | 'shuffle';
export type FrameFit = 'auto' | 'blur' | 'crop';
export type FrameCorner = 'bottom_left' | 'bottom_right' | 'top_left' | 'top_right';
export type FrameNight = 'off' | 'dim' | 'on';
export type FrameAction = 'next' | 'previous' | 'pause' | 'resume';

/** The quiet corner (models/frame.py FrameExtras). */
export interface FrameExtras {
  time: boolean;
  date: boolean;
  weather: boolean;
  next_event: boolean;
  /** When the photo was taken (Immich photos only). */
  caption: boolean;
  /** Where, as well: off unless somebody chose it. */
  caption_place: boolean;
}

/** A Frame's settings (models/frame.py FrameSettings). */
export interface FrameSettings {
  /** Library album ids; empty: the screen's screensaver photos. */
  albums: string[];
  /** Seconds a photo shows; null: the screensaver's pace. */
  interval_seconds: number | null;
  transition: FrameTransition;
  /** shuffle: a new order every round; album: the album's own order. */
  order: 'shuffle' | 'album';
  /** Two portraits side by side on a landscape screen. */
  pair_portraits: boolean;
  fit: FrameFit;
  extras: FrameExtras;
  corner: FrameCorner;
  /** The weather entity the corner reads; null finds the first one. */
  weather: string | null;
  /** The calendars "next event" reads. */
  calendars: string[];
  /** 1..100, by day. */
  brightness: number;
  /** "HH:MM", both or neither. */
  dim_start: string | null;
  dim_end: string | null;
  /** 5..100 */
  dim_level: number;
  night: FrameNight;
  night_start: string | null;
  night_end: string | null;
  follow_house_night: boolean;
  /** 1..100 */
  night_level: number;
  /** Off after this many minutes with nobody in the room; 0: always on. */
  presence_minutes: number;
  wake_on: string[];
}

export interface FrameState {
  /** null: the screen is not a Frame. */
  frame: FrameSettings | null;
  defaults: FrameSettings;
  paused: boolean;
  /** The screen has no backlight Homeframe can set: the page draws the dimming. */
  page_dims: boolean;
  /** The house has a sleep entity (Design → Look) to follow. */
  house_night: boolean;
}

const framePath = (id: string) => `/api/panels/${encodeURIComponent(id)}/frame`;

export const framesApi = {
  getFrame: (id: string) => request<FrameState>('GET', framePath(id)),
  /** Makes the screen a Frame, or saves a Frame's settings. A Fully Kiosk tablet is refused (422). */
  putFrame: (id: string, settings: FrameSettings) => request<PanelInfo>('PUT', framePath(id), settings),
  /** Back to an ordinary screen, on its own or its room's board. */
  deleteFrame: (id: string) => request<PanelInfo>('DELETE', framePath(id)),
  /** `delivered` 0: the Frame is not connected right now. */
  frameCommand: (id: string, action: FrameAction) =>
    request<{ ok: boolean; delivered: number; paused: boolean }>('POST', `${framePath(id)}/command`, { action }),
};
