/**
 * Admin API: custom tiles (#42, backend api/custom_tiles.py). A tile arrives
 * as a file the admin chose; the server checks it and keeps it under its
 * content hash, which is what a board approves.
 */

import { request, requestBytes } from './http';
import { withBase } from '../lib/base';

/** One entity a tile asks for (the manifest's slot). */
export interface TileSlot {
  slot: string;
  label: string;
  /** The kinds of entity that fit. */
  domains: string[];
  /** What it reads beside the state, its name and its unit. */
  attributes: string[];
  /** `domain.service` actions it wants on the entity. */
  actions: string[];
  optional: boolean;
}

export interface TileVersion {
  id: string;
  name: string;
  version: string;
  api: number;
  description: string;
  author: string;
  license: string;
  entities: TileSlot[];
  /** The content hash a board pins. */
  hash: string;
  bytes: number;
  used_by?: { board: string; name: string }[];
}

export interface TileProblem {
  tile: string;
  hash: string;
  reason: 'load' | 'unresponsive' | 'flood' | 'protocol' | 'navigation' | 'crash';
  board: string;
  screen: string;
  at: string;
  count: number;
}

export interface CustomTilesListing {
  enabled: boolean;
  api_versions: number[];
  limits: { js_bytes: number; css_bytes: number; file_bytes: number; per_board: number };
  tiles: { id: string; name: string; versions: TileVersion[] }[];
  problems: TileProblem[];
}

export interface InspectedTile {
  tile: TileVersion;
  installed: boolean;
  other_versions: { version: string; hash: string }[];
}

export const customTilesApi = {
  customTiles: () => request<CustomTilesListing>('GET', '/api/custom-tiles'),
  /** What a file is and everything it asks for; installs nothing. */
  inspectCustomTile: (file: Blob) => requestBytes<InspectedTile>('/api/custom-tiles/inspect', file),
  installCustomTile: (file: Blob) => requestBytes<{ tile: TileVersion; new: boolean }>('/api/custom-tiles', file),
  removeCustomTile: (id: string, hash?: string) =>
    request<{ ok: boolean }>('DELETE', `/api/custom-tiles/${encodeURIComponent(id)}`, undefined, hash ? { hash } : undefined),
  clearCustomTileProblems: (id: string) =>
    request<{ ok: boolean }>('DELETE', `/api/custom-tiles/${encodeURIComponent(id)}/problems`),
  /** The package as a file to share (a download link). */
  customTileExportUrl: (id: string, hash: string) =>
    withBase(`/api/custom-tiles/export/${encodeURIComponent(id)}/${encodeURIComponent(hash)}`),
};
