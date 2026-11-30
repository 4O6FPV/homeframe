/**
 * The strip's sweep and its words — which categories own what, and how a chip
 * says it. Split out of `status.js`.
 */

import { friendlyName, isUnavailable, isolate, isolateIn } from '../../core/format.js';
import { withoutIgnored } from '../../core/ignored.js';
import { CATEGORIES, DEFAULT_CATEGORIES } from './categories.js';

/**
 * Which entities each category currently owns.
 *
 * One pass over the state map rather than one per category: this runs on every
 * batch of state changes, and the live instance has ~2,800 entities.
 */

export function summarise(states, {
  categories = DEFAULT_CATEGORIES, exclude = [], scope = null, registry = null,
} = {}) {
  // The strip derives its own contents, so the house-wide ignore list applies
  // as well as this widget's own exclusions. The two are different questions:
  // "never mention this anywhere" and "not on this particular strip".
  // Named rather than reassigned over the parameter: the two are genuinely
  // different sets, and a single `states` that means the raw map on one line
  // and the filtered one on the next is how an ignored entity gets back onto
  // the strip.
  const visible = withoutIgnored(states);
  const wanted = CATEGORIES.filter((category) => categories.includes(category.key));
  const skip = new Set(exclude);
  const found = new Map(wanted.map((category) => [category.key, []]));
  /* One pool, both paths. A set-valued category answers over exactly the
   * entities the per-entity loop would have seen, so the house-wide ignore
   * list and this strip's own `exclude` still apply — `playing.js` answers
   * "what is playing", not "what this strip may mention", and that filter
   * stays here on purpose. */
  const pool = Object.fromEntries(
    Object.entries(visible ?? {})
      .filter(([id, state]) => state && !skip.has(id) && !isUnavailable(state)),
  );

  for (const [entityId, state] of Object.entries(pool)) {
    for (const category of wanted) {
      if (category.match?.(entityId, state)) {
        found.get(category.key).push(entityId);
        // An entity belongs to one category. Without this a `cover.garage`
        // with a door device class would be counted twice and the strip would
        // contradict itself.
        break;
      }
    }
  }
  // Chip order is unaffected: the return still maps over `wanted` in
  // CATEGORIES order, whichever path filled each bucket.
  for (const category of wanted) {
    if (!category.select) continue;
    found.set(category.key, category.select(pool, { scope, registry }));
  }

  return wanted
    .map((category) => ({ category, entityIds: found.get(category.key) }))
    .filter((entry) => entry.entityIds.length > 0);
}

/**
 * "3 lights on" — and, when the category holds exactly one entity, its name:
 * "Front gate open", not "1 door open".
 *
 * A count is the honest summary of many; of one it is a withholding. The strip
 * exists so that walking past is enough, and "1 door open" makes you stop and
 * tap to learn the one fact the panel already knew. Two and up keep the count —
 * three names would be inventory, which is the thing the strip is not.
 *
 * `name` is optional and empty-safe: an entity with no friendly name and no
 * usable id falls back to the counted phrase rather than rendering " open".
 */
export function phrase(category, count, name = '') {
  if (count === 1 && name) return `${isolate(name)} ${category.verb ?? category.singular}`;
  return `${count} ${count === 1 ? category.singular : category.plural}`;
}

/* Integration-flavored suffixes ("Front Gate Sensor Door") that add device
   taxonomy, not identity. The chip is aimed by name across a room; the noise
   is what pushed the desk's one exception chip past its strip. Trailing only,
   so "Door Sensor Alley" keeps its name and "Front Door" never loses Door
   (the suffix must leave at least one word standing). */
const NAME_NOISE = /\s+(sensor door|sensor|contact sensor|contact)$/i;

export function tidyName(name) {
  const text = String(name ?? '');
  // Only a name of three-plus words can spare its tail: "Front Gate Sensor
  // Door" → "Front Gate", while "Garage Sensor" keeps its whole name rather
  // than becoming an ambiguous "Garage".
  if (text.trim().split(/\s+/).length < 3) return text;
  return text.replace(NAME_NOISE, '') || text;
}

/** The name a singular chip wears — '' when there is nothing honest to say. */
export function singularName(entry, states) {
  if (entry.entityIds.length !== 1) return '';
  const entityId = entry.entityIds[0];
  return tidyName(friendlyName(states?.[entityId], {}, entityId));
}

/**
 * "Front Door is unlocked" when there is one; "3 alerts" when there are more.
 *
 * This said "1 alert" for years, and the reasoning was width: the strip is read
 * on the way past, and a full sentence would push everything else off the end
 * of it. That reasoning was right about many and wrong about one, in exactly
 * the way the counted-category chips already knew — "1 door open" makes you
 * stop and tap to learn the one fact the panel already had, and the strip
 * exists so that walking past is enough. The overflow fold means a long chip
 * costs the tail rather than the truth, and the server has already composed the
 * sentence.
 *
 * Two and up keep the count. Three sentences would be inventory, which is the
 * thing the strip is not.
 */
export function alertPhrase(alerts) {
  const list = Array.isArray(alerts) ? alerts : [];
  const count = typeof alerts === 'number' ? alerts : list.length;
  if (count === 1 && list[0]?.text) return isolateIn(list[0].text, list[0].name);
  return `${count} alert${count === 1 ? '' : 's'}`;
}
