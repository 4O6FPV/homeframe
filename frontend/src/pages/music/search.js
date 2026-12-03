/**
 * Music — searching: the debounced field, the filter chips with their counts,
 * the deeper per-kind fetch, and the results (or the standing shelves) painted
 * as rows that play. Installed onto the face by `createMusicFace`.
 */

import { NAME, el } from '../../core/dom.js';
import { isolate } from '../../core/format.js';
import { openKeyboardFor } from '../../core/keyboard.js';
import {
  FILTER_KINDS, KIND_LABELS, SEARCH_DEBOUNCE_MS, SHELF_LABELS, groupingNote, subtitleFor,
} from './model.js';
import { artwork, section } from './parts.js';
import { queueOnly } from '../../core/music-access.js';
import { t } from '../../core/i18n.js';

export function installSearch(f) {
  const { ctx, state, say, allPlayers, selectedNames, field, filters, results, empty } = f;

  /* The filter chips, with counts off the last full search. Tapping the
   * active chip again is All — a filter you cannot un-pick is a trap. A
   * narrowed chip also asks the server for MORE of that kind (the `kinds`
   * param, limit 20): the full search returns eight per kind, and "Songs 18"
   * with eight rows under it would be a count the list contradicts. */
  const filteredGroups = () => {
    if (!state.kind) return state.groups;
    const only = {};
    if (state.groups[state.kind]?.length) only[state.kind] = state.groups[state.kind];
    return only;
  };

  function paintFilters() {
    filters.hidden = !state.query;
    if (filters.hidden) return;
    const extraKinds = Object.keys(state.groups)
      .filter((kind) => !FILTER_KINDS.includes(kind) && KIND_LABELS[kind] && state.groups[kind]?.length);
    filters.replaceChildren(
      ...[...FILTER_KINDS, ...extraKinds].map((kind) => {
        const count = kind ? (state.groups[kind]?.length ?? 0) : null;
        return el('button', {
          class: 'hd-filterchip',
          attrs: {
            type: 'button',
            'data-kind': kind,
            'aria-pressed': state.kind === kind ? 'true' : 'false',
          },
          children: [
            el('span', { text: kind ? KIND_LABELS[kind] : 'All' }),
            kind && count ? el('small', { text: String(count) }) : null,
          ],
          on: { click: () => pickKind(kind) },
        });
      }),
    );
  }

  function pickKind(kind) {
    state.kind = state.kind === kind ? '' : kind;
    paintFilters();
    paint(filteredGroups());
    if (state.kind && state.query) deepen(state.kind, state.query);
  }

  const deepen = async (kind, query) => {
    const run = ++state.run;
    try {
      const found = await ctx.api.musicSearch(query, { kinds: kind, limit: 20 });
      // Stale in any dimension — a newer search, a different chip, a changed
      // query — and this answer is about something no longer on screen.
      if (run !== state.run || state.kind !== kind || state.query !== query) return;
      const list = found?.results?.[kind];
      if (Array.isArray(list) && list.length > (state.groups[kind]?.length ?? 0)) {
        state.groups = { ...state.groups, [kind]: list };
        paint(filteredGroups());
        paintFilters();
      }
    } catch {
      // The shallow list is already on screen; a failed deepening changes nothing.
    }
  };

  const paint = (found, { shelf = false } = {}) => {
    // Search results replace the shelves: the next shelf read paints them again.
    if (!shelf) state.shelvesShown = null;
    const kinds = Object.keys(found).filter((kind) => KIND_LABELS[kind] && found[kind]?.length);
    empty.hidden = kinds.length > 0 || Boolean(state.query);
    if (!kinds.length) {
      results.replaceChildren();
      return;
    }
    results.replaceChildren(
      ...kinds.map((kind) =>
        section(
          shelf ? SHELF_LABELS[kind] ?? KIND_LABELS[kind] : KIND_LABELS[kind],
          el('div', {
            /* Playlists and albums are a wall of square art; songs are a list.
             *
             * "think of it as we are plugging spotify into our own system, like
             * a list of playlists or songs already etc make it easy." A playlist
             * is recognized by its cover before its name is read, and a track is
             * not — so the two shelves are shaped differently on purpose, and
             * only when they are the standing library rather than search hits.
             * A search for "bloom" wants one comparable list, not two shapes. */
            class: shelf && kind !== 'tracks'
              ? ['hd-results__list', 'hd-results__list--wall']
              : 'hd-results__list',
            children: found[kind].map((item) =>
              /* The row plays; its ⋯ opens the options. Two controls side by
               * side, never one inside the other (a button holding a button
               * is one control to a screen reader and a keyboard, WCAG 4.1.2):
               * the row is a box, its play is a button laid over the whole of
               * it (window-focus.js, runtime/css/pages/music.css .hd-result__hit),
               * and a tap anywhere on it reaches the row's own click. */
              el('div', {
                class: 'hd-result',
                attrs: { 'data-uri': item.uri },
                children: [
                  el('button', {
                    class: 'hd-result__hit',
                    // Stretched over the row, under its ⋯ by design (the crawl's overlap check knows it).
                    // A guest's screen adds rather than plays (#67): the row offers the add.
                    attrs: { type: 'button', 'aria-label': queueOnly() ? t('music.guest.addNamed', { name: isolate(item.name) }) : `Play ${isolate(item.name)}`, 'data-stretched': '' },
                  }),
                  artwork(item),
                  el('div', {
                    class: 'hd-result__text',
                    children: [
                      el('b', { text: item.name, attrs: { ...NAME } }),
                      subtitleFor(item) ? el('span', { text: subtitleFor(item) }) : null,
                    ],
                  }),
                  /* Affordance, not a second control: the whole row plays.
                   * It is also where the row answers — see `play`. */
                  el('span', { class: 'hd-result__go', text: queueOnly() ? 'Add' : 'Play' }),
                  el('button', {
                    class: 'hd-result__more',
                    attrs: { type: 'button', 'aria-label': `Options for ${isolate(item.name)}` },
                    text: '\u22ef',
                    on: { click: (event) => { event.stopPropagation(); f.openOptions(item); } },
                  }),
                ],
                on: { click: (event) => f.play(item, event.currentTarget) },
              }),
            ),
          }),
        ),
      ),
    );
  };

  const search = async (query) => {
    const run = ++state.run;
    say('Searching…');
    try {
      const found = await ctx.api.musicSearch(query);
      // A slow search that finished after a newer one started must not
      // overwrite the newer results — the whole reason for the run counter,
      // given searches here take tens of seconds and overlap easily.
      if (run !== state.run) return;
      const groups = found?.results ?? {};
      state.groups = groups;
      paint(filteredGroups());
      paintFilters();
      const any = Object.keys(groups).some((kind) => groups[kind]?.length);
      say(any ? groupingNote(selectedNames(), allPlayers().length) : `Nothing found for “${isolate(query)}”`);
    } catch (error) {
      if (run !== state.run) return;
      // The previous results stay on screen underneath: old results are more
      // useful than none, and a failed search is usually a transient one.
      say(error?.message ?? 'Could not reach Music Assistant', 'error');
    }
  };

  const schedule = () => {
    clearTimeout(state.timer);
    const query = field.value.trim();
    state.query = query;
    if (query.length < 2) {
      // One letter matches everything and costs a slow round trip to say so.
      empty.hidden = false;
      state.kind = '';
      state.groups = {};
      paintFilters();
      say(allPlayers().length ? groupingNote(selectedNames(), allPlayers().length) : '');
      return;
    }
    state.timer = setTimeout(() => search(query), SEARCH_DEBOUNCE_MS);
  };

  /* A search has the face while there is a query, or while somebody is
   * about to type one (face.js `setSearching`). */
  const searching = () => Boolean(field.value.trim()) || document.activeElement === field;
  const syncSearching = () => {
    f.clearButton.hidden = !field.value;
    f.setSearching(searching());
  };

  field.addEventListener('input', () => {
    schedule();
    syncSearching();
  });
  // A wall panel has no hardware keyboard and kiosk Chromium will not raise
  // one, so text comes from the runtime's own on-screen keyboard.
  field.addEventListener('focus', () => {
    f.setSearching(true);
    openKeyboardFor(field, { label: 'Search music' });
  });
  field.addEventListener('blur', () => syncSearching());
  f.clearButton.addEventListener('click', () => {
    field.value = '';
    schedule();
    field.blur();
    syncSearching();
  });

  Object.assign(f, { paint, search });
}
