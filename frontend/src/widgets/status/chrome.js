/**
 * The strip's chrome beside the chips: the clock, the date/weather context and
 * the scene chips. Split out of `status.js`.
 */

import { runAction } from '../../core/actions.js';
import { NAME, el } from '../../core/dom.js';
import { formatState, formatTime, friendlyName, isUnavailable } from '../../core/format.js';
import { formatLocale } from '../../core/i18n.js';

/**
 * Paint the time into the chrome clock.
 *
 * Through `formatTime`, so the strip can never disagree with the ambient clock
 * about how this house writes the time. The meridiem — when the house writes
 * one — is set small and dim: "6:42" is the datum, "PM" is its qualifier.
 */
export function paintClock(node, now = new Date()) {
  const text = formatTime(now);
  const meridiem = text.match(/^(.*\d)\s*([AP]\.?M\.?)$/i);
  node.replaceChildren(
    ...(meridiem
      ? [
          el('span', { text: meridiem[1] }),
          el('span', { class: 'hd-summary__clock-suffix', text: ` ${meridiem[2]}` }),
        ]
      : [el('span', { text })]),
  );
}

/**
 * "Wed, Jul 30 · 78° clear" — the clockchrome's context span (v2).
 *
 * The date and the outside temperature are the two facts the artifact puts
 * beside the clock, dim and small: the strip already owns the glance layer,
 * and "do I need a coat" is the second most-glanced datum after the time.
 * The weather entity is the configured one, or the first the house has — the
 * same rule the resting screen uses, so the two can never disagree about
 * what "outside" means. Empty when the house has no weather at all: the CSS
 * `:empty` rule removes the span rather than leaving a dangling dot.
 */
export function paintContext(node, states, config, now = new Date()) {
  const date = now.toLocaleDateString(formatLocale(), {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
  });
  const entityId =
    config?.weather_entity || Object.keys(states ?? {}).find((id) => id.startsWith('weather.'));
  const state = entityId ? states?.[entityId] : null;
  let outside = '';
  if (state && !isUnavailable(state)) {
    const temperature = state.attributes?.temperature;
    if (Number.isFinite(temperature)) {
      // "78° clear", lowercased the way the artifact writes it — the words
      // qualify the number, they are not a headline.
      outside = `${Math.round(temperature)}° ${formatState(state).toLowerCase()}`;
    }
  }
  // Every state batch runs update(), and update() runs this: a DOM replace,
  // a style recalc and a paint per batch for text that changes once a day.
  // The strings are the signature; the same strings are the same DOM.
  const signature = `${date}|${outside}`;
  if (node.dataset.sig === signature) return;
  node.dataset.sig = signature;
  /* The date and the weather are separate spans, not one string, so a narrow
   * held strip can keep the conditions and drop the date (RUNTIME-FIX #6): the
   * boards carry no weather tile (complaint 3), so this strip is the phone's
   * ONE weather. On a wall the three children render "Wed, Aug 4 · 78° clear"
   * exactly as the single text node did — byte-identical. */
  const children = [el('span', { class: 'hd-summary__context-date', text: date })];
  if (outside) {
    children.push(
      el('span', { class: 'hd-summary__context-sep', attrs: { 'aria-hidden': 'true' }, text: ' · ' }),
      el('span', { class: 'hd-summary__context-wx', text: outside }),
    );
  }
  node.replaceChildren(...children);
}

/**
 * The scene chips that ride in the band — "one touch from rest".
 *
 * Scenes shipped as a full-width five-row card competing with the room's real
 * controls; the artifact puts them in the chrome, beside the clock, "in chrome,
 * every phase". The chips themselves were already right — this is placement,
 * not pixels. Nothing is derived: the board names its scenes, because "every
 * scene in the house" is a menu and the point is the three you actually press.
 *
 * A real control, so a real action path: `runAction`, which means a scene
 * guarded by a confirmation or a PIN keeps its guard here too.
 */
export function buildSceneChips(entityIds, ctx) {
  const ids = (entityIds ?? []).filter((id) => typeof id === 'string' && id.includes('.'));
  if (!ids.length) return null;
  return el('div', {
    class: 'hd-summary__scenes',
    attrs: { role: 'group', 'aria-label': 'Scenes' },
    children: ids.map((entityId) =>
      el('button', {
        class: 'hd-summary__scene',
        attrs: { type: 'button', 'data-entity': entityId, ...NAME },
        // The friendly name, or the id's own tail — never a bare entity id
        // with its domain on the front, which is the v1 tell.
        text: friendlyName(ctx.states?.[entityId], {}, entityId),
        on: {
          click: () => {
            runAction({ action: 'toggle' }, ctx, entityId);
          },
        },
      }),
    ),
  });
}
