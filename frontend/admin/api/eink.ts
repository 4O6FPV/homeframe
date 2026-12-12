/** Admin API: e-ink displays (Screens → E-ink; backend/homeframe/eink/admin.py). */

import { ApiError, request } from './http';
import { withBase } from '../lib/base';

export type EinkProtocol = 'trmnl' | 'esphome';
export type EinkModelId = 'reterminal_e1001' | 'waveshare_75_esp32';

export type EinkReaderClient = 'kindle' | 'kobo' | 'koreader';

/** One of the e-reader clients (backend: eink/readers.py `CLIENTS`). */
export interface EinkReaderClientInfo {
  name: string;
  url: string;
  needs: string;
}

export interface EinkRefresh {
  day_seconds: number;
  active_seconds: number;
  away_seconds: number;
  night_start: string | null;
  night_end: string | null;
  follow_sleep_state: boolean;
  low_battery: number;
  /** The least severe alert that wakes it early ('off': none). At night only 'critical' does. */
  urgent_severity: 'off' | 'info' | 'warning' | 'critical';
  urgent_seconds: number;
  /** The early-wake budget: per alert, and per day. */
  urgent_per_alert: number;
  urgent_per_day: number;
}

/** The early wakes spent so far (backend: eink/refresh.py `spend`). */
export interface EinkUrgentLog {
  day: string | null;
  today: number;
  alerts: Record<string, number>;
}

export interface EinkDisplay {
  id: string;
  name: string;
  kind: 'eink';
  protocol: EinkProtocol;
  model: string;
  model_name: string;
  status: 'pending' | 'active';
  width: number;
  height: number;
  levels: 2 | 4 | 16;
  dither: 'ordered' | 'floyd';
  image_format: 'png' | 'bmp' | 'png8';
  /** The picture turned clockwise before it is sent (a reader on its side). Absent on an old server. */
  rotation?: 0 | 90 | 180 | 270;
  /** An e-reader running a TRMNL client: which client. Null for every other display. */
  reader?: EinkReaderClient | null;
  room_id: string | null;
  board_id: string | null;
  refresh: EinkRefresh;
  /** The band along the bottom: one a day, in turn; the override instead while set. */
  notes: string[];
  note_override: string | null;
  /** The language its face is drawn in; null uses the house's. */
  locale?: string | null;
  /** Larger type for the lists, notes and footer. Absent on an old server. */
  large_text?: boolean;
  urgent?: EinkUrgentLog;
  mac: string | null;
  /** The code a waiting TRMNL shows. */
  code: string | null;
  has_key: boolean;
  last_seen: string | null;
  firmware: string | null;
  battery_voltage: number | null;
  battery_percent: number | null;
  charging: boolean | null;
  rssi: number | null;
  last_refresh_seconds: number | null;
  last_refresh_reason: string | null;
  /** It has missed its check-ins: twice its interval plus five minutes. */
  overdue?: boolean;
}

export interface EinkModel {
  id: string;
  name: string;
  protocol: EinkProtocol;
  width: number;
  height: number;
  levels: number;
  note: string;
  reader?: EinkReaderClient | null;
}

export interface EinkListing {
  displays: EinkDisplay[];
  models: EinkModel[];
  esphome_models: EinkModelId[];
  sizes: { width: number; height: number }[];
  defaults: EinkRefresh;
  /** Absent on an old server. */
  reader_clients?: Record<EinkReaderClient, EinkReaderClientInfo>;
}

/** What adding an e-reader (or its new key) answers: the key, said once, in
 *  the files its client reads. */
export interface EinkReaderKeyed {
  display: EinkDisplay;
  key: string;
  client: EinkReaderClientInfo;
  setup: { file: string; text: string }[];
}

/** What adding an ESPHome display (or a new key) answers: the key, said once. */
export interface EinkKeyed {
  display: EinkDisplay;
  key: string;
  secrets: string;
  yaml: string;
}

export interface EinkPlacement {
  name?: string;
  room_id?: string;
  board_id?: string;
}

export interface EinkPreview {
  width: number;
  height: number;
  levels: number;
  room_id?: string;
  board_id?: string;
  sample?: boolean;
  /** The display's own language (#95): its words, dates and units. Unset: the house's. */
  locale?: string;
}

/** An image URL for an `<img>`: the admin session's cookie authorizes it. */
export function previewUrl(options: EinkPreview, nonce = 0): string {
  const params = new URLSearchParams({
    width: String(options.width),
    height: String(options.height),
    levels: String(options.levels),
    sample: String(Boolean(options.sample)),
    t: String(nonce),
  });
  if (options.room_id) params.set('room_id', options.room_id);
  if (options.board_id) params.set('board_id', options.board_id);
  if (options.locale) params.set('locale', options.locale);
  return `/api/eink/preview.png?${params}`;
}

export function displayPreviewUrl(id: string, nonce = 0): string {
  return `/api/eink/displays/${encodeURIComponent(id)}/preview.png?t=${nonce}`;
}

export const einkApi = {
  einkDisplays: () => request<EinkListing>('GET', '/api/eink/displays'),
  claimEink: (body: EinkPlacement & { code: string }) =>
    request<{ display: EinkDisplay }>('POST', '/api/eink/claim', body),
  addEsphomeEink: (body: EinkPlacement & { name: string; model: EinkModelId; server: string }) =>
    request<EinkKeyed>('POST', '/api/eink/esphome', body),
  patchEink: (id: string, body: Partial<Pick<EinkDisplay, 'name' | 'levels' | 'dither' | 'refresh' | 'notes'>> & {
    /** An empty string clears it. */
    note_override?: string;
    /** A language with a catalog; an empty string goes back to the house's. */
    locale?: string;
    large_text?: boolean;
    rotation?: 0 | 90 | 180 | 270;
    room_id?: string; board_id?: string; clear_room?: boolean; clear_board?: boolean;
  }) => request<{ display: EinkDisplay }>('PATCH', `/api/eink/displays/${encodeURIComponent(id)}`, body),
  deleteEink: (id: string) => request<{ deleted: string }>('DELETE', `/api/eink/displays/${encodeURIComponent(id)}`),
  addEinkReader: (body: EinkPlacement & { name: string; model: string; server: string }) =>
    request<EinkReaderKeyed>('POST', '/api/eink/reader', body),
  newEinkKey: (id: string, server: string) =>
    request<EinkKeyed | EinkReaderKeyed>('POST', `/api/eink/displays/${encodeURIComponent(id)}/key`, undefined, { server }),
  einkConfig: async (id: string, server: string): Promise<string> => {
    const url = new URL(withBase(`/api/eink/displays/${encodeURIComponent(id)}/config.yaml`), window.location.origin);
    url.searchParams.set('server', server);
    const response = await fetch(url, { credentials: 'same-origin' });
    if (!response.ok) throw new ApiError(`${response.status} ${response.statusText}`, response.status);
    return response.text();
  },
};
