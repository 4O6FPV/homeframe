/** Admin API: Frames, screens that are photo frames and nothing else (backend api/frames.py). */

import { request } from './http';
import type { PanelInfo } from './panels';

export type FrameTransition = 'crossfade' | 'kenburns' | 'slide' | 'blur' | 'stack' | 'shuffle';
export type FrameFit = 'auto' | 'blur' | 'crop';
export type FrameCorner = 'bottom_left' | 'bottom_right' | 'top_left' | 'top_right';
export type FrameNight = 'off' | 'dim' | 'on';
export type FrameAction = 'next' | 'previous' | 'pause' | 'resume';
/** "Fit to this screen" (backend pictures/shape.py, #83). */
export type FitToScreen = 'all' | 'prefer' | 'only';

/** Photo rules (backend pictures/rules.py, #122): which of a collection's photos show, and which first. */
export interface PhotoRules {
  /** Only the photos marked as favorites in Immich. */
  favorites_only: boolean;
  /** Only photos with at least this many stars in Immich; 0 is any. */
  min_rating: number;
  /** Photos archived in Immich are left out. */
  skip_archived: boolean;
  /** Not shown again on this screen until every photo has had its turn. */
  no_repeats: boolean;
  /** Newer photos come up sooner. */
  favor_recent: boolean;
  /** Photos taken on this day in earlier years come first. */
  memories: boolean;
  /** On somebody's birthday in Immich, their photos come first. */
  birthdays: boolean;
}

export const NO_RULES: PhotoRules = {
  favorites_only: false, min_rating: 0, skip_archived: true, no_repeats: false,
  favor_recent: false, memories: false, birthdays: false,
};

/** A room's photos (Room.photos): what its screens show unless one has its own. */
export interface RoomPhotos {
  /** Another room's id: that room's photos and rules; the rest is then not read. */
  same_as: string | null;
  albums: string[];
  order: 'shuffle' | 'newest' | 'oldest';
  videos: boolean;
  leave_out: string[];
  rules: PhotoRules;
}

/** An album "Show a photo now" picks from (backend pictures/send.py). */
export interface PickAlbum { id: string; name: string; kind: string }
export interface PickPhoto { ref: string; url: string; taken: string | null }
export interface PickPage { album: string; total: number; offset: number; photos: PickPhoto[] }
export interface ShownNow { ok: boolean; walls: string[]; tvs: string[]; held: string[]; shown: number }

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
  /** shuffle: a new order every round; album: the album's own order;
   *  newest / oldest: by when each was taken (#83). */
  order: 'shuffle' | 'album' | 'newest' | 'oldest';
  /** Short Immich clips among the photos, muted (#83). */
  videos: boolean;
  /** Immich person ids whose photos and clips never show here (#83). */
  leave_out: string[];
  /** Favorites only, a rating, no repeats, recent photos and memories first (#122). */
  rules?: PhotoRules;
  /** Two portraits side by side on a landscape screen. */
  pair_portraits: boolean;
  fit: FrameFit;
  /** all: every photo; prefer: the ones that fit this screen first; only: those alone. */
  fit_to_screen: FitToScreen;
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
  /** The Frame's own sleep signal instead of the house's (#105). */
  night_entity?: string | null;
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

/** One photo in a Frame's "Best for this screen" strip, best first. */
export interface FitSuggestion {
  /** "i/<asset>" (Immich) or "u/<id>" (an upload) … */
  ref: string;
  url: string;
  w: number | null;
  h: number | null;
  mp: number | null;
  fits: boolean;
  /** Whether its shape is known at all. */
  known: boolean;
  /** A portrait that shares a wide screen with another. */
  paired: boolean;
  fav: boolean;
  taken: string | null;
  /** Already in the albums this screen shows. */
  in_rotation: boolean;
}

/** An album a suggested photo can be added to. */
export interface FitTarget {
  id: string;
  name: string;
  /** immich: added in Immich; upload: a copy kept by Homeframe. */
  kind: 'immich' | 'upload';
  /** One of the albums this screen shows. */
  shown: boolean;
}

export interface FitSuggestions {
  screen: { w: number; h: number; source: 'screen' | 'reported' | 'assumed' };
  mode: FitToScreen;
  pair: boolean;
  scope: 'albums' | 'library';
  total: number;
  fitting: number;
  unknown: number;
  photos: FitSuggestion[];
  targets: FitTarget[];
  /** Immich is set up, so the whole library can be looked in. */
  immich: boolean;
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
  /** The photos that fit this screen best, from its albums or the whole Immich library. */
  frameSuggestions: (id: string, scope: 'albums' | 'library' = 'albums') =>
    request<FitSuggestions>('GET', `${framePath(id)}/suggestions?scope=${scope}`),
  /** One of them into an album: Immich's (added there) or Homeframe's own (a copy). */
  addSuggestion: (id: string, ref: string, album: string) =>
    request<{ ok: boolean; album: string; name: string; kind: string }>('POST', `${framePath(id)}/suggestions/add`, { ref, album }),
  /** The albums a photo can be picked from to show now (#122); an admin also gets all of Immich. */
  pickAlbums: () => request<{ albums: PickAlbum[] }>('GET', '/api/photos/pick'),
  /** One album's photos, newest first, a page at a time. */
  pickPhotos: (album: string, offset = 0, limit = 60) =>
    request<PickPage>('GET', `/api/photos/pick/${encodeURIComponent(album)}?offset=${offset}&limit=${limit}`),
  /** A library photo onto a screen ("screen:<id>"), a room's screens or every screen, now. */
  showPhotoNow: (body: { ref: string; album: string; target: string; caption?: string; seconds?: number }) =>
    request<ShownNow>('POST', '/api/photos/show', body),
};
