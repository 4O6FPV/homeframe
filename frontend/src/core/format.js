/**
 * State formatting — FR-HA-9, NFR-9 (locale/units).
 *
 * FR-HA-9 requires that `unavailable`/`unknown` render as a state, not as a
 * crash or a blank. Every widget routes its display text through here so that
 * behavior is uniform rather than re-implemented (and forgotten) per widget.
 */

// A cycle (i18n.js isolates through this file), safe: used only when called.
import { formatLocale } from './i18n.js';

export const UNAVAILABLE = 'unavailable';
export const UNKNOWN = 'unknown';

/** True when HA is telling us it cannot currently speak for this entity. */
export function isUnavailable(state) {
  return !state || state.state === UNAVAILABLE || state.state === null;
}

export function isUnknown(state) {
  return Boolean(state) && state.state === UNKNOWN;
}

/** True when a widget should render its "no data" treatment. */
export function isMissing(state) {
  return isUnavailable(state) || isUnknown(state);
}

export function friendlyName(state, config = {}, entityId = '') {
  if (config.name) return config.name;
  const attributeName = state?.attributes?.friendly_name;
  if (attributeName) return String(attributeName);
  const id = state?.entity_id ?? entityId;
  if (!id) return '';
  // `light.kitchen_main` → `Kitchen main`, a readable last resort.
  const objectId = id.includes('.') ? id.split('.')[1] : id;
  const spaced = objectId.replace(/_/g, ' ');
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

export function domainOf(entityId) {
  return typeof entityId === 'string' && entityId.includes('.')
    ? entityId.split('.')[0]
    : '';
}

/**
 * Display names for a set of members, disambiguated where two collide.
 *
 * OWNER-REPORTED: the Living Room Lights group listed both members as "Living
 * Room". `light.living_room` and `light.living_room_2` carry the same HA
 * friendly name, so the roster was two rows reading identically with nothing to
 * tell them apart — and a group's whole job is telling its members apart.
 *
 * The distinguishing mark is already in the ids. Two members that share a name
 * usually share the leading words of their object_ids — the room they are both
 * in — and differ in the trailing one: `living_room` / `living_room_2` share
 * `living room` and differ by `2`, so "Living Room" and "Living Room 2" fall
 * straight out, and `living_room_left` / `living_room_right` give "Living Room
 * Left" / "Living Room Right" with no lookup table. A name only one member uses
 * is already unambiguous and is returned untouched.
 *
 * The ordinal is the fallback, not the rule: only when the ids share no
 * trailing difference to lean on — which unique ids almost never do — does a
 * colliding member fall back to "<name> 2".
 *
 * @param {string[]} names resolved display names, in member order
 * @param {string[]} ids the matching entity ids, same order
 * @returns {string[]} a display name per member, in the same order
 */
export function disambiguateNames(names, ids) {
  const groups = new Map();
  names.forEach((name, index) => {
    if (!groups.has(name)) groups.set(name, []);
    groups.get(name).push(index);
  });

  const result = names.slice();
  for (const indices of groups.values()) {
    if (indices.length < 2) continue;
    const suffixes = distinguishingSuffixes(indices.map((index) => ids[index]));
    // The id-derived suffixes are usable only if they actually separate the
    // members: distinct, and at most one blank (the member that *is* the shared
    // prefix keeps the bare name). Anything short of that falls to ordinals.
    const distinct = new Set(suffixes).size === suffixes.length;
    const usable = distinct && suffixes.filter((suffix) => !suffix).length <= 1;
    indices.forEach((index, position) => {
      const suffix = usable ? suffixes[position] : position === 0 ? '' : String(position + 1);
      if (suffix) result[index] = `${names[index]} ${suffix}`;
    });
  }
  return result;
}

/**
 * The trailing, differing part of each id's object_id, title-cased.
 *
 * The segments every id shares up front are the name they have in common; what
 * remains is what tells them apart. `living_room` / `living_room_2` share
 * [living, room] and remain ['', '2'].
 */
function distinguishingSuffixes(ids) {
  const segments = ids.map((id) => (id.includes('.') ? id.split('.')[1] : id).split('_'));
  const shortest = Math.min(...segments.map((parts) => parts.length));
  let shared = 0;
  while (shared < shortest && segments.every((parts) => parts[shared] === segments[0][shared])) {
    shared += 1;
  }
  return segments.map((parts) => {
    const tail = parts.slice(shared).join(' ');
    return tail ? tail.charAt(0).toUpperCase() + tail.slice(1) : '';
  });
}

/**
 * What a binary sensor's `on`/`off` actually means, by device class.
 *
 * Home Assistant stores every binary sensor as the same two strings and puts
 * the meaning in `device_class`, so a door reads "on" and a smoke detector
 * reads "on" for opposite reasons. Rendering the raw value gave the house
 * panel a row of "Front door — Off / Front gate — On", which is not wrong so
 * much as unanswerable: nobody knows whether "off" is a door that is shut or a
 * sensor that is asleep. The pairs below are HA's own, so a tile here reads the
 * same as the same entity in Lovelace.
 *
 * `lock` is the one worth pausing on — `on` means *unlocked*. Getting that
 * backwards would be a security tile that lies.
 *
 * @type {Record<string, [string, string]>} device class → [off text, on text]
 */
const BINARY_SENSOR_STATES = {
  battery: ['Normal', 'Low'],
  battery_charging: ['Not charging', 'Charging'],
  carbon_monoxide: ['Clear', 'Detected'],
  cold: ['Normal', 'Cold'],
  connectivity: ['Disconnected', 'Connected'],
  door: ['Closed', 'Open'],
  garage_door: ['Closed', 'Open'],
  gas: ['Clear', 'Detected'],
  heat: ['Normal', 'Hot'],
  light: ['No light', 'Light detected'],
  lock: ['Locked', 'Unlocked'],
  moisture: ['Dry', 'Wet'],
  motion: ['Clear', 'Detected'],
  moving: ['Not moving', 'Moving'],
  occupancy: ['Clear', 'Detected'],
  opening: ['Closed', 'Open'],
  plug: ['Unplugged', 'Plugged in'],
  power: ['No power', 'Power detected'],
  presence: ['Away', 'Home'],
  problem: ['OK', 'Problem'],
  running: ['Not running', 'Running'],
  safety: ['Safe', 'Unsafe'],
  smoke: ['Clear', 'Detected'],
  sound: ['Clear', 'Detected'],
  tamper: ['Clear', 'Detected'],
  update: ['Up-to-date', 'Update available'],
  vibration: ['Clear', 'Detected'],
  window: ['Closed', 'Open'],
};

/**
 * Human-facing state text.
 * Numbers get their unit appended; a binary sensor gets whatever its device
 * class means by `on`; other booleans get On/Off; everything else is
 * title-cased so `heat_cool` reads as `Heat cool`.
 */
export function formatState(state, { locale = undefined } = {}) {
  if (!state) return '—';
  if (state.state === UNAVAILABLE) return 'Unavailable';
  if (state.state === UNKNOWN) return 'Unknown';

  const raw = state.state;
  const unit = state.attributes?.unit_of_measurement;

  if (raw !== '' && raw !== null && !Number.isNaN(Number(raw))) {
    const value = Number(raw);
    const decimals = Number.isInteger(value) ? 0 : 1;
    const text = value.toLocaleString(locale, {
      minimumFractionDigits: decimals,
      maximumFractionDigits: decimals,
    });
    return unit ? `${text} ${unit}` : text;
  }

  if (raw === 'on' || raw === 'off') {
    // Scoped to binary_sensor: `device_class` also appears on sensors and
    // covers, where it describes a number or an already-worded state and these
    // pairs would be nonsense.
    const pair =
      domainOf(state.entity_id) === 'binary_sensor'
        ? BINARY_SENSOR_STATES[state.attributes?.device_class]
        : undefined;
    if (pair) return raw === 'on' ? pair[1] : pair[0];
    return raw === 'on' ? 'On' : 'Off';
  }

  const text = String(raw).replace(/_/g, ' ');
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** 0-255 HA brightness → 0-100 percent, which is what a human adjusts. */
export function brightnessToPercent(brightness) {
  if (typeof brightness !== 'number' || Number.isNaN(brightness)) return 0;
  return Math.round((Math.min(255, Math.max(0, brightness)) / 255) * 100);
}

export function percentToBrightness(percent) {
  const clamped = Math.min(100, Math.max(0, Number(percent) || 0));
  return Math.round((clamped / 100) * 255);
}

export function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value));
}

