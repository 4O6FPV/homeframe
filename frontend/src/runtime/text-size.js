/**
 * Larger text (backend models/text_size.py): how big this screen draws its
 * words.
 *
 * A step ("standard", "large", "larger") becomes one multiplier,
 * `--hd-text-scale`, set on the document element beside `--hd-scale`
 * (runtime/sizing.js says why it has to be there). It reaches
 * the type tokens (`--hd-font*`, the text floor) and the window board's em
 * root. The window is drawn in ems, so its spacing and chips grow with its
 * words (a bigger word in the same chip would not fit); the profile's touch
 * floor and the display figures (the clock, a big value) stay as they were.
 * What no longer fits is shed by the fit ladder's tiers (core/fit.js:
 * decorative, then preferred, never essential), never clipped.
 *
 * `--hd-text-step` is the same step for rules sized in rem (the phone board,
 * music mode on a phone): rem already follows a browser's own default text
 * size, so only iOS's Dynamic Type, which rem does not see, is folded in.
 *
 * Whose step: the person's own on a screen that is theirs (a signed-in phone
 * or browser), else the screen's. A phone also multiplies by the text size
 * its OS asks for, so somebody who made their phone's text bigger does not
 * have to ask twice.
 */

/** The multiplier for each step; the server's copy is TEXT_SCALES (models/text_size.py). */
export const TEXT_SCALES = Object.freeze({ standard: 1, large: 1.2, larger: 1.4 });

/** Larger than this and a phone's words stop fitting a line of a card at all. */
export const MAX_TEXT_SCALE = 1.8;

/** Apple's Dynamic Type body size at the default setting, in CSS pixels. */
const APPLE_BODY_PX = 17;
/** Every other browser's default font size. */
const DEFAULT_PX = 16;

/**
 * The text size the phone's OS asks for, as a multiplier (1 when it asks for
 * nothing, or for smaller: a board's words never go under its own standard).
 *
 * iOS says it only through the `-apple-system-body` font, which follows
 * Dynamic Type; elsewhere the browser's default font size follows the OS
 * setting (Android's font size, a desktop browser's own setting).
 */
export function osTextScale(doc = document) {
  return osText(doc).scale;
}

/** The OS's multiplier and whether it came from iOS's Dynamic Type (which rem does not follow). */
function osText(doc) {
  try {
    const probe = doc.createElement('span');
    probe.style.position = 'absolute';
    probe.style.visibility = 'hidden';
    let base = DEFAULT_PX;
    const apple = Boolean(globalThis.CSS?.supports?.('font', '-apple-system-body'));
    if (apple) {
      probe.style.font = '-apple-system-body';
      base = APPLE_BODY_PX;
    } else {
      // `medium` is the browser's default size, whatever the page set on <html>.
      probe.style.fontSize = 'medium';
    }
    doc.body.appendChild(probe);
    const px = parseFloat(getComputedStyle(probe).fontSize);
    probe.remove();
    if (!Number.isFinite(px) || px <= 0) return { scale: 1, apple };
    return { scale: Math.min(MAX_TEXT_SCALE, Math.max(1, px / base)), apple };
  } catch {
    return { scale: 1, apple: false };
  }
}

/**
 * The multiplier this screen draws at.
 *
 * @param {{screen?: string|null, person?: string|null}|null} said  hello's `text_size`
 * @param {{phone?: boolean, os?: number}} options  a phone, and its OS's multiplier
 */
export function textScaleFor(said, { phone = false, os = 1 } = {}) {
  const step = said?.person || said?.screen || 'standard';
  const own = TEXT_SCALES[step] ?? 1;
  const total = phone ? own * (Number.isFinite(os) && os > 0 ? os : 1) : own;
  return Math.round(Math.min(MAX_TEXT_SCALE, Math.max(1, total)) * 1000) / 1000;
}

/**
 * Put the multiplier where the type tokens read it, and name the step on the
 * document (`data-text-size`) for the few rules that change shape rather than
 * size at a larger step.
 */
export function applyTextSize(said, { phone = false, doc = document } = {}) {
  const os = phone ? osText(doc) : { scale: 1, apple: false };
  const scale = textScaleFor(said, { phone, os: os.scale });
  const step = textScaleFor(said, { phone, os: os.apple ? os.scale : 1 });
  const root = doc.documentElement;
  for (const [name, value] of [['--hd-text-scale', scale], ['--hd-text-step', step]]) {
    if (value === 1) root.style.removeProperty(name);
    else root.style.setProperty(name, String(value));
  }
  if (scale === 1) delete root.dataset.textSize;
  else root.dataset.textSize = scale >= TEXT_SCALES.larger ? 'larger' : 'large';
  return scale;
}
