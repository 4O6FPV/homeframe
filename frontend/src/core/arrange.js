/**
 * Arrange mode (#121): a board's own arrangement of its generated tiles.
 *
 * The server generates which tiles a room's window has (api/window.py, the
 * starter boards); the household arranges them: their order, which lead
 * (pinned), which are hidden, each one's size (small, medium, large) and when
 * it shows ("only show when..."). The arrangement is `dashboard.arrange`, kept
 * beside the tiles so regenerating them never wipes it. A board without one is
 * drawn exactly as before: `arrangeConfig` hands back the very config it got.
 *
 * Tiles are named by key (`tileKeys`), not by place, so a regeneration that
 * reorders or relabels them keeps the arrangement on the right tiles.
 *
 * A tile can be shown twice (#149: the same camera small all day and large
 * after dark). The second one is a copy, `arrange.copies` (its own key → the
 * generated tile's key): its own place, size, pin and rule, and no content of
 * its own, so it is always the generated tile as it is now.
 *
 * One screen shape can have an arrangement of its own (#149):
 * `arrange.shapes` (`phone`, `tablet`, `tv`) holds a whole layer drawn in place of the
 * board's (`resolveArrange`). The server picks the layer for the screen asking,
 * so a screen is only ever handed the one it draws; the admin resolves the
 * same way for its preview and its list.
 *
 * The same rules run on the server for the e-ink pictures it draws
 * (backend/homeframe/core/arrange.py); both are tested against one set of cases
 * (backend/tests/fixtures/arrange_cases.json), so a wall and an e-ink display
 * in one room never disagree about which tiles show.
 *
 * Plain functions, no DOM: the screens (pages/window-tiles.js) and the admin's
 * Arrange mode (admin/components/BoardArrange.tsx) both use them.
 */

export const SIZES = ['s', 'm', 'l'];
/** How many tiles a room's row draws on a wall or a TV; the tiles past it are not shown (pages/window-tiles.js). */
export const WALL_ROW = 6;
const UNSURE = new Set(['unavailable', 'unknown', '']);
const TIME = /^([01]\d|2[0-3]):([0-5]\d)$/;

/* --- keys ---------------------------------------------------------------- */

function baseKey(tile) {
  const kind = String(tile?.kind || 'entity');
  // One lights tile per room, whichever light leads it (api/window.py `_matches`).
  if (kind === 'light') return 'light';
  if (kind === 'camera') return `camera:${tile.camera || tile.label || ''}`;
  const entities = (Array.isArray(tile.entities) ? tile.entities : []).filter((e) => typeof e === 'string');
  // The room's blinds together: their members may grow, the tile is the same.
  if (kind === 'cover' && entities.length > 1) return 'cover:group';
  // A custom tile (#42) is its placement on the board, whatever it is labeled.
  const ref = tile.entity || entities[0] || tile.custom || tile.page || tile.tv_room || tile.label || '';
  return `${kind}:${ref}`;
}

/** Each tile's key, in order; a second tile with the same key gets `#2`. */
export function tileKeys(tiles = []) {
  const seen = new Map();
  return tiles.map((tile) => {
    const base = baseKey(tile ?? {});
    const n = (seen.get(base) ?? 0) + 1;
    seen.set(base, n);
    return n === 1 ? base : `${base}#${n}`;
  });
}

/** How many tiles one board may show a second time (the server's MAX_TILE_COPIES). */
export const MAX_COPIES = 8;

/**
 * The board's tiles with the layer's copies (#149), as `{ key, tile, copyOf }`.
 * A copy (`arrange.copies`: its own key → a generated tile's key) is that tile
 * again under its own key, right after it; several copies of one tile follow
 * in the order of their keys. A copy whose tile the board does not have is
 * dormant, and one whose key a generated tile already has is not drawn.
 *
 * @param {object[]} [tiles]
 * @param {{ copies?: Record<string, string> } | null} [arrange]
 */
export function expandTiles(tiles = [], arrange = null) {
  const keys = tileKeys(tiles);
  const taken = new Set(keys);
  const bySource = new Map();
  const copies = arrange?.copies ?? {};
  for (const copy of Object.keys(copies).sort()) {
    const source = copies[copy];
    if (typeof source !== 'string' || taken.has(copy)) continue;
    if (!bySource.has(source)) bySource.set(source, []);
    bySource.get(source).push(copy);
  }
  const out = [];
  tiles.forEach((tile, index) => {
    const key = keys[index];
    out.push({ key, tile, copyOf: null });
    for (const copy of bySource.get(key) ?? []) out.push({ key: copy, tile, copyOf: key });
  });
  return out;
}