/**
 * The list of entities a multi-entity widget was configured with.
 *
 * Widgets grew two spellings for the same idea — `entity_ids` on the group and
 * people tiles, `entities` on the map and calendar — which is invisible in the
 * builder (it writes whichever the schema declares) and a silent empty tile
 * when a dashboard is written by hand. Reading both, everywhere, costs nothing
 * and removes a class of "why is this blank". `entity_id` is accepted as the
 * one-element case for the same reason.
 */
export function entityList(config) {
  const raw = config?.entity_ids ?? config?.entities;
  if (Array.isArray(raw)) {
    return raw.filter((id) => typeof id === 'string' && id.includes('.'));
  }
  const single = config?.entity_id;
  return typeof single === 'string' && single.includes('.') ? [single] : [];
}

/** Domains whose "on-ness" is what a toggle widget acts on. */
const ACTIVE_STATES = new Set(['on', 'open', 'opening', 'home', 'playing', 'heat', 'cool',
  'heat_cool', 'auto', 'dry', 'fan_only', 'cleaning', 'active', 'unlocked',
  // A vacuum heading home is mid-job, not idle — without this the tile went
  // dark the moment Dock was pressed.
  'returning',
  // An armed alarm is the state worth noticing, and `triggered` doubly so.
  // These are HA's own alarm_control_panel states.
  'armed_home', 'armed_away', 'armed_night', 'armed_vacation',
  'armed_custom_bypass', 'triggered']);

