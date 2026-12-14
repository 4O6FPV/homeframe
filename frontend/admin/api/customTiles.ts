/**
 * Admin API: custom tiles (#42, backend api/custom_tiles.py). A tile arrives
 * as a file the admin chose; the server checks it and keeps it under its
 * content hash, which is what a board approves.
 */

import { request, requestBytes } from './http';
import { withBase } from '../lib/base';
import { getLocale } from '../../src/core/i18n.js';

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

/** A manifest's name, description and slot labels in one more language. */
export interface TileWords {
  name?: string;
  description?: string;
  labels?: Record<string, string>;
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
  /** The manifest's words in other languages (#269), by language tag: only what it gives. */
  translations?: Record<string, TileWords>;
  /** The content hash a board pins. */
  hash: string;
  bytes: number;
  used_by?: { board: string; name: string }[];
  /** Installed from the gallery, with the maintainers' signature on exactly this version (the listing only). */
  reviewed?: boolean;
  /** Why the community gallery withdrew it; it no longer runs anywhere. */
  revoked?: RevokeReason | null;
}

export type RevokeReason = 'security' | 'broken' | 'withdrawn';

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
  /** The gallery withdrew this exact file: it can't be added. */
  revoked?: RevokeReason | null;
  other_versions: { version: string; hash: string }[];
  /** A tile from the gallery: whose it is, and that its signature verified. */
  gallery?: { id: string; title: string; author: string; license: string; preview: string; preview_alt: string; reviewed: true };
}

/**
 * The tile in the admin's language: its name, description and slot labels
 * from the manifest's `translations` (the whole tag, then its language), each
 * falling back to the manifest's own (English) words.
 */
export function localizeTile(tile: TileVersion, tag: string = getLocale()): TileVersion {
  const all = tile.translations ?? {};
  const words = all[tag] ?? all[tag.split('-')[0] ?? tag];
  if (!words) return tile;
  return {
    ...tile,
    name: words.name || tile.name,
    description: words.description || tile.description,
    entities: tile.entities.map((slot) => ({ ...slot, label: words.labels?.[slot.slot] || slot.label })),
  };
}

function localizeListing(listing: CustomTilesListing): CustomTilesListing {
  return {
    ...listing,
    tiles: listing.tiles.map((tile) => {
      const versions = tile.versions.map((version) => localizeTile(version));
      return { ...tile, name: versions[0]?.name ?? tile.name, versions };
    }),
  };
}

export const customTilesApi = {
  customTiles: () => request<CustomTilesListing>('GET', '/api/custom-tiles').then(localizeListing),
  /** What a file is and everything it asks for; installs nothing. */
  inspectCustomTile: (file: Blob) =>
    requestBytes<InspectedTile>('/api/custom-tiles/inspect', file).then((out) => ({ ...out, tile: localizeTile(out.tile) })),
  installCustomTile: (file: Blob) =>
    requestBytes<{ tile: TileVersion; new: boolean }>('/api/custom-tiles', file).then((out) => ({ ...out, tile: localizeTile(out.tile) })),
  /** A gallery tile, downloaded and checked against the maintainers' signature; installs nothing. */
  reviewGalleryTile: (id: string) =>
    request<InspectedTile>('POST', `/api/gallery/${encodeURIComponent(id)}/tile`, {}).then((out) => ({ ...out, tile: localizeTile(out.tile) })),
  /** Install exactly the fingerprint the admin reviewed. */
  installGalleryTile: (id: string, fingerprint: string) =>
    request<{ tile: TileVersion; new: boolean }>('POST', `/api/gallery/${encodeURIComponent(id)}/tile/install`, { fingerprint })
      .then((out) => ({ ...out, tile: localizeTile(out.tile) })),
  removeCustomTile: (id: string, hash?: string) =>
    request<{ ok: boolean }>('DELETE', `/api/custom-tiles/${encodeURIComponent(id)}`, undefined, hash ? { hash } : undefined),
  clearCustomTileProblems: (id: string) =>
    request<{ ok: boolean }>('DELETE', `/api/custom-tiles/${encodeURIComponent(id)}/problems`),
  /** The package as a file to share (a download link). */
  customTileExportUrl: (id: string, hash: string) =>
    withBase(`/api/custom-tiles/export/${encodeURIComponent(id)}/${encodeURIComponent(hash)}`),
};
