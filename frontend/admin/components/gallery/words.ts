/** The gallery's words, shared by the listing and the reviews it opens. */

import { t } from '../../../src/core/i18n.js';

export const DEVICES = ['wall', 'tablet', 'phone', 'tv', 'eink'] as const;

/** "Wall", "E-ink"; a screen kind this Homeframe doesn't know is named as it is. */
export function deviceName(device: string): string {
  return (DEVICES as readonly string[]).includes(device) ? t(`admin.gallery.device.${device}`) : device;
}

/** "CC0", "CC BY": the two licenses the gallery takes. */
export function licenseName(license: string): string {
  if (license === 'CC0-1.0') return t('admin.gallery.license.cc0');
  if (license === 'CC-BY-4.0') return t('admin.gallery.license.ccby');
  return license;
}

/** "From the community gallery · by … · CC0", for the reviews. */
export function fromGallery(gallery: { author: string; license: string }): string {
  return t('admin.gallery.from', { author: gallery.author, license: licenseName(gallery.license) });
}