export function isActive(state) {
  return Boolean(state) && ACTIVE_STATES.has(String(state.state));
}

// --- clocks ------------------------------------------------------------------

/**
 * How this house writes the time.
 *
 * Every clock in the runtime used `toLocaleTimeString([], …)` — an empty locale,
 * which means "whatever the browser thinks". That is not a preference anybody
 * expressed; it is the Pi's system locale leaking into the design. The desk panel
 * showed 16:32 while a test browser on the same page showed 3:17 PM, and both were
 * "correct" by that rule.
 *
 * So the format is a setting, resolved once and applied everywhere. `null` means
 * follow the house's language (core/i18n.js formatLocale): 12-hour in US
 * English, 24-hour in British English.
 */
let clockPreference = { hour12: true };

/** Set from the panel's config on boot; `null` (or unset) leaves it to the language. */
export function setClockFormat({ hour12 = null } = {}) {
  clockPreference = { hour12: typeof hour12 === 'boolean' ? hour12 : null };
}

/** Whether times are on a 12-hour clock here: the setting, else the language's own. */
export function clockIsTwelveHour() {
  if (clockPreference.hour12 !== null) return clockPreference.hour12;
  try {
    return new Intl.DateTimeFormat(formatLocale(), { hour: 'numeric' }).resolvedOptions().hour12 !== false;
  } catch {
    return true;
  }
}

/**
 * A time said in a sentence, "at 4 PM" / "at 4:30 PM": a 12-hour clock drops
 * the ":00" of a whole hour, a 24-hour clock never does ("at 20:00", not "at
 * 20", and the hour strip's "09:00", not "09").
 */
export function shortTime(when) {
  const text = formatTime(when);
  return clockIsTwelveHour() ? text.replace(':00', '') : text;
}

export function _resetClockFormat() {
  clockPreference = { hour12: true };
}

/**
 * A time of day, as this house writes it.
 *
 * Takes a Date, an epoch-seconds number or an ISO string, because the callers
 * have all three and each was formatting inline. One function so a panel cannot
 * show 3:30 in one tile and 15:30 in another — which it did.
 */
