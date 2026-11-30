/**
 * The scene row — the house's named moments, above the grid.
 *
 * "Goodnight" is one tap where turning nine things off is nine, and every
 * mature home dashboard puts that row above the device grid for exactly that
 * reason. Apple Home and Google Home both lead with it.
 *
 * Scenes live in Home Assistant, not here, and that is deliberate. A scene has
 * to fire from a voice assistant, from an automation at sunset and from a phone
 * on the way home; one stored only in this dashboard's database would be
 * invisible to all three. This house already has forty-nine of them. So the row
 * is a *view* of `scene.*` and `script.*` entities, and activating one is a
 * plain service call.
 *
 * The one thing it adds is ranking by time of day. A row that always reads
 * "Good morning · Cooking · Movie · Goodnight" wastes three of its four slots
 * for most of the day; the same four ordered by hour puts the likely one first,
 * which on a small panel is the difference between one tap and a scroll.
 */

import { NAME, el, icon as iconEl } from '../core/dom.js';
import { friendlyName, isUnavailable, isolate } from '../core/format.js';
import { ICONS } from '../core/icons.js';

/**
 * When a scene is most likely to be wanted, guessed from its name.
 *
 * Names, not metadata, because Home Assistant has no field for this and asking
 * somebody to fill one in for forty-nine scenes is asking them not to use the
 * feature. The words people actually use are few and stable.
 */
const TIME_WORDS = [
  { hours: [5, 11], words: ['morning', 'wake', 'sunrise', 'breakfast', 'start'] },
  { hours: [11, 17], words: ['day', 'afternoon', 'work', 'focus', 'bright', 'clean'] },
  { hours: [17, 22], words: ['evening', 'dinner', 'cook', 'movie', 'relax', 'tv', 'dim'] },
  { hours: [22, 5], words: ['night', 'bed', 'sleep', 'goodnight', 'off', 'away'] },
];

/** Icons by the same words, so a row of scenes is not a row of identical dots. */
const SCENE_ICONS = [
  { icon: 'weather', words: ['morning', 'sunrise', 'wake', 'day'] },
  { icon: 'play', words: ['movie', 'tv', 'plex', 'youtube', 'game', 'gaming'] },
  { icon: 'fire', words: ['dinner', 'cook', 'warm', 'cosy', 'cozy'] },
  { icon: 'powerOff', words: ['off', 'goodnight', 'night', 'bed', 'sleep', 'away'] },
  { icon: 'flash', words: ['energize', 'energise', 'party'] },
  { icon: 'lightbulbOff', words: ['dim', 'dimmed', 'low'] },
  { icon: 'powerStandby', words: ['relax', 'rest', 'chill', 'calm', 'unwind'] },
  { icon: 'textBox', words: ['read', 'reading', 'book', 'study'] },
  { icon: 'lightbulb', words: ['bright', 'focus', 'work', 'light', 'concentrate'] },
];

/**
 * The names as the chips wear them: a shared leading word is the room saying
 * its own name ("Kitchen Relax", "Kitchen Dimmed", …) — on that room's own
 * wall it is pure noise, so when *every* scene in the row starts with the same
 * word it is dropped. One odd scene out keeps every name whole, because then
 * the word is distinguishing something.
 */
export function stripSharedPrefix(names) {
  if (names.length < 2) return names;
  const first = String(names[0] ?? '').split(/\s+/)[0];
  if (!first) return names;
  const shared = names.every((name) => {
    const rest = String(name ?? '').slice(first.length).trim();
    return String(name ?? '').toLowerCase().startsWith(first.toLowerCase()) && rest.length > 0;
  });
  return shared ? names.map((name) => String(name).slice(first.length).trim()) : names;
}

function inWindow(hour, [from, to]) {
  return from <= to ? hour >= from && hour < to : hour >= from || hour < to;
}

/**
 * How well a scene fits the current hour. Higher sorts earlier.
 *
 * Zero for a scene whose name says nothing about time — which leaves it in the
 * order the author gave, rather than shuffling it somewhere arbitrary.
 */
export function timeScore(name, hour) {
  const text = String(name ?? '').toLowerCase();
  for (const { hours, words } of TIME_WORDS) {
    if (!words.some((word) => text.includes(word))) continue;
    return inWindow(hour, hours) ? 2 : -1;
  }
  return 0;
}

