/**
 * The status strip's vocabulary: what it reports, in consequence order. Split
 * out of `status.js`, whose header carries the strip's two rules.
 */

import { isActive } from '../../core/format.js';
import { ICONS } from '../../core/icons.js';
import { playingIn } from '../../core/playing.js';

/**
 * The categories, most consequential first.
 *
 * `match` decides membership from the entity id and state alone — no area
 * registry, no device-class table that has to be kept in step with Home
 * Assistant. `off`/`bulk` are the category's obvious opposite, and a category
 * without one (an open door; a running furnace) is reported but not actioned,
 * because there is no service that closes a door.
 *
 * `verb` is the state word on its own, for the chip that names a single
 * entity: "Front gate open" wants "open" where the counted phrase wants
 * "door open" — the name already says it is a door.
 */
export const CATEGORIES = [
  {
    key: 'locks',
    icon: ICONS.lockOpen,
    tone: 'alert',
    singular: 'unlocked',
    plural: 'unlocked',
    verb: 'unlocked',
    match: (id, state) => id.startsWith('lock.') && state.state === 'unlocked',
    off: { domain: 'lock', service: 'lock' },
    bulk: (n) => (n === 1 ? 'Lock it' : `Lock all ${n}`),
  },
  {
    key: 'doors',
    icon: ICONS.doorOpen,
    tone: 'alert',
    singular: 'door open',
    plural: 'doors open',
    verb: 'open',
    match: (id, state) =>
      id.startsWith('binary_sensor.') &&
      ['door', 'garage_door', 'window', 'opening'].includes(state.attributes?.device_class) &&
      state.state === 'on',
  },
  {
    key: 'media',
    icon: ICONS.play,
    tone: 'active',
    singular: 'playing',
    plural: 'playing',
    verb: 'playing',
    /* Not a per-entity `match`: "what is playing" is a question about a SET —
     * the board's rooms, televisions removed — and a predicate handed one
     * entity at a time cannot ask it. That shape is why this line printed
     * "5 playing" beside a two-room dock and offered to pause the
     * living-room television (core/playing.js).
     *
     * What the set shape makes ASKABLE and this batch does not answer:
     * `playingIn` does not fold a group, so two speakers playing one stream
     * still count two and "Pause all 2" still names both, exactly as they
     * did before. The question needs the whole set in hand, which is why it
     * could not even be posed while this was a `match`; a later batch owes
     * the answer, and this comment claims only the scope and the television
     * (pinned at core/playing.test.js, "counts a grouped pair twice").
     *
     * An empty scope means the whole house, as the dock already decided
     * (runtime/nowplaying.js:117 filters only when `preferred` is non-empty),
     * so a board that named no players, the builder's preview and any widget
     * mounted without a dashboard say exactly what they say today.
     *
     * A scope with nothing playing counts nothing — no house fallback. The
     * fallback would put an out-of-scope player into `entityIds`, which is
     * what "Pause all" acts on, and that is this defect wearing a different
     * hat. The way back from a folded bar is the handle chip (`specs.js`). */
    select: (pool, { scope = null, registry = null } = {}) =>
      playingIn(pool, { scope: scope?.length ? scope : null, registry }),
    off: { domain: 'media_player', service: 'media_pause' },
    bulk: (n) => (n === 1 ? 'Pause it' : `Pause all ${n}`),
  },
  {
    key: 'lights',
    icon: ICONS.light,
    tone: 'active',
    singular: 'light on',
    plural: 'lights on',
    verb: 'on',
    match: (id, state) => id.startsWith('light.') && state.state === 'on',
    off: { domain: 'light', service: 'turn_off' },
    bulk: (n) => (n === 1 ? 'Turn it off' : `Turn all ${n} off`),
  },
  {
    key: 'covers',
    icon: ICONS.window,
    tone: 'active',
    singular: 'blind open',
    plural: 'blinds open',
    verb: 'open',
    match: (id, state) => id.startsWith('cover.') && isActive(state),
    off: { domain: 'cover', service: 'close_cover' },
    bulk: (n) => (n === 1 ? 'Close it' : `Close all ${n}`),
  },
  {
    key: 'fans',
    icon: ICONS.fan,
    tone: 'active',
    singular: 'fan on',
    plural: 'fans on',
    verb: 'on',
    match: (id, state) => id.startsWith('fan.') && state.state === 'on',
    off: { domain: 'fan', service: 'turn_off' },
    bulk: (n) => (n === 1 ? 'Turn it off' : `Turn all ${n} off`),
  },
  {
    key: 'climate',
    icon: ICONS.climate,
    tone: 'active',
    singular: 'running',
    plural: 'running',
    verb: 'running',
    match: (id, state) =>
      id.startsWith('climate.') &&
      ['heating', 'cooling', 'drying'].includes(state.attributes?.hvac_action),
  },
];

export const DEFAULT_CATEGORIES = CATEGORIES.map((category) => category.key);
