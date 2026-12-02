/**
 * Durations in a recipe's own words: "simmer for 30 minutes" is a timer.
 *
 * Pure, and kept apart from the cook view (pages/cook.js) so the phrasing it
 * understands can be tested sentence by sentence. Recipes are written by
 * people, and people write "25-30 minutes", "1½ hours", "an hour and a half",
 * "1 hr 15 min", "30 seconds to 1 minute" and "2 more minutes" — all timers —
 * beside "350 degrees", "a 9x13 pan", "2 cups" and "Step 3", none of which
 * are. The rule that keeps the second list out is simple: a number is a time
 * only when a unit of time follows it. "Overnight" has no number and is not a
 * timer anybody wants a countdown for.
 *
 * A range is timed to its upper bound and labeled as the range ("25–30 min"):
 * the bound you check at is the low one, and the label still says so, but a
 * timer that goes off early on something that needed longer is worse than one
 * that lets you look at a done dish.
 */

const FRACTIONS = { '½': 0.5, '¼': 0.25, '¾': 0.75, '⅓': 1 / 3, '⅔': 2 / 3, '⅛': 0.125 };
const FRAC = Object.keys(FRACTIONS).join('');

const WORDS = {
  a: 1, an: 1, one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8,
  nine: 9, ten: 10, eleven: 11, twelve: 12, fifteen: 15, twenty: 20, 'twenty-five': 25,
  thirty: 30, forty: 40, 'forty-five': 45, fifty: 50, sixty: 60, ninety: 90,
};
// Longest first, so "twenty-five" is not read as "twenty".
const WORD_RE = Object.keys(WORDS).sort((a, b) => b.length - a.length).join('|');

const NUM = `(?:\\d+\\s+\\d+\\/\\d+|\\d+\\/\\d+|\\d+(?:\\.\\d+)?(?:\\s*[${FRAC}])?|[${FRAC}]|${WORD_RE})`;
const HALF = '(?:\\s+and\\s+a\\s+half)';
const SEP = '(?:\\s*(?:-|–|—|to|or)\\s*)';
const UNIT = '(hours?|hrs?|minutes?|mins?|seconds?|secs?)';
const MORE = '(?:\\s+(?:more|additional|extra))?';

/* One quantity of one unit: "30 minutes", "25-30 min", "1½ hours", "a
 * 5-minute rest", "an hour and a half", "half an hour". A match may not start
 * straight after a letter, digit, "/", "." or fraction (NOT_AFTER): that
 * stands in for \b, which does not work before "½", and keeps "an" out of
 * "pan". It is checked in findDurations rather than as a lookbehind (?<!…):
 * Safari before 16.4 cannot compile a lookbehind, and this module is in the
 * one bundle, so the whole screen failed to start on an older iPad. */
const NOT_AFTER = /[\w/.½¼¾⅓⅔⅛]/iu; // iu: the \w the regex below reads
const QUANTITY = new RegExp(
  `(?:(half)\\s+(?:an?\\s+)?(hour)\\b|(${NUM})(${HALF})?(?:${SEP}(${NUM})(${HALF})?)?${MORE}[\\s-]*${UNIT}\\b(${HALF})?)`,
  'giu',
);

const UNIT_SECONDS = { h: 3600, m: 60, s: 1 };

/** The longest timer worth starting; past a day it is a marinade, not a timer. */
export const MAX_TIMER_SECONDS = 24 * 3600;

/** "1½", "1 1/2", "3/4", "2.5", "twenty" → a number, or NaN. */
export function parseNumber(raw) {
  const text = String(raw ?? '').trim().toLowerCase();
  if (Object.hasOwn(WORDS, text)) return WORDS[text];
  let match = text.match(/^(\d+)\s+(\d+)\/(\d+)$/);
  if (match) return Number(match[1]) + Number(match[2]) / Number(match[3]);
  match = text.match(/^(\d+)\/(\d+)$/);
  if (match) return Number(match[1]) / Number(match[2]);
  match = text.match(new RegExp(`^(\\d+(?:\\.\\d+)?)?\\s*([${FRAC}])?$`));
  if (match && (match[1] || match[2])) return Number(match[1] ?? 0) + (FRACTIONS[match[2]] ?? 0);
  return NaN;
}

const unitOf = (word) => word.toLowerCase()[0];

