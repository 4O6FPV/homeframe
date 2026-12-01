/**
 * People — who is actually home.
 *
 * "Someone here" is a binary sensor's answer, not a household's. A panel in a
 * kitchen is read by people who want to know *which* people, and Home
 * Assistant already has that: `person.*` entities carry a state, a picture,
 * and when it last changed.
 *
 * Avatars come from three places, in order: a photograph uploaded in the
 * builder, HA's own `entity_picture`, then initials. Ours wins because it is
 * the only one with a *focal point* — a household photo cropped to a circle
 * about its center puts somebody's shirt on the wall, and HA has nowhere to
 * record that the face is a third of the way down. Initials last, because a
 * gray silhouette for everyone tells you nothing while initials are
 * recognizable across a room.
 */

import { attachGestures } from '../core/actions.js';
import { NAME, el, resolvePicture, safeUrl, setText, wordGap } from '../core/dom.js';
import { avatarStyle, loadPeople, onPeopleLoaded, personFor } from '../core/people.js';
import { ICONS } from '../core/icons.js';
import { entityList, friendlyName, isUnavailable, firstChars, isolate } from '../core/format.js';
import { formatList, t } from '../core/i18n.js';
import { createTile, updateTile } from './base.js';

/** States that mean "in the house". Anything else is a named place or away. */
const HOME_STATES = new Set(['home']);

export function initialsFor(name) {
  const words = String(name ?? '')
    .trim()
    .split(/\s+/)
    .filter(Boolean);
  if (!words.length) return '?';
  if (words.length === 1) return firstChars(words[0], 2).toUpperCase();
  return (firstChars(words[0]) + firstChars(words[words.length - 1])).toUpperCase();
}

export function describePresence(state) {
  if (!state || isUnavailable(state)) return { label: 'Unknown', home: false, away: false };
  const value = String(state.state ?? '');
  if (HOME_STATES.has(value)) return { label: 'Home', home: true, away: false };
  if (value === 'not_home') return { label: 'Away', home: false, away: true };
  // A zone name — "Work", "School". Far more useful than "not home", so it is
  // shown as-is rather than flattened.
  // A zone is a name the house gave a place.
  return { label: isolate(value.replace(/_/g, ' ')), home: false, away: true };
}

/**
 * Who is home, as a sentence.
 *
 * The card's state line said "2 of 2 home" — a count, and a count is the one
 * thing you can work out for yourself by looking at the two rows underneath
 * it. The artifact writes a sentence instead: "Alex is home · Sam at
 * Work". That answers the question somebody actually walks over with, which is
 * *who*, and it answers it without reading the roster — which matters, because
 * the roster is the part that gets shed when the card is short.
 *
 * The out-of-house half is deliberately asymmetric. One person out is named
 * and placed, because that is the fact worth having; three people out is "3
 * out", because naming them all is a list, and a list belongs in the rows.
 *
 * @param {string[]} ids   person entity ids, in board order
 * @param {object} states  the state map
 * @param {(id: string) => string} nameOf
 */
export function whoIsHome(ids, states, nameOf) {
  if (!ids.length) return t('people.none');
  const seen = ids.map((id) => ({
    name: isolate(nameOf(id)),
    presence: describePresence(states?.[id]),
  }));
  const here = seen.filter((person) => person.presence.home);
  const out = seen.filter((person) => !person.presence.home);
  if (!here.length) return t('people.nobodyHome');

  const parts = [t('people.home', { count: here.length, names: formatList(here.map((person) => person.name)) })];
  if (out.length === 1) parts.push(t('people.awayAt', { name: out[0].name, place: out[0].presence.label }));
  else if (out.length > 1) parts.push(t('people.outCount', { count: out.length }));
  return parts.join(' · ');
}