/** A key for a new copy of `source` that none of `taken` has: `camera:front_door~2`. */
export function copyKey(source, taken = []) {
  const used = new Set(taken);
  for (let n = 2; ; n += 1) {
    const key = `${source}~${n}`;
    if (!used.has(key)) return key;
  }
}

/** Whether a layer says anything. */
export function hasLayer(arrange) {
  return Boolean(arrange) && Boolean(arrange.order?.length || Object.keys(arrange.tiles ?? {}).length
    || Object.keys(arrange.copies ?? {}).length);
}

/* --- a shape's own layer -------------------------------------------------- */

/** The screen shapes that can have their own arrangement (`arrange.shapes`). */
export const SHAPES = ['phone', 'tablet', 'tv'];
const LAYER_KEYS = ['order', 'tiles', 'copies'];

/**
 * Which shape a screen is, for `resolveArrange`: `phone` (the Homeframe app on
 * a phone, a board made for a phone-sized screen, or any board on a
 * phone-sized glass, #240), `tv` (a board made for a TV), `tablet` (the
 * Homeframe app on a tablet, or a board made for a tablet, #240), or null for
 * every other screen. `form` is what the app said it runs on, `deviceClass`
 * the board's screen size's, `glass` what the page says of its own glass
 * (`glassOf`).
 *
 * @param {{ form?: string | null, deviceClass?: string | null, glass?: string | null }} [screen]
 * @returns {'phone' | 'tablet' | 'tv' | null}
 */
export function shapeOf({ form = null, deviceClass = null, glass = null } = {}) {
  if (form === 'phone' || deviceClass === 'phone' || glass === 'phone') return 'phone';
  if (deviceClass === 'tv') return 'tv';
  if (form === 'tablet' || deviceClass === 'tablet') return 'tablet';
  return null;
}

/** A phone-sized glass: upright (under 600 CSS px wide) or on its side (under 460 tall). */
export const PHONE_GLASS = '(max-width: 599px), (max-height: 459px)';

/**
 * What the page says of its own glass, for the server's `shape_of` (#240):
 * `phone` on a phone-sized glass, else null. A wall's board opened in a phone's
 * browser then draws the phones' arrangement; a paired screen is never asked.
 */
export function glassOf(win = globalThis) {
  try {
    return win?.matchMedia?.(PHONE_GLASS)?.matches ? 'phone' : null;
  } catch {
    return null;
  }
}

/**
 * The one layer a screen of this shape draws: the shape's own where the board
 * has one (whole, in place of the board's: nothing is merged), else the
 * board's. Never carries `shapes`. An arrangement without shapes comes back
 * as it is, the very same object.
 *
 * @param {object | null | undefined} arrange
 * @param {string | null} [shape]
 * @returns {object | null}
 */
export function resolveArrange(arrange, shape = null) {
  if (!arrange) return arrange ?? null;
  const shapes = arrange.shapes;
  if (!shapes || typeof shapes !== 'object' || !Object.keys(shapes).length) return arrange;
  const own = SHAPES.includes(shape) ? shapes[shape] : null;
  const source = own && typeof own === 'object' ? own : arrange;
  return Object.fromEntries(LAYER_KEYS.filter((key) => key in source).map((key) => [key, source[key]]));
}

/* --- the layer ----------------------------------------------------------- */

/**
 * The tiles as arranged: pinned first, then the rest, each group in the
 * layer's order (tiles the layer has not placed follow, in generated order);
 * hidden ones out. Each carries its `key`, and `size`, `pinned` and `when`
 * where the layer sets them; a copy (`expandTiles`) is a tile like any other,
 * and carries `copy_of`, its tile's key. No layer: the same tiles, untouched.
 */
export function applyArrange(tiles = [], arrange = null) {
  const list = (Array.isArray(tiles) ? tiles : []).filter((t) => t && typeof t === 'object');
  if (!hasLayer(arrange)) return list;
  const per = arrange.tiles ?? {};
  const order = (arrange.order ?? []).filter((k) => typeof k === 'string');
  const rank = new Map(order.map((key, index) => [key, index]));
  const placed = [];
  expandTiles(list, arrange).forEach(({ key, tile, copyOf }, index) => {
    const own = per[key] ?? {};
    if (own.hidden) return;
    const out = { ...tile, key };
    if (copyOf !== null) out.copy_of = copyOf;
    if (SIZES.includes(own.size)) out.size = own.size;
    if (own.pinned) out.pinned = true;
    if (own.when) out.when = { ...own.when };
    placed.push({ group: out.pinned ? 0 : 1, rank: rank.get(key) ?? rank.size + index, out });
  });
  placed.sort((a, b) => a.group - b.group || a.rank - b.rank);
  return placed.map((p) => p.out);
}

