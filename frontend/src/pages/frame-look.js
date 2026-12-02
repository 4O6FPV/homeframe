/**
 * The Frame's decisions, as plain functions (pages/frame.js draws them).
 *
 * Kept apart from the DOM so each one is tested on its own: how a photo of
 * one shape meets a screen of another, which transition the next change uses,
 * what color the corner's words are over this photo, and how dim the page is.
 */

/** Transitions a Frame knows; `shuffle` picks among these. */
export const TRANSITIONS = ['crossfade', 'kenburns', 'slide', 'blur', 'stack'];

/** How much of a photo `auto` will crop away before it fills instead: a 4:3
 *  photo on a 16:9 screen loses a quarter and is cropped; a portrait photo
 *  would lose two thirds and gets a blurred fill. */
export const CROP_LIMIT = 1.4;

/**
 * Crop (fill the glass, `object-fit: cover` around the photo's focus) or fill
 * (the whole photo over a blurred copy of itself). Never bars.
 *
 * @param {'auto'|'blur'|'crop'} fit the Frame's setting
 * @param {number} photoAspect width / height of the photo
 * @param {number} screenAspect width / height of the glass
 * @returns {'crop'|'fill'}
 */
export function fitFor(fit, photoAspect, screenAspect) {
  if (fit === 'crop') return 'crop';
  if (fit === 'blur') return 'fill';
  if (!(photoAspect > 0) || !(screenAspect > 0)) return 'crop';
  const ratio = photoAspect / screenAspect;
  return Math.max(ratio, 1 / ratio) <= CROP_LIMIT ? 'crop' : 'fill';
}

/**
 * The transition for the next change. `shuffle` picks one of the others,
 * never the one just used; reduced motion (or a tier with no transforms to
 * spend) makes every one a plain fade.
 */
export function transitionFor(setting, { motion = true, last = null, random = Math.random } = {}) {
  if (!motion) return 'crossfade';
  if (setting !== 'shuffle') return TRANSITIONS.includes(setting) ? setting : 'crossfade';
  const choices = TRANSITIONS.filter((name) => name !== last);
  return choices[Math.min(choices.length - 1, Math.floor(random() * choices.length))];
}

/** The corner code the server's tone uses (pictures/tone.py). */
export const CORNER_CODE = {
  top_left: 'tl', top_right: 'tr', bottom_left: 'bl', bottom_right: 'br',
};

/**
 * Words over a photo's corner: their color and the scrim under them.
 *
 * Light words over a dark corner, dark over a light one (the luminance a
 * relative 0..1). The scrim is a shade of the corner's own color, as strong
 * as the corner is busy: a clear sky needs a breath of it, leaves need more.
 * Without tone (not worked out yet) the safe answer: light words, a dark
 * scrim of middling strength.
 *
 * @param {object|undefined} tone the manifest entry's `tone`
 * @param {string} corner `bottom_left` …
 * @returns {{ ink: 'light'|'dark', scrim: string|null, strength: number }}
 */
export function inkFor(tone, corner) {
  const region = tone?.[CORNER_CODE[corner] ?? 'bl'];
  if (!Array.isArray(region)) return { ink: 'light', scrim: null, strength: 0.5 };
  const [luminance, busy, deep, pale] = region;
  const light = Number(luminance) > 0.42;
  // A quiet corner needs little; a busy one up to 0.7. Dark words over a
  // light corner start lower: dark-on-light reads with less help.
  const base = light ? 0.22 : 0.3;
  const strength = Math.min(0.7, Math.max(base, base + Number(busy) * 1.6));
  return {
    ink: light ? 'dark' : 'light',
    scrim: typeof (light ? pale : deep) === 'string' ? (light ? pale : deep) : null,
    strength: Math.round(strength * 100) / 100,
  };
}

/** "HH:MM" to minutes after midnight, or null. */
function minutesOf(hhmm) {
  const match = /^(\d{2}):(\d{2})$/.exec(hhmm ?? '');
  if (!match) return null;
  const minutes = Number(match[1]) * 60 + Number(match[2]);
  return minutes < 24 * 60 ? minutes : null;
}

/** Whether `now` falls in a window that may wrap midnight. */
export function inWindow(window, now = new Date()) {
  const start = minutesOf(window?.start);
  const end = minutesOf(window?.end);
  if (start === null || end === null || start === end) return false;
  const at = now.getHours() * 60 + now.getMinutes();
  return start < end ? at >= start && at < end : at >= start || at < end;
}

/**
 * How bright the page draws, 0..1, when the page does the dimming: the dim
 * window's level while it is open, and a level the server sent (a night dim
 * on a screen with no backlight to set), whichever is darker.
 */
export function pageLevel({ dim = null, sent = 100, pageDims = true, now = new Date() } = {}) {
  if (!pageDims) return 1;
  let level = Number.isFinite(sent) ? sent : 100;
  if (dim && inWindow(dim, now)) level = Math.min(level, Number(dim.level) || 100);
  return Math.max(0.05, Math.min(1, level / 100));
}

/** The blurred fill for a photo URL (pictures/library.py `blur_rendition`). */
export function blurUrl(url) {
  if (typeof url !== 'string') return '';
  return /[?&]size=/.test(url) ? url.replace(/([?&]size=)[a-z0-9]+/, '$1blur') : `${url}${url.includes('?') ? '&' : '?'}size=blur`;
}

/** The kind and ref of a manifest entry ("i_abc" → ["i", "abc"]). */
export function refOf(entry) {
  const id = String(entry?.id ?? '');
  const at = id.indexOf('_');
  return at > 0 ? [id.slice(0, at), id.slice(at + 1)] : [null, null];
}