export function formatTime(when, { seconds = false } = {}) {
  // `new Date(null)` is epoch zero — a perfectly valid date — so a null
  // timestamp would format as 1970 rendered in local time rather than as
  // nothing. A camera event with no time printed "4:00 PM" on a wall, which is
  // worse than blank because it looks like data.
  if (when === null || when === undefined || when === '') return '';

  const date =
    when instanceof Date
      ? when
      : typeof when === 'number'
        ? new Date(when * 1000)
        : new Date(when);
  if (Number.isNaN(date.getTime())) return '';

  const options = { hour: 'numeric', minute: '2-digit' };
  if (seconds) options.second = '2-digit';
  // Only pinned when a preference exists: passing `hour12: undefined` to
  // `toLocaleTimeString` is not the same as omitting it in every engine.
  if (clockPreference.hour12 !== null) options.hour12 = clockPreference.hour12 !== false;

  return date.toLocaleTimeString(formatLocale(), options);
}

/** "2 hours ago", for a timestamp whose exact value is not the point. */
export function formatRelative(when, now = Date.now()) {
  const date = when instanceof Date ? when : new Date(when);
  if (Number.isNaN(date.getTime())) return '';
  const ago = Math.round((now - date.getTime()) / 1000);
  // A time ahead (a clock a little fast, an event to come) is "in", never
  // "-5 minutes ago".
  const ahead = ago < 0;
  const seconds = Math.abs(ago);
  if (seconds < 45) return ahead ? 'in a moment' : 'just now';

  const units = [
    ['minute', 60],
    ['hour', 3600],
    ['day', 86_400],
    ['week', 604_800],
    ['month', 2_629_800],
    ['year', 31_557_600],
  ];
  let chosen = units[0];
  for (const unit of units) {
    if (Math.abs(seconds) >= unit[1]) chosen = unit;
  }
  let value = Math.round(seconds / chosen[1]);
  // 59.5 minutes is an hour, not "60 minutes".
  const next = units[units.indexOf(chosen) + 1];
  if (next && value * chosen[1] >= next[1]) {
    chosen = next;
    value = Math.round(seconds / chosen[1]);
  }
  const plural = value === 1 ? '' : 's';
  return ahead ? `in ${value} ${chosen[0]}${plural}` : `${value} ${chosen[0]}${plural} ago`;
}

// --- house palette ------------------------------------------------------------

/**
 * Put the household's chosen colors where the design tokens can see them.
 *
 * The stylesheet declares an accent per theme, which is right as a default and
 * wrong as the last word: the accent is the one color a household is likely to
 * have an opinion about, and the approved design language names specific values
 * (#c97a10 in light, #eda63f in dark) that nothing was applying.
 *
 * Set on the document element, above `:root`, so both the light and dark
 * declarations are overridden and every derived token — the soft variants, the
 * mixes — recomputes from the new value. The same reason `--hd-scale` has to go
 * here rather than on the canvas.
 *
 * Night gets its own ink because night is a different screen rather than a dark
 * one: "no whites above about 70% luminance" is a rule about the *text*, and
 * #b9ab95 is that rule as a color.
 */
export function applyHousePalette(appearance, { doc = document } = {}) {
  const root = doc?.documentElement;
  if (!root || !appearance) return;
  // A theme (core/world.js) carries its own accents, night ink and faces:
  // the settings from before themes would only fight it.
  if (appearance.theme) return;

  const hex = /^#[0-9a-fA-F]{6}$/;
  const set = (name, value) => {
    // Anything that is not a color is ignored rather than written: an invalid
    // custom property makes every rule using it invalid too, so one bad value
    // in the settings store would strip the accent off the whole panel.
    if (typeof value === 'string' && hex.test(value)) root.style.setProperty(name, value);
  };

  set('--hd-accent-day', appearance.accent_light);
  set('--hd-accent-dark', appearance.accent_dark);
  set('--hd-night-ink', appearance.night_ink);

  // The house's face — `artifact` (the approved language) or `bloom`. Written
  // as an attribute rather than a property because it selects a whole token
  // block (`:root[data-face='bloom']` in runtime.css), not one value. The
  // artifact face is the stylesheet's resting state, so it is the *absence*
  // of the attribute: a record from before faces existed, or an unknown name,
  // leaves the panel exactly as it was.
  if (appearance.face === 'bloom') root.dataset.face = 'bloom';
  else delete root.dataset.face;
}