/** The window config with its tiles arranged; the very same config when there is no layer. */
export function arrangeConfig(config = {}, arrange = null) {
  if (!hasLayer(arrange)) return config;
  return { ...config, tiles: applyArrange(config.tiles ?? [], arrange) };
}

/** Every entity a rule of the arrangement reads, each shape's own layer included. */
export function ruleEntities(arrange) {
  const out = new Set();
  // A shape's own rules too: one board, one subscription, whichever screen it is on.
  const layers = [arrange, ...Object.values(arrange?.shapes ?? {})];
  for (const layer of layers) {
    for (const own of Object.values(layer?.tiles ?? {})) {
      const when = own?.when ?? {};
      if (typeof when.entity === 'string' && when.entity) out.add(when.entity);
      for (const id of [...(when.people ?? []), ...(when.sensors ?? [])]) if (typeof id === 'string') out.add(id);
    }
  }
  return [...out];
}

/* --- rules --------------------------------------------------------------- */

function minutes(text) {
  const m = typeof text === 'string' ? TIME.exec(text) : null;
  return m ? Number(m[1]) * 60 + Number(m[2]) : null;
}

function timeGate(when, minute) {
  const after = minutes(when.after);
  const before = minutes(when.before);
  if (after === null && before === null) return null;
  if (after !== null && before !== null) {
    if (after === before) return true;
    // 22:00 to 06:00 runs through midnight.
    return after < before ? after <= minute && minute < before : minute >= after || minute < before;
  }
  if (after !== null) return minute >= after;
  return minute < before;
}

function stateOf(states, id) {
  const found = typeof id === 'string' ? states?.[id] : null;
  const value = found?.state;
  if (value === undefined || value === null) return null;
  const text = String(value);
  return UNSURE.has(text) ? null : text;
}

const norm = (text) => String(text).toLowerCase().replace(/[\s_-]+/g, '');

function presenceGate(when, states) {
  if (when.presence === 'home') {
    const known = (when.people ?? []).map((p) => stateOf(states, p)).filter((s) => s !== null);
    if (!known.length) return null;
    return known.some((s) => s === 'home');
  }
  if (when.presence === 'room') {
    const room = norm(when.room ?? '');
    const known = [];
    for (const id of when.sensors ?? []) {
      const value = stateOf(states, id);
      if (value === null) continue;
      if (String(id).startsWith('binary_sensor.')) known.push(value === 'on');
      else {
        // A person's room (sensor.homeframe_<person>_room): its state is the
        // room's name, its `room_id` attribute the room's id.
        const said = new Set([norm(value), norm(states[id]?.attributes?.room_id ?? '')]);
        known.push(Boolean(room) && said.has(room));
      }
    }
    if (!known.length) return null;
    return known.some(Boolean);
  }
  return null;
}

const OFFISH = new Set(['off', 'closed', 'not_home', 'idle', 'standby', 'locked']);

function entityGate(when, states) {
  if (!when.entity) return null;
  const value = stateOf(states, when.entity);
  if (value === null) return null;
  const wanted = when.state;
  const matched = wanted === undefined || wanted === null || wanted === ''
    ? !OFFISH.has(value)
    : value.toLowerCase() === String(wanted).toLowerCase();
  return when.invert ? !matched : matched;
}

/** Whether a rule's time gate says no now: a screen hides such a tile at once (no hold). */
export function outsideTime(when, now = new Date()) {
  if (!when) return false;
  return timeGate(when, now.getHours() * 60 + now.getMinutes()) === false;
}

/** Whether the rule has a time window (a screen re-decides on the minute). */
export function hasTime(when) {
  return Boolean(when) && (minutes(when.after) !== null || minutes(when.before) !== null);
}

/**
 * Whether a tile with this rule shows now: true, false, or null (undecided).
 *
 * Every gate the rule sets must hold. A gate that cannot say (its entity
 * missing or unavailable) leaves the answer undecided unless another gate
 * already says no. `now` is the screen's own clock.
 */
export function decide(when, states, now = new Date()) {
  if (!when) return true;
  const gates = [];
  if (hasTime(when)) gates.push(timeGate(when, now.getHours() * 60 + now.getMinutes()));
  if (when.presence === 'home' || when.presence === 'room') gates.push(presenceGate(when, states));
  if (when.entity) gates.push(entityGate(when, states));
  if (gates.some((g) => g === false)) return false;
  if (gates.some((g) => g === null)) return null;
  return true;
}
