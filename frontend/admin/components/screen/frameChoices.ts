/**
 * The words a Frame's form offers (components/screen/FrameSettings.tsx), one
 * list per choice, in the order they are offered. The values are the server's
 * (models/frame.py); the labels are the ones docs/help/frames.md uses.
 *
 * Functions, not constants: the admin's catalog may load after this module,
 * so the words are looked up when the form draws them.
 */

import type { FitToScreen, FrameCorner, FrameFit, FrameNight, FrameSettings, FrameTransition } from '../../api';
import { t } from '../../../src/core/i18n.js';

export const transitions = (): Array<[FrameTransition, string]> => [
  ['crossfade', t('admin.frame.transition.crossfade')],
  ['kenburns', t('admin.frame.transition.kenburns')],
  ['slide', t('admin.frame.transition.slide')],
  ['blur', t('admin.frame.transition.blur')],
  ['stack', t('admin.frame.transition.stack')],
  ['shuffle', t('admin.frame.transition.shuffle')],
];

/** The order the photos go in (#55; newest and oldest #83). */
export const orders = (): Array<[FrameSettings['order'], string]> => [
  ['shuffle', t('admin.frame.order.shuffle')],
  ['album', t('admin.frame.order.album')],
  ['newest', t('admin.frame.order.newest')],
  ['oldest', t('admin.frame.order.oldest')],
];

export const fits = (): Array<[FrameFit, string]> => [
  ['auto', t('admin.frame.fit.auto')],
  ['blur', t('admin.frame.fit.blur')],
  ['crop', t('admin.frame.fit.crop')],
];

/** "Fit to this screen" (backend pictures/shape.py, #83). */
export const fitsToScreen = (): Array<[FitToScreen, string]> => [
  ['all', t('admin.frame.fitScreen.all')],
  ['prefer', t('admin.frame.fitScreen.prefer')],
  ['only', t('admin.frame.fitScreen.only')],
];

export const corners = (): Array<[FrameCorner, string]> => [
  ['bottom_left', t('admin.frame.corner.bottomLeft')],
  ['bottom_right', t('admin.frame.corner.bottomRight')],
  ['top_left', t('admin.frame.corner.topLeft')],
  ['top_right', t('admin.frame.corner.topRight')],
];

export const nights = (): Array<{ value: FrameNight; label: string }> => [
  { value: 'off', label: t('admin.frame.night.off') },
  { value: 'dim', label: t('admin.frame.night.dim') },
  { value: 'on', label: t('admin.frame.night.on') },
];

/** Seconds a photo shows; '' is the screensaver's pace (null on the server). */
const INTERVAL_SECONDS = [10, 20, 30, 60, 300, 900, 1800, 3600, 21600, 86400];

/** How long a photo shows, in words: seconds, minutes, hours or days. */
export function intervalWords(seconds: number): string {
  if (seconds % 86400 === 0) return t('admin.frame.interval.days', { count: seconds / 86400 });
  if (seconds % 3600 === 0) return t('admin.frame.interval.hours', { count: seconds / 3600 });
  if (seconds % 60 === 0) return t('admin.frame.interval.minutes', { count: seconds / 60 });
  return t('admin.frame.interval.seconds', { count: seconds });
}

export const intervals = (): Array<[number, string]> =>
  INTERVAL_SECONDS.map((seconds) => [seconds, intervalWords(seconds)]);

/** Minutes with nobody in the room before it turns off; 0 is never. */
const PRESENCE_MINUTES = [0, 5, 10, 15, 30, 60];

export function presenceWords(minutes: number): string {
  if (!minutes) return t('admin.frame.presence.never');
  return minutes % 60 === 0
    ? t('admin.frame.presence.afterHours', { count: minutes / 60 })
    : t('admin.frame.presence.afterMinutes', { count: minutes });
}

export const presence = (): Array<[number, string]> =>
  PRESENCE_MINUTES.map((minutes) => [minutes, presenceWords(minutes)]);

/** A setting the lists above do not offer (set elsewhere, or by an older admin) stays choosable. */
export function withCurrent<T extends string | number>(list: Array<[T, string]>, value: T, label: (value: T) => string): Array<[T, string]> {
  return list.some(([entry]) => entry === value) ? list : [...list, [value, label(value)]];
}

/** Both times or neither, as the server wants them ("HH:MM" or null). */
export function windowOf(start: string | null, end: string | null): [string | null, string | null] {
  return start && end ? [start, end] : [null, null];
}

/** What the form sends: half windows dropped (the form already says so and holds the save). */
export function settingsToSave(draft: FrameSettings): FrameSettings {
  const [dimStart, dimEnd] = windowOf(draft.dim_start, draft.dim_end);
  const [nightStart, nightEnd] = windowOf(draft.night_start, draft.night_end);
  return {
    ...draft,
    dim_start: dimStart,
    dim_end: dimEnd,
    night_start: nightStart,
    night_end: nightEnd,
    extras: { ...draft.extras, caption_place: draft.extras.caption && draft.extras.caption_place },
  };
}
