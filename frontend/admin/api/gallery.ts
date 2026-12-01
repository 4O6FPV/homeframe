/**
 * Admin API: the community gallery (backend api/gallery.py). The server reads
 * the published list and the pictures, so the browser only ever talks to this
 * Homeframe; installing stages the file for the usual review (api/packages.ts).
 */

import { request } from './http';
import type { Staged } from './packages';

export interface GalleryEntry {
  id: string;
  kind: 'board' | 'theme';
  title: string;
  /** A GitHub handle. */
  author: string;
  description: string;
  devices: string[];
  requires: { id: string; name: string }[];
  license: string;
  /** This server's re-encoded copy of the picture. */
  preview: string;
  preview_alt: string;
  preview_size: [number, number];
  /** "Try in the demo": the published demo, opened on the closest screen; null when it has none. */
  demo: string | null;
  /** A theme's shipped starting point, which is what the demo shows. */
  based_on: string | null;
  based_on_name: string | null;
  /** The file itself, on the gallery's site. */
  download: string;
  sha256: string;
  installed: boolean;
}

export interface GalleryListing {
  /** The host the list came from. */
  source: string;
  /** The gallery's page on the docs site. */
  page: string;
  /** How to share your own (the contributor guide). */
  contribute: string;
  /** Entries the list had that this Homeframe can't read (a newer kind). */
  skipped: number;
  entries: GalleryEntry[];
}

export const galleryApi = {
  galleryEntries: (fresh = false) =>
    request<GalleryListing>('GET', fresh ? '/api/gallery?fresh=true' : '/api/gallery'),
  /** Downloads the entry's file on the server, checks it against the list, and holds it for review. */
  stageGalleryEntry: (id: string) =>
    request<Staged>('POST', `/api/gallery/${encodeURIComponent(id)}/stage`, {}),
};
