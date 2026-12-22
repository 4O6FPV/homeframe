/** Admin API: small ESP32 touchscreens as room screens (backend api/esp_screens.py, #58). */

import { ApiError, request } from './http';
import { withBase } from '../lib/base';

export interface EspBoard {
  id: string;
  name: string;
  width: number;
  height: number;
  note: string;
  /** How it can be mounted, in degrees: 0, or 180 for upside down. */
  rotations: number[];
  /** Where its pins came from. */
  sources: { title: string; url: string }[];
}

export interface EspScreen {
  id: string;
  name: string;
  kind: 'esp';
  model: string;
  model_name: string;
  width: number;
  height: number;
  room_id: string | null;
  board_id: string | null;
  locale: string | null;
  /** How it is mounted: 0, or 180 for upside down. */
  rotation: number;
  has_key: boolean;
  last_seen: string | null;
  firmware: string | null;
  rssi: number | null;
}

export interface EspListing {
  screens: EspScreen[];
  boards: EspBoard[];
  /** False in a house without Home Assistant: a screen there has no buttons. */
  home_assistant: boolean;
  /** The ESPHome version the configs are checked with. */
  esphome_version: string;
}

/** What a config puts on the screen. */
export interface EspSummary {
  home_assistant: boolean;
  controls: boolean;
  lights: number;
  light_tiles: string[];
  scenes: string[];
  climate: string | null;
  media: string | null;
  /** A right-to-left house: the screen's own few words are in English. */
}

/** What adding a screen (or a new key) answers: the keys, said once. */
export interface EspKeyed {
  screen: EspScreen;
  key: string;
  secrets: string;
  yaml: string;
  summary: EspSummary;
}

const path = (id: string) => `/api/esp/screens/${encodeURIComponent(id)}`;

/** The address the config downloads from: the admin session's cookie authorizes it. */
export function espConfigUrl(id: string, server: string): string {
  return withBase(`${path(id)}/config.yaml?server=${encodeURIComponent(server)}`);
}

export const espApi = {
  espScreens: () => request<EspListing>('GET', '/api/esp/screens'),
  addEspScreen: (body: { name: string; model: string; server: string; room_id?: string }) =>
    request<EspKeyed>('POST', '/api/esp/screens', body),
  /** `room_id: ''` is no room; `locale: ''` is the house's language. */
  patchEspScreen: (id: string, body: { room_id: string; locale: string; rotation: number }) =>
    request<{ screen: EspScreen }>('PATCH', path(id), {
      ...(body.room_id ? { room_id: body.room_id } : { clear_room: true }),
      locale: body.locale,
      rotation: body.rotation,
    }),
  deleteEspScreen: (id: string) => request<{ deleted: string }>('DELETE', path(id)),
  newEspKey: (id: string, server: string) =>
    request<EspKeyed>('POST', `${path(id)}/key`, undefined, { server }),
  espConfig: async (id: string, server: string): Promise<string> => {
    const response = await fetch(new URL(espConfigUrl(id, server), window.location.origin), { credentials: 'same-origin' });
    if (!response.ok) throw new ApiError(`${response.status} ${response.statusText}`, response.status);
    return response.text();
  },
};
