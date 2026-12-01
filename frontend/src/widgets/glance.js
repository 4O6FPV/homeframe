/**
 * The safety strip: a row of status chips that says whether it acts or reads.
 *
 * This is the artifact's `R.glance`, and it is the card the boards were using
 * `entity-group` for — which was the wrong shape entirely. A group tile is one
 * subject with a roster underneath it: an icon, a name, a summary line, then
 * members. The artifact's Locks and Doors are not that. They are a labeled
 * strip of independent things, each with its own glyph, its own name and its
 * own word, laid side by side.
 *
 * The difference is not decoration. A group tile answers "how many of these
 * are on"; a glance strip answers "which one is open" — and on a wall the
 * second question is the one being asked. Reported directly: the boards did
 * not look like the artifact while passing every structural check, because the
 * checks knew where the card sat and nothing about what it was.
 *
 * The header carries the contract in two words. LOCKS says "tap to act";
 * DOORS says "reads only". That is the §3 rule made visible on the face rather
 * than discovered by pressing: a lock is a service call, a contact sensor is
 * information, and the card says which before you reach for it.
 */

import { attachGestures, isReportOnly } from '../core/actions.js';
import { NAME, el, icon as iconEl, wordGap } from '../core/dom.js';
import { entityList, friendlyName, isActive, isUnavailable, isolate } from '../core/format.js';
import { ICONS } from '../core/icons.js';
import { createTile } from './base.js';

/**
 * What one member looks like, in the words and colors of its own domain.
 *
 * Hue carries the reading, and it is the *same* reading the tiles give, so a
 * strip of five chips is scannable before a single word is read — which is
 * the entire job of a card you pass at three meters. A lock follows the
 * house's instruction ("red for locked, green for unlocked",
 * DESIGN-LANGUAGE.md § Icon-first state controls): locked is `alert`,
 * unlocked is `ok` — the lock tile beside it says the same, and while the
 * glance's hue token resolved to nothing the two could disagree unseen. A
 * door or cover standing open is `alert` (a thing to notice), closed is `ok`;
 * everything else rests at `presence`.
 */
export function glanceState(entityId, state) {
  const domain = String(entityId ?? '').split('.')[0];
  if (!state || isUnavailable(state)) {
    return { word: 'Unavailable', tone: 'presence', icon: ICONS.help ?? ICONS.alert, open: false };
  }
  const active = isActive(state);
  if (domain === 'lock') {
    return {
      word: active ? 'Unlocked' : 'Locked',
      tone: active ? 'ok' : 'alert',
      icon: active ? (ICONS.lockOpen ?? ICONS.lock) : ICONS.lock,
      open: active,
    };
  }
  if (domain === 'cover') {
    const isGarage = /garage/i.test(entityId);
    return {
      word: active ? 'Open' : 'Closed',
      tone: active ? 'alert' : 'ok',
      icon: isGarage
        ? (active ? (ICONS.garageOpen ?? ICONS.garage) : (ICONS.garage ?? ICONS.window))
        : ICONS.window,
      open: active,
    };
  }
  // A contact sensor, which is the read-only case and the reason the header
  // exists.
  const isGate = /gate/i.test(entityId);
  return {
    word: active ? 'Open' : 'Closed',
    tone: active ? 'alert' : 'presence',
    icon: isGate
      ? (ICONS.gate ?? ICONS.fence ?? ICONS.door)
      : (active ? (ICONS.doorOpen ?? ICONS.door) : ICONS.door),
    open: active,
  };
}

/** Does *anything* on this strip have a service behind it? */
export function stripActs(entityIds) {
  return entityIds.some((id) => !isReportOnly(id));
}

/**
 * The name without the integration's throat-clearing.
 *
 * Home Assistant calls it "Front Door Sensor Door" and "Garage Door Lock". The
 * artifact calls the same things "Front door" and "Garage". Both are on a chip
 * whose glyph is already a padlock and whose second line already says Locked,
 * so the words "Sensor", "Lock" and a repeated "Door" are three ways of saying
 * what the card has said twice — and on a 12px line at three meters they are
 * what pushes the actual name out of view.
 *
 * Trailing noise only, and never below two words — which is the whole rule and
 * was arrived at by getting it wrong first. Stripping greedily turned "Front
 * Door Lock" into "Front", which is not a shorter name for the front door, it
 * is a different and useless one. Two words is where a name stops being a
 * location and starts being an adjective.
 *
 *   Front Door Sensor Door -> Front Door
 *   Front Gate Sensor Door -> Front Gate
 *   Front Door Lock        -> Front Door
 *   Garage Door            -> Garage Door   (already two)
 *   Lock                   -> Lock          (nothing to spare)
 */
