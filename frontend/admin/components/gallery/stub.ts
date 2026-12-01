/**
 * Share… → Export for the gallery: a folder for the community gallery, as a
 * zip, ready to drop into the repository's gallery/ (docs/SUBMIT-TO-GALLERY.md):
 *
 *   <id>/<id>.homeframe   the file, exactly as Download makes it
 *   <id>/gallery.json     what the gallery says about it, filled in as far as
 *                         this Homeframe knows; the sharer adds their GitHub
 *                         handle, a description if there is none, the picture's
 *                         alt text, and the demo link if one fits
 *
 * The picture is theirs to take (from the demo, never their own house), so
 * the folder has none; the check (`python -m homeframe.packages.gallery check`)
 * says what is still missing.
 */

import type { ExportResult } from '../../api';
import { zipStored } from '../../lib/zip';

/** What a board's tile kinds need, as the feature registry's dependency ids. */
const NEEDS: Record<string, string[]> = {
  lights: ['home_assistant'],
  blinds: ['home_assistant', 'covers'],
  garage: ['home_assistant', 'covers'],
  speaker: ['home_assistant', 'media_players'],
  tv: ['home_assistant', 'media_players'],
  climate: ['home_assistant', 'climate'],
  fan: ['home_assistant'],
  timer: ['home_assistant', 'ha_helpers'],
  camera: ['frigate'],
};
const SCREENS = ['wall', 'tablet', 'phone', 'tv', 'eink'];

export interface GalleryStub {
  format: 'homeframe-gallery/v1';
  id: string;
  kind: 'board' | 'theme';
  title: string;
  author: string;
  description: string;
  devices: string[];
  requires: string[];
  license: string;
  package: string;
  preview: string;
  preview_alt: string;
  demo: null;
  based_on: null;
}

export function galleryStub(kind: 'board' | 'theme', document: ExportResult['document']): GalleryStub {
  const id = String(document.id);
  const requires: string[] = [];
  let devices = kind === 'theme' ? ['wall', 'tablet', 'phone', 'tv'] : ['wall', 'tablet'];
  if (kind === 'board') {
    const layout = document.layout as { tiles?: Array<{ widget?: string; bind?: string }> } | undefined;
    const roles = (document.roles ?? {}) as Record<string, { optional?: boolean }>;
    for (const tile of layout?.tiles ?? []) {
      // An optional tile needs nothing: it stays out where there is none.
      if (tile.bind && roles[tile.bind]?.optional) continue;
      for (const need of NEEDS[tile.widget ?? ''] ?? []) if (!requires.includes(need)) requires.push(need);
    }
    const classes = Array.isArray(document.device_classes) ? (document.device_classes as string[]) : [];
    const known = classes.filter((value) => SCREENS.includes(value));
    if (known.length) devices = known;
  }
  return {
    format: 'homeframe-gallery/v1',
    id,
    kind,
    title: String(document.name),
    author: '',
    description: String(document.description ?? ''),
    devices,
    requires,
    license: String(document.license ?? 'CC0-1.0'),
    package: `${id}.homeframe`,
    preview: 'preview.png',
    preview_alt: '',
    demo: null,
    based_on: null,
  };
}

/** The folder as zip bytes: `<id>/gallery.json` and `<id>/<id>.homeframe`. */
export function galleryFolder(kind: 'board' | 'theme', result: ExportResult) {
  const stub = galleryStub(kind, result.document);
  return zipStored([
    { name: `${stub.id}/gallery.json`, data: `${JSON.stringify(stub, null, 2)}\n` },
    { name: `${stub.id}/${stub.package}`, data: `${JSON.stringify(result.document, null, 2)}\n` },
  ]);
}

export function downloadGalleryFolder(kind: 'board' | 'theme', result: ExportResult): void {
  const bytes = galleryFolder(kind, result);
  const url = URL.createObjectURL(new Blob([bytes], { type: 'application/zip' }));
  const anchor = window.document.createElement('a');
  anchor.href = url;
  anchor.download = `${String(result.document.id)}-for-gallery.zip`;
  anchor.hidden = true;
  window.document.body.append(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 30_000);
}
