/**
 * The map (FR-W-13). Split out of `tier2.js`.
 */

import { NAME, el, icon as iconEl, resolvePicture, setText } from '../../core/dom.js';
import { entityList, friendlyName, isolate } from '../../core/format.js';
import { ICONS } from '../../core/icons.js';
import { createTile, updateTile } from '../base.js';
import { describePresence } from '../people.js';

export const mapWidget = {
  type: 'map',
  displayName: 'Map',
  category: 'entity',
  defaultSize: { w: 6, h: 5 },
  minSize: { w: 3, h: 3 },
  supportedDomains: ['person', 'device_tracker', 'zone'],
  configSchema: [
    { key: 'entities', type: 'entity-list', label: 'People / trackers',
      domains: ['person', 'device_tracker'] },
    { key: 'name', type: 'text', label: 'Title', default: 'Who is home' },
  ],
  render(ctx) {
    const list = el('ul', { class: 'hd-map__list' });
    const body = el('div', { class: 'hd-map', children: [list] });
    const { root, refs } = createTile(ctx, {
      extraClass: 'hd-tile--map',
      body,
      // Same reason as the calendar: a list of trackers, no single entity.
      icon: ICONS.mapMarker,
    });
    /* Whole rows, never a sliced one — the people card's ladder, not a
     * scroller. The list used to scroll, which on a wall is invisible: a
     * one-row "Who is home" showed the top third of Alex and nothing of
     * Sam, and no probe saw it because a scroll region is exempt from the
     * overflow measure. People off the bottom, counted.
     *
     * The dense rung is gone. It toggled `is-dense` on `.hd-map`, and D2
     * deleted the only block that styled it — `.hd-map.is-dense
     * .hd-map__person { min-height: 38px }` and its 30px portrait — because
     * a 38px pill is under every panel's touch floor. The toggle outlived
     * the rule it drove, so the map's one try-before-shedding step changed
     * nothing and the next thing the ladder did was drop a person. That is
     * worse than it sounds now: the same commit raised the map's rows from
     * 46px to `--hd-people-row`, so the rows grew while the step that used
     * to absorb the growth had already been emptied out. A widget's plan
     * must not spend a rung on a class nobody styles. */
    const more = el('li', { class: 'hd-map__more' });
    more.hidden = true;
    root._fitPlan = () => ({
      // The list alone: it carries the 6px of padding the presence ring needs
      // and the negative margin that puts it back, and a region that starts
      // 6px above its parent's edge would read as overflowing upward.
      regions: [list],
      steps: [
        ...[...list.querySelectorAll('.hd-map__person')]
          .reverse()
          .map((person) => ({ tier: 'preferred', node: person, counts: true })),
      ],
      counter: { node: more, text: (n) => (n === 1 ? '1 more person' : `${n} more people`) },
    });
    root._refs = { ...refs, list, more };
    this.update(root, ctx);
    return root;
  },
  update(root, ctx) {
    const refs = root._refs;
    if (!refs) return;
    updateTile(root, refs, ctx);
    setText(refs.nameNode, ctx.config?.name || 'Who is home');
    setText(refs.valueNode, '');
    root.classList.remove('is-unavailable', 'is-missing');

    // A real tile map needs a tile server, which a LAN-only panel may not have.
    // Presence-with-location is the part that actually gets read at a glance,
    // so that ships now and the tile layer is a later flourish.
    const entities = entityList(ctx.config);
    /* The people card's row, built here with the map's own classes: the face in
     * its ring, the name over the place. "Home" / "Away" / the zone's name —
     * `describePresence` is the people card's vocabulary, so the two cards
     * never disagree about where somebody is (this one used to print
     * `not_home` as "Not home" beside a people card saying "Away"). A row is a
     * button: tap opens the person, and the keyboard gets Enter and Space. */
    const signature = entities
      .map((id) => {
        const state = ctx.states?.[id];
        return `${id}:${state?.state}:${state?.attributes?.entity_picture ?? ''}:${friendlyName(state, {}, id)}`;
      })
      .join('|');
    if (signature === refs.rosterSignature) return;
    refs.rosterSignature = signature;
    refs.list.replaceChildren(
      ...entities.map((entityId) => {
        const state = ctx.states?.[entityId];
        const presence = describePresence(state);
        // Via the backend's picture proxy — HA's host-relative avatar path
        // 404s against the panel's own origin, which drew the broken-image
        // face where the person belonged.
        const url = resolvePicture(entityId, state?.attributes?.entity_picture);
        const fallbackAvatar = () =>
          el('span', {
            class: 'hd-map__avatar',
            children: [iconEl(ICONS.person, { size: 20 })],
          });
        const open = (event) => {
          event.stopPropagation();
          (root._ctx ?? ctx).openMoreInfo?.(entityId);
        };
        return el('li', {
          class: ['hd-map__person', presence.home ? 'is-home' : 'is-away'],
          attrs: {
            role: 'button',
            tabindex: '0',
            'aria-label': `${isolate(friendlyName(state, {}, entityId))}: ${presence.label}`,
          },
          children: [
            el('span', {
              class: 'hd-map__portrait',
              children: [
                url
                  ? el('img', {
                      class: 'hd-map__avatar',
                      attrs: { src: url, alt: '', decoding: 'async' },
                      // A URL that stops answering degrades to the silhouette,
                      // not to the browser's broken-image glyph.
                      on: { error: (event) => event.target.replaceWith(fallbackAvatar()) },
                    })
                  : fallbackAvatar(),
              ],
            }),
            el('span', {
              class: 'hd-map__detail',
              children: [
                el('span', { class: 'hd-map__name', text: friendlyName(state, {}, entityId), attrs: { ...NAME } }),
                el('span', { class: 'hd-map__where', text: presence.label }),
              ],
            }),
          ],
          on: {
            click: open,
            keydown: (event) => {
              if (event.key !== 'Enter' && event.key !== ' ') return;
              event.preventDefault();
              open(event);
            },
          },
        });
      }),
      refs.more,
    );
    // Fresh rows; the plan the last pass measured is gone.
    root._fit?.reflow();
  },
};