/** One regex hit → {start, end, seconds, low, unit}, or null when it is not a usable time. */
function quantity(match) {
  const [whole, half, halfHour, first, firstHalf, second, secondHalf, unitWord, trailingHalf] = match;
  if (half && halfHour) {
    return { start: match.index, end: match.index + whole.length, seconds: 1800, low: null, unit: 'h' };
  }
  const unit = unitOf(unitWord);
  const scale = UNIT_SECONDS[unit];
  const extra = trailingHalf ? 0.5 : 0;
  let a = parseNumber(first) + (firstHalf ? 0.5 : 0);
  let b = second === undefined ? NaN : parseNumber(second) + (secondHalf ? 0.5 : 0);
  if (!Number.isFinite(a)) return null;
  if (Number.isFinite(b)) {
    b += extra;
    // "5 to 3 minutes" is somebody's typo; the bigger one is still the upper bound.
    if (b < a) [a, b] = [b, a];
  } else {
    a += extra;
    b = NaN;
  }
  const high = Math.round((Number.isFinite(b) ? b : a) * scale);
  const low = Number.isFinite(b) ? Math.round(a * scale) : null;
  if (!(high > 0)) return null;
  return { start: match.index, end: match.index + whole.length, seconds: high, low, unit };
}

/**
 * Every duration in `text`, in order: `{start, end, text, seconds, low, label}`.
 * `seconds` is what the timer runs for (the upper bound of a range), `low` the
 * lower bound of a range or null, `label` how the button reads.
 */
export function findDurations(text) {
  const source = String(text ?? '');
  const hits = [];
  QUANTITY.lastIndex = 0;
  for (let match = QUANTITY.exec(source); match; match = QUANTITY.exec(source)) {
    // The lookbehind's job (NOT_AFTER): refused here, the search goes on from
    // the next character, exactly as the engine would have tried it.
    if (match.index > 0 && NOT_AFTER.test(source[match.index - 1])) {
      QUANTITY.lastIndex = match.index + 1;
      continue;
    }
    const hit = quantity(match);
    if (hit) hits.push(hit);
  }
  // Join what one phrase says in two pieces: "1 hr 15 min", "1 hour and 15
  // minutes" (a smaller unit straight after), and "30 seconds to 1 minute" (a
  // range across units).
  const joined = [];
  for (const hit of hits) {
    const prev = joined[joined.length - 1];
    const gap = prev ? source.slice(prev.end, hit.start) : null;
    if (prev && prev.low === null && hit.low === null
      && UNIT_SECONDS[hit.unit] < UNIT_SECONDS[prev.unit] && /^\s+(?:and\s+)?$/i.test(gap)) {
      prev.seconds += hit.seconds;
      prev.end = hit.end;
      prev.unit = hit.unit;
      continue;
    }
    if (prev && prev.low === null && hit.low === null && hit.seconds > prev.seconds
      && /^\s*(?:-|–|—|to|or)\s*$/i.test(gap)) {
      prev.low = prev.seconds;
      prev.seconds = hit.seconds;
      prev.end = hit.end;
      prev.unit = hit.unit;
      continue;
    }
    joined.push({ ...hit });
  }
  return joined
    .filter((hit) => hit.seconds <= MAX_TIMER_SECONDS)
    .map((hit) => ({
      start: hit.start,
      end: hit.end,
      text: source.slice(hit.start, hit.end),
      seconds: hit.seconds,
      low: hit.low,
      label: durationLabel(hit.seconds, hit.low),
    }));
}

/**
 * The step's text cut at its durations, for drawing: plain strings and
 * `{text, duration}` pieces in order. Joined back up they are the text again.
 */
export function splitDurations(text) {
  const source = String(text ?? '');
  const out = [];
  let at = 0;
  for (const duration of findDurations(source)) {
    if (duration.start > at) out.push(source.slice(at, duration.start));
    out.push({ text: duration.text, duration });
    at = duration.end;
  }
  if (at < source.length) out.push(source.slice(at));
  return out;
}

/** 4500 → "1 hr 15 min", 90 → "1 min 30 sec", 1800 → "30 min". */
export function formatDuration(seconds) {
  const total = Math.max(0, Math.round(Number(seconds) || 0));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  return [h && `${h} hr`, m && `${m} min`, s && `${s} sec`].filter(Boolean).join(' ') || '0 sec';
}

/** A range in one unit when it can be ("25–30 min"), else both ends in full. */
export function durationLabel(seconds, low = null) {
  if (low === null || low === undefined) return formatDuration(seconds);
  if (low % 3600 === 0 && seconds % 3600 === 0) return `${low / 3600}–${seconds / 3600} hr`;
  if (low % 60 === 0 && seconds % 60 === 0 && seconds < 3600) return `${low / 60}–${seconds / 60} min`;
  if (seconds < 60) return `${low}–${seconds} sec`;
  return `${formatDuration(low)}–${formatDuration(seconds)}`;
}

/** A countdown as a kitchen clock shows it: "4:05", "1:02:09". */
export function countdownText(seconds) {
  const total = Math.max(0, Math.ceil(Number(seconds) || 0));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  return h ? `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}` : `${m}:${String(s).padStart(2, '0')}`;
}