/** "2 hours ago" — coarse on purpose; nobody needs seconds for presence. */
export function sinceText(changedAt, now = Date.now()) {
  if (!changedAt) return '';
  const then = Date.parse(changedAt);
  if (Number.isNaN(then)) return '';
  const minutes = Math.floor((now - then) / 60000);
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h`;
  return `${Math.floor(hours / 24)}d`;
}

/** What this person is called — the admin's name if there is one, else HA's.
 *
 * Shared, so the sentence on the header and the name on the row can never
 * disagree about who somebody is. */
function displayName(entityId, ctx) {
  const state = ctx.states?.[entityId] ?? null;
  return personFor(entityId)?.name || friendlyName(state, {}, entityId);
}

/** The avatar URL this person resolves to right now.
 *
 * Shared between the row build and the roster signature, so the guard in
 * `update` can never disagree with what a rebuild would actually paint. */
export function pictureFor(entityId, state) {
  const stored = personFor(entityId);
  return stored?.photo_url
    ? safeUrl(stored.photo_url)
    // Via the backend's picture proxy: HA's host-relative avatar path 404s
    // against the panel's own origin, and the circle went blank instead of
    // falling back to the initials.
    : resolvePicture(entityId, state?.attributes?.entity_picture);
}

function buildPerson(entityId, ctx) {
  const state = ctx.states?.[entityId] ?? null;
  const name = friendlyName(state, {}, entityId);
  const presence = describePresence(state);
  const stored = personFor(entityId);
  const picture = pictureFor(entityId, state);

  const initialsAvatar = () =>
    // Drawn by the stylesheet (data-initials), not written: a face, not part
    // of the button's name, so what a screen reader says matches the label.
    el('div', { class: 'hd-people__avatar hd-people__avatar--initials',
                attrs: { 'data-initials': initialsFor(name), 'aria-hidden': 'true' } });
  const avatar = picture
    ? el('img', {
        class: 'hd-people__avatar',
        attrs: { alt: '', decoding: 'async', src: picture },
        // A URL that stops answering degrades to the initials, not to the
        // browser's broken-image face.
        on: { error: (event) => event.target.replaceWith(initialsAvatar()) },
      })
    : initialsAvatar();
  // Framing is per-person and lives with the photograph, so it only applies to
  // ours — an `entity_picture` from HA is already whatever shape HA made it.
  if (picture && stored?.photo_url) Object.assign(avatar.style, avatarStyle(stored));

  const where = el('div', {
    class: 'hd-people__where',
    text: [presence.label, sinceText(state?.last_changed)]
      .filter(Boolean)
      .join(' · '),
  });
  /* A real button now, not a labeled div. The D grammar's rule for
   * read-only things: a person cannot be toggled, so the tap goes to their
   * own screen — where, since when, the history — the same place a door
   * chip's hold goes. Tap and hold both land there; a report has no second
   * verb to save the hold for. Pattern shared with the map's person rows. */
  const open = () => {
    const live = row._live?.() ?? ctx;
    live.openMoreInfo?.(entityId, { config: { name: displayName(entityId, ctx) } });
  };
  const row = el('button', {
    class: ['hd-people__person', presence.home ? 'is-home' : 'is-away'],
    attrs: { type: 'button', 'aria-label': `${isolate(name)} — ${[presence.label, sinceText(state?.last_changed)].filter(Boolean).join(' · ')}` },
    children: [
      el('div', { class: 'hd-people__portrait', children: [avatar] }),
      el('div', {
        class: 'hd-people__detail',
        children: [
          el('div', { class: 'hd-people__name', text: displayName(entityId, ctx), attrs: { ...NAME } }),
          wordGap(),
          where,
        ],
      }),
    ],
  });
  attachGestures(row, { onTap: open, onHold: open });
  // The one line that moves without the roster changing — the relative "5m"
  // — so `update` can keep it ticking in place when the signature matches.
  row.__where = where;
  return row;
}

export default {
  type: 'people',
  displayName: 'People',
  category: 'system',
  defaultSize: { w: 6, h: 4 },
  minSize: { w: 3, h: 2 },

  configSchema: [
    { key: 'entity_ids', type: 'entity-list', label: 'People', required: true },
    { key: 'name', type: 'text', label: 'Title', default: 'Family' },
    { key: 'home_only', type: 'boolean', label: 'Only show people who are home',
      default: false },
  ],

  render(ctx) {
    const list = el('div', { class: 'hd-people' });
    // Fetched, not awaited. The tile draws initials immediately and swaps in
    // faces when they land — a dashboard that waits on a decoration is a
    // dashboard that is blank for a second on every boot.
    loadPeople();
    const { root, refs } = createTile(ctx, {
      extraClass: 'hd-tile--people',
      body: list,
      // A people tile is backed by several entities, so entity-icon resolution
      // has nothing to resolve and falls through to the unknown glyph.
      icon: ICONS.person,
      domain: 'person',
    });
    /* No ladder, and no counter (D16/D19).
     *
     * The roster used to shrink its portraits, then collapse to a one-row
     * avatar band, then drop people from the bottom into "+N more people".
     * All three were the card answering a question about ITS OWN HEIGHT,
     * which the band changes: a household got shorter when a speaker
     * started. An item count is a property of the data, so the list scrolls
     * instead — and `installFit` exempts a region that scrolls, so nobody
     * is shed either. What does not fit on a tall card is not dropped: the
     * stylesheet promotes the roster to a grid of portraits, which is the
     * card the complaint asked for ("cant see pictures of who is home").
     */
    /* Nothing for the ladder to take, said by the widget and not only by the
     * sheet.
     *
     * `installFit` exempts a region whose computed overflow scrolls, which is
     * what `.hd-people`'s `overflow: hidden auto` buys — but that is a fact
     * about a stylesheet, read at fit time, and a single rung rule that
     * clipped the list turned the exemption off without anybody noticing: the
     * band at `[data-rung='strip']` set `overflow: hidden`, the pass measured
     * a 46px band in a 37px box, found no rung between `tight` and the end of
     * the ladder, and hid the body. The phone's House board showed a People
     * card reading "Home" and nothing else.
     *
     * An empty `regions` says the thing that is actually true and cannot be
     * switched off from a stylesheet: this card's list is a scroller, so its
     * height is never the reason to give something up. The root is still
     * measured — a header that genuinely cannot fit is still the pass's
     * business — but the roster is no longer evidence against itself. */
    root._fitPlan = () => ({ regions: [], steps: [] });
    /* The short count line. It rides the one-row band the stylesheet draws
     * at the `strip` rung on a held board, where the header's own sentence
     * has no room; everywhere else it is `display: none`. A node, not a
     * measurement: which face the card wears is the rung's decision now. */
    const count = el('div', { class: 'hd-people__count' });
    list.append(count);

    root._refs = { ...refs, list, count };
    this.update(root, ctx);
    // `_destroy` on the element, not a widget method: that is the hook the
    // renderer calls when a tile leaves the page, and a subscription that
    // outlives its tile re-renders a detached node on every page change.
    root._destroy = onPeopleLoaded(() => {
      if (root.isConnected) this.update(root, root._ctx ?? ctx);
    });
    return root;
  },

  update(root, ctx) {
    const refs = root._refs;
    if (!refs) return;
    updateTile(root, refs, ctx);

    const entityIds = entityList(ctx.config);
    const people = entityIds.filter((id) => typeof id === 'string' && id.includes('.'));
    const homeOnly = ctx.config?.home_only === true;

    const shown = homeOnly
      ? people.filter((id) => describePresence(ctx.states?.[id]).home)
      : people;

    /* What a rebuild would show, as a string. Person entities tick on every
     * GPS/battery attribute report, and replacing the roster each time minted
     * a fresh <img> per person — painted avatars torn down and re-decoded
     * several times an hour, blank for a frame while each (cached, async)
     * load landed. The same guard every comparable roster carries
     * (entity-group.js, status.js, the camera strip). Membership under
     * `home_only` is covered by the shown ids themselves. */
    const signature = shown
      .map((id) => {
        const state = ctx.states?.[id] ?? null;
        const presence = describePresence(state);
        return `${id}:${presence.home}:${presence.label}:${displayName(id, ctx)}:${
          pictureFor(id, state) ?? ''}`;
      })
      .join('|');
    if (signature !== refs.rosterSignature) {
      refs.rosterSignature = signature;
      refs.list.replaceChildren(
        ...shown.map((id) => {
          const row = buildPerson(id, ctx);
          // Read at press time, so a chip built before a reconnect still
          // opens against the live context.
          row._live = () => root._ctx ?? ctx;
          return row;
        }),
        refs.count,
      );
      // Fresh rows; the plan the last pass measured is gone.
      root._fit?.reflow();
    } else {
      // Same faces, same places — but the "since" text is relative ('5m',
      // '2h') and must keep ticking, so the rows refresh in place rather
      // than freezing with the rebuild they no longer get.
      const rows = refs.list.querySelectorAll('.hd-people__person');
      shown.forEach((id, index) => {
        const row = rows[index];
        if (!row?.__where) return;
        const state = ctx.states?.[id] ?? null;
        const presence = describePresence(state);
        setText(
          row.__where,
          [presence.label, sinceText(state?.last_changed)].filter(Boolean).join(' · '),
        );
        row.setAttribute('aria-label',
          `${isolate(friendlyName(state, {}, id))} — ${[presence.label, sinceText(state?.last_changed)].filter(Boolean).join(' · ')}`);
      });
    }

    const homeCount = people.filter((id) => describePresence(ctx.states?.[id]).home).length;
    setText(refs.nameNode, ctx.config?.name ?? 'Family');
    setText(
      refs.valueNode,
      whoIsHome(people, ctx.states, (id) => displayName(id, ctx)),
    );
    /* The count survives as the *short* form, for a card too narrow to hold the
     * sentence. The artifact does the same thing (`_val.dataset.short`): the
     * shorter line a one-row card can still say in full, rather than the
     * sentence with its end cut off. */
    refs.valueNode.dataset.short = people.length
      ? `${homeCount} of ${people.length} home`
      : 'No people configured';
    // The band line carries the same short form the header hides in that mode.
    setText(refs.count, refs.valueNode.dataset.short);
    root.classList.toggle('is-on', homeCount > 0);
  },
};