export function tidyName(name) {
  const words = String(name ?? '').trim().split(/\s+/).filter(Boolean);
  if (!words.length) return String(name ?? '').trim();
  const noise = /^(sensor|lock|door|cover|contact)$/i;
  while (words.length > 2 && noise.test(words[words.length - 1])) words.pop();
  return words.join(' ');
}

/* The token each tone resolves to.
 *
 * This used to be spelled `var(--hue-${tone})` inline, and two of the three
 * tones have no such token: the semantic pair is `--hd-ok` / `--hd-alert`,
 * and only presence is a `--hue-*`. An undefined custom property makes every
 * declaration that reads it invalid at computed-value time, so a locked lock
 * and a closed garage drew their glyph in plain text ink with no circle
 * behind it, while the doors beside them (presence) wore the artifact's
 * `.c-ic` — the live bedroom wall, 2026-08-19: three lock items with bare
 * glyphs next to three doors with rings. Worse, an *unlocked* lock lost its
 * alert color entirely. */
const TONE_TOKEN = {
  ok: 'var(--hd-ok)',
  alert: 'var(--hd-alert)',
  presence: 'var(--hue-presence)',
};

const glanceWidget = {
  type: 'glance',
  displayName: 'Status strip',
  category: 'entity',
  defaultSize: { w: 3, h: 1 },
  minSize: { w: 2, h: 1 },
  supportedDomains: ['lock', 'cover', 'binary_sensor'],
  configSchema: [
    { key: 'entity_ids', type: 'entity-list', label: 'Things to show', required: true },
    { key: 'name', type: 'text', label: 'Title', default: 'Status' },
  ],

  render(ctx) {
    const items = el('div', { class: 'hd-glance__items' });
    const head = el('div', { class: 'hd-glance__head' });
    const body = el('div', { class: 'hd-glance', children: [head, items] });

    // No `createTile` header: this card has no single subject, so an icon
    // circle and a state line would be describing something that does not
    // exist. Its own two-word header does that job instead.
    const { root, refs } = createTile(ctx, {
      extraClass: ['hd-tile--glance', 'hd-tile--flat'],
      body,
    });
    refs.nameNode.hidden = true;
    refs.valueNode.hidden = true;
    refs.iconHolder?.parentElement && (refs.iconHolder.parentElement.hidden = true);

    root._refs = { ...refs, head, items, rows: new Map(), ownsValue: true };
    /* The head stands down by RUNG, in the stylesheet, and not by measurement
     * here (D1).
     *
     * The reasoning it replaces is still right: at h=1 the card is one row of
     * glass, and "LOCKS · tap to act" above the items costs exactly the row
     * it exists to introduce — while every item already names itself ("front
     * door · Locked"). What was wrong is WHO decides. A head that hides when
     * the card happens to overflow hides on one side of the dock edge and not
     * the other, and V19 compares the face: measured, the head was hidden on
     * the tablet and the phone and shown on the desk and in the kitchen, all
     * on the same `strip` rung. `.hd-tile--glance[data-rung='strip']
     * .hd-glance__head { display: none }` is the same decision taken by the
     * box the tile was given, which is identical in both dock states by
     * construction — and the rung is stamped from that box before the ladder
     * runs, so it cannot oscillate with its own effect.
     *
     * The defect the step was written for does not come back. Without a plan
     * the shared ladder falls through to `minimal`, and `onMinimal` refuses
     * to shed the body of a card whose tile header is hidden — which is this
     * card. An empty rectangle is not reachable from here. */
    this.update(root, ctx);
    return root;
  },

  update(root, ctx) {
    const refs = root._refs;
    if (!refs) return;
    const entityIds = entityList(ctx.config);
    const acts = stripActs(entityIds);

    refs.head.replaceChildren(
      el('span', { class: 'hd-glance__title', text: ctx.config?.name ?? 'Status', attrs: { ...NAME } }),
      // The §3 contract, on the face. "tap to act" and "reads only" are the
      // artifact's own words.
      el('span', { class: 'hd-glance__kind', text: acts ? 'tap to act' : 'reads only' }),
    );

    const signature = entityIds.join('|');
    if (refs.items.dataset.signature !== signature) {
      refs.items.dataset.signature = signature;
      /* How many ways the strip is divided.
       *
       * CSS cannot count its own siblings, and each item has to know its share
       * of the strip to size its padding and its circle from it (see
       * `--hd-glance-room`). One number, published where the stylesheet can
       * read it, is the whole mechanism — without it every item on a two-door
       * card drew at the width a five-door card would give it and clipped the
       * names to three letters. */
      refs.items.style.setProperty('--hd-glance-n', String(Math.max(1, entityIds.length)));
      refs.rows.clear();
      refs.items.replaceChildren(
        ...entityIds.map((entityId) => {
          const actionable = !isReportOnly(entityId);
          const node = el(actionable ? 'button' : 'div', {
            class: ['hd-glance__item', actionable ? 'is-act' : 'is-ro'],
            attrs: actionable
              ? { type: 'button', 'data-entity': entityId }
              : { 'data-entity': entityId, role: 'status' },
            children: [
              el('span', { class: 'hd-glance__ic' }),
              el('span', {
                class: 'hd-glance__tx',
                children: [
                  el('span', { class: 'hd-glance__n', attrs: { ...NAME } }),
                  wordGap(),
                  el('span', { class: 'hd-glance__s' }),
                ],
              }),
            ],
          });
          /* Both kinds hold for depth; only one taps.
           *
           * A door you cannot close is still a door you might want the history
           * of, so the hold survives — it is the tap that would have been a
           * lie. Same rule the tiles and the chips follow.
           */
          attachGestures(node, {
            onTap: actionable
              ? () => {
                const live = root._ctx ?? ctx;
                const domain = entityId.split('.')[0];
                const state = live.states?.[entityId];
                // An unavailable member is told so, not asked (FR-HA-9).
                if (node.getAttribute('aria-disabled') === 'true' || node.getAttribute('aria-busy') === 'true') return;
                const service = domain === 'lock'
                  ? (isActive(state) ? 'lock' : 'unlock')
                  : (isActive(state) ? 'close_cover' : 'open_cover');
                // Busy while the house is being asked; the error edge flashes
                // and clears. Both are states of the chip, not of the card.
                node.setAttribute('aria-busy', 'true');
                node.classList.remove('is-error');
                Promise.resolve(live.callService(domain, service, { target: { entity_id: entityId } }))
                  .catch((error) => {
                    node.classList.add('is-error');
                    clearTimeout(node._errorTimer);
                    node._errorTimer = setTimeout(() => node.classList.remove('is-error'), 1400);
                    live.notify?.(error?.message ?? 'Command failed', 'error');
                  })
                  .finally(() => node.removeAttribute('aria-busy'));
              }
              : undefined,
            onHold: () => {
              // Title the detail with the chip's own name, not the strip's.
              // `ctx.config.name` is the card title ("Doors"), so holding the
              // Front Door chip used to open a screen headed "Doors — Closed" —
              // the strip's subject standing in for the chip's, the repo's
              // "right value, wrong subject" shape. The chip already tidies the
              // entity's HA name to "Front Door"; the detail wears that.
              const live = root._ctx ?? ctx;
              const name = tidyName(friendlyName(live.states?.[entityId], {}, entityId));
              live.openMoreInfo?.(entityId, { config: { name } });
            },
          });
          refs.rows.set(entityId, node);
          return node;
        }),
      );
    }

    for (const entityId of entityIds) {
      const node = refs.rows.get(entityId);
      if (!node) continue;
      const seen = glanceState(entityId, ctx.states?.[entityId]);
      node.style.setProperty('--hd-glance-hue', TONE_TOKEN[seen.tone] ?? TONE_TOKEN.presence);
      node.classList.toggle('is-open', seen.open);
      // The disabled state: a member the house cannot speak for. Marked, not
      // `disabled` — the hold still opens its history, so it stays focusable.
      if (seen.word === 'Unavailable' && node.classList.contains('is-act')) {
        node.setAttribute('aria-disabled', 'true');
      } else {
        node.removeAttribute('aria-disabled');
      }
      const glyph = node.querySelector('.hd-glance__ic');
      if (glyph.dataset.icon !== seen.icon) {
        glyph.dataset.icon = seen.icon;
        glyph.replaceChildren(iconEl(seen.icon, { size: 22 }));
      }
      const label = tidyName(friendlyName(ctx.states?.[entityId], {}, entityId));
      node.querySelector('.hd-glance__n').textContent = label;
      node.querySelector('.hd-glance__s').textContent = seen.word;
      // The name is what the chip shows (WCAG 2.5.3: say what you see); the
      // full name, when the 12px line shortened it, rides as the description.
      const full = friendlyName(ctx.states?.[entityId], {}, entityId);
      node.setAttribute('aria-label', `${isolate(label)} — ${seen.word}`);
      if (full !== label) node.setAttribute('aria-description', full);
      else node.removeAttribute('aria-description');
    }

    root._fit?.reflow();
  },
};

export default glanceWidget;