/**
 * The first `count` characters a person sees (grapheme clusters, not UTF-16
 * units): an initial cut from "🐶 Rex" or "𠮷田" with .slice(0, 1) was half a
 * surrogate pair, drawn as a box (UI sign-off, 2026-11-28).
 */
const SEGMENTER = typeof Intl !== 'undefined' && Intl.Segmenter ? new Intl.Segmenter(undefined, { granularity: 'grapheme' }) : null;
export function firstChars(text, count = 1) {
  const s = String(text ?? '');
  if (!s) return '';
  const parts = SEGMENTER ? Array.from(SEGMENTER.segment(s), (g) => g.segment) : Array.from(s);
  return parts.slice(0, count).join('');
}

/*
 * Right-to-left names inside a left-to-right board (UI sign-off: Arabic and
 * Hebrew names). A name is a run of text the board does not own: "سارة 2" or
 * "שירה (אורחת)" placed beside " is home", " · 21°" or a time takes the
 * neutral characters and the numbers around it into its own direction, and
 * the sentence reorders ("21° · 2 سارة"). The Unicode answer is to isolate
 * the name: in the DOM with `<bdi>` or `dir="auto"` (core/dom.js bdi, NAME),
 * and inside a string, for a sentence built as one text node or an
 * aria-label, with FIRST STRONG ISOLATE … POP DIRECTIONAL ISOLATE (U+2068,
 * U+2069), the plain-text form of the same isolate. Only a name that runs
 * against the page is wrapped: one holding a right-to-left letter, or, on a
 * right-to-left page, a left-to-right letter; every other house's strings
 * are unchanged.
 */
/** Hebrew, Arabic, Syriac, Thaana, NKo, Samaritan, Mandaic, their presentation forms, and the RTL SMP blocks. */
const RTL_LETTER = /[\u0590-\u08FF\uFB1D-\uFDFF\uFE70-\uFEFC]|\uD802[\uDC00-\uDFFF]|\uD803[\uDC00-\uDFFF]|\uD83A[\uDC00-\uDFFF]|\uD83B[\uDC00-\uDEFF]/;
export const FSI = '\u2068';
export const PDI = '\u2069';

/** True when the text holds a right-to-left letter. */
export function hasRtl(text) {
  return RTL_LETTER.test(String(text ?? ''));
}

/**
 * A name made safe to put inside a sentence held in one string: wrapped in
 * FSI … PDI when it holds right-to-left letters, returned as it is otherwise.
 * Never wraps twice. For the DOM, prefer `bdi()` / `NAME` (core/dom.js).
 */
export function isolate(name) {
  const s = name === null || name === undefined ? '' : String(name);
  if (!s || !foreign(s) || (s.startsWith(FSI) && s.endsWith(PDI))) return s;
  return `${FSI}${s}${PDI}`;
}

// A letter written left to right: any letter that is not a right-to-left one.
const LTR_LETTER = /[^\P{L}\u0590-\u08FF\uFB1D-\uFDFF\uFE70-\uFEFC]/u;

/** True when the page is laid out right to left (core/i18n.js sets dir on the root). */
function pageIsRtl() {
  try {
    return typeof document !== 'undefined' && document.documentElement?.getAttribute('dir') === 'rtl';
  } catch {
    return false;
  }
}

/**
 * True when a name runs against the page: right-to-left letters on a left to
 * right page, or, on a right-to-left page (an Arabic house), left-to-right
 * ones ("Living Room 2" in an Arabic sentence keeps its number with it).
 */
function foreign(s) {
  return hasRtl(s) || (pageIsRtl() && LTR_LETTER.test(s));
}

/**
 * A sentence the server wrote with a name inside it ("{name} — open": an
 * alert's text, with the name it was built from beside it): the name
 * isolated where it appears, for display only. The server's text stays as it
 * was, so a comparison against the raw name still holds.
 */
export function isolateIn(text, name) {
  const s = text === null || text === undefined ? '' : String(text);
  const n = name === null || name === undefined ? '' : String(name);
  if (!n || !foreign(n) || !s.includes(n)) return s;
  return s.split(n).join(isolate(n));
}