export function iconFor(name) {
  const text = String(name ?? '').toLowerCase();
  for (const { icon, words } of SCENE_ICONS) {
    if (words.some((word) => text.includes(word))) return ICONS[icon] ?? ICONS.scene;
  }
  return ICONS.scene ?? ICONS.button;
}

/** The row's contents, ranked. Pure, so the ordering is testable directly. */
export function orderScenes(entityIds, states, hour) {
  return entityIds
    .map((entityId, index) => ({
      entityId,
      index,
      name: friendlyName(states?.[entityId], {}, entityId),
    }))
    .map((scene) => ({ ...scene, score: timeScore(scene.name, hour) }))
    // Stable within a score, so a row of scenes that say nothing about time
    // stays in the order somebody put them in.
    .sort((a, b) => b.score - a.score || a.index - b.index);
}

export default {
  type: 'scenes',
  displayName: 'Scenes',
  category: 'system',
  defaultSize: { w: 24, h: 2 },
  minSize: { w: 4, h: 1 },

  configSchema: [
    { key: 'entity_ids', type: 'entity-list', label: 'Scenes', required: true },
    { key: 'rank_by_time', type: 'boolean', label: 'Put the likely one first', default: true },
    { key: 'max', type: 'number', label: 'How many to show', default: 5 },
  ],

  render(ctx) {
    const root = el('div', {
      class: 'hd-scenes',
      attrs: { role: 'group', 'aria-label': 'Scenes' },
    });
    root._refs = { signature: null };
    this.update(root, ctx);
    return root;
  },

  update(root, ctx) {
    const entityIds = (ctx.config?.entity_ids ?? []).filter(
      (id) => typeof id === 'string' && id.includes('.'),
    );
    const max = Number(ctx.config?.max ?? 5);
    const hour = new Date().getHours();

    const ordered =
      ctx.config?.rank_by_time === false
        ? entityIds.map((entityId, index) => ({
            entityId,
            index,
            name: friendlyName(ctx.states?.[entityId], {}, entityId),
          }))
        : orderScenes(entityIds, ctx.states, hour);

    const shown = ordered.slice(0, Math.max(1, max));
    // Chips wear the room-stripped name; ranking and icons already matched on
    // the full one, so "Kitchen Nightlight" still ranks as a night scene.
    const labels = stripSharedPrefix(shown.map((scene) => scene.name));

    // Rebuilt only when the row's *contents* change. Ranking moves at most
    // once an hour, and replacing the buttons on every state batch would
    // restart their entry animation several times a minute.
    const signature = shown.map((scene) => scene.entityId).join('|');
    if (signature === root._refs.signature) return;
    root._refs.signature = signature;

    root.replaceChildren(
      ...shown.map((scene, index) => {
        const state = ctx.states?.[scene.entityId];
        const domain = scene.entityId.split('.')[0];
        const label = labels[index];
        return el('button', {
          class: ['hd-scene', isUnavailable(state) ? 'is-unavailable' : null],
          attrs: { type: 'button', 'data-entity': scene.entityId },
          children: [
            el('span', {
              class: 'hd-scene__icon',
              children: [iconEl(iconFor(scene.name), { size: 22 })],
            }),
            el('span', { class: 'hd-scene__name', text: label, attrs: { ...NAME } }),
          ],
          on: {
            click: (event) => {
              const chip = event.currentTarget;
              if (chip.getAttribute('aria-busy') === 'true' || isUnavailable(state)) return;
              // The chip's own states, on the chip: busy while the house is
              // asked, a brief "done" wash on success, the alert edge on
              // failure. The toast still says it for the room.
              chip.setAttribute('aria-busy', 'true');
              chip.classList.remove('is-done', 'is-error');
              const settle = (cls) => {
                chip.removeAttribute('aria-busy');
                chip.classList.add(cls);
                clearTimeout(chip._settleTimer);
                chip._settleTimer = setTimeout(() => chip.classList.remove(cls), cls === 'is-done' ? 900 : 1400);
              };
              // `scene.turn_on` applies a scene and `script.turn_on` runs a
              // script — the same service name in two domains, which is why the
              // domain is taken from the entity id rather than assumed.
              Promise.resolve(ctx
                .callService(domain, 'turn_on', { target: { entity_id: scene.entityId } }))
                .then(() => { settle('is-done'); ctx.notify?.(isolate(scene.name), 'info'); })
                .catch((error) => { settle('is-error'); ctx.notify?.(error?.message ?? 'Could not run', 'error'); });
            },
          },
        });
      }),
    );
  },
};
