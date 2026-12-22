/**
 * Music mode — finding something: search (songs, albums, artists,
 * playlists) and the house's playlists (browse, open, play, create, add and
 * remove tracks). Everything found goes into the session's queue through the
 * controller: play now, play next, add to queue — and a track can be added
 * to a playlist.
 *
 * A result's verbs stand in a bar under the row the ⋯ was pressed on, never a
 * popover over the rows (the music face's rule, DESIGN-LANGUAGE.md §Media).
 */

import { NAME, el } from '../../core/dom.js';
import { isolate } from '../../core/format.js';
import { searchBox } from '../../core/searchbox.js';
import { createVoiceSearch } from '../../core/voice-search.js';
import { clock } from '../../core/music-mode.js';
import { KIND_LABELS, SEARCH_DEBOUNCE_MS, subtitleFor } from '../music/model.js';
import { iconButton, row as listRow, textButton } from './parts.js';
import { t } from '../../core/i18n.js';

export const SEARCH_KINDS = ['', 'tracks', 'albums', 'artists', 'playlists'];
/** YouTube Music's own filter, offered where Music Assistant has it (backend music/youtube_music.py). */
export const YOUTUBE = 'youtube';

/** Whether the field holds a YouTube or YouTube Music link (a share's words with one in them too). */
export function hasYoutubeLink(text) {
  return /(^|[/.\s])(youtube\.com|youtube-nocookie\.com|youtu\.be)\//i.test(String(text ?? ''));
}

/** Playlists, loaded once per screen and shared by the pane and the chooser. */
function createPlaylistStore(api) {
  let promise = null;
  return {
    load(force = false) {
      if (!promise || force) {
        promise = Promise.resolve(api.musicPlaylists?.())
          .then((body) => (Array.isArray(body) ? body : body?.playlists ?? []))
          .catch((error) => {
            promise = null;
            throw error;
          });
      }
      return promise;
    },
  };
}

/** An item's display name — search results say `name`, queue items `title`. */
const nameOf = (item) => item?.name ?? item?.title ?? '';
/** A text button whose words are only a name (a playlist). */
const nameButton = (button) => { button.dir = 'auto'; return button; };

/**
 * A result row: the whole row plays it now; ⋯ opens the bar of verbs under it.
 * `extra` adds verbs (a playlist's own "Remove from playlist").
 */
function resultRow(item, { controller, chooser, extra = [], guest = null }) {
  if (guest) return guestRow(item, { controller, guest });
  const title = nameOf(item);
  const sub = item.kind ? subtitleFor(item) : [isolate(item.artist), item.duration ? clock(item.duration) : ''].filter(Boolean).join(' · ');
  const bar = el('div', { class: 'hd-mm__verbs', attrs: { role: 'group', 'aria-label': `Options for ${isolate(title)}` } });
  bar.hidden = true;
  const isTrack = !item.kind || item.kind === 'track';
  const fillBar = () => {
    bar.replaceChildren(
      textButton('Play now', () => controller.play(item, 'play'), 'is-primary'),
      textButton('Play next', () => controller.play(item, 'next')),
      textButton('Add to queue', () => controller.play(item, 'add')),
      isTrack && item.uri ? textButton('Add to playlist', () => chooser.open(item, bar)) : null,
      ...extra.map(([label, fn]) => textButton(label, fn)),
    );
  };
  const more = iconButton('dotsVertical', `More for ${isolate(title)}`, () => {
    const opening = bar.hidden;
    // One bar open at a time in a list: the others close.
    for (const other of row.parentElement?.querySelectorAll?.('.hd-mm__verbs') ?? []) other.hidden = true;
    for (const other of row.parentElement?.querySelectorAll?.('[aria-expanded="true"]') ?? []) other.setAttribute('aria-expanded', 'false');
    if (opening) fillBar();
    bar.hidden = !opening;
    more.setAttribute('aria-expanded', String(opening));
  });
  more.setAttribute('aria-expanded', 'false');
  const row = listRow({
    title,
    sub,
    image: item.image,
    round: item.kind === 'artist',
    label: `Play ${isolate(title)} now`,
    onOpen: () => controller.play(item, 'play'),
    acts: [more],
    after: bar,
  });
  return row;
}

/**
 * A guest's result ("queue only", #67): the row opens its verbs, never plays
 * it now. "Add to queue" (and "Play next" where the screen allows it), then
 * the answer in the row's own bar: "Added · 3rd in line", or why not.
 */
function guestRow(item, { controller, guest }) {
  const title = nameOf(item);
  const sub = item.kind ? subtitleFor(item) : [isolate(item.artist), item.duration ? clock(item.duration) : ''].filter(Boolean).join(' · ');
  const bar = el('div', { class: 'hd-mm__verbs', attrs: { role: 'group', 'aria-label': t('music.guest.options', { name: isolate(title) }) } });
  bar.hidden = true;
  const status = el('span', { class: 'hd-mm__status', attrs: { role: 'status' } });
  let busy = false;
  const add = async (enqueue) => {
    if (busy) return;
    busy = true;
    status.textContent = t('music.guest.adding');
    delete status.dataset.tone;
    bar.replaceChildren(status);
    const answer = await controller.add(item, enqueue);
    busy = false;
    status.textContent = answer.words;
    status.dataset.tone = answer.ok ? 'ok' : 'error';
  };
  const fillBar = () => {
    bar.replaceChildren(...[
      textButton(t('music.guest.addToQueue'), () => add('add'), 'is-primary'),
      guest.playNext ? textButton(t('music.guest.playNext'), () => add('next')) : null,
    ].filter(Boolean));
  };
  const toggle = () => {
    const opening = bar.hidden;
    for (const other of row.parentElement?.querySelectorAll?.('.hd-mm__verbs') ?? []) other.hidden = true;
    for (const other of row.parentElement?.querySelectorAll?.('[aria-expanded="true"]') ?? []) other.setAttribute('aria-expanded', 'false');
    if (opening && !busy) fillBar();
    bar.hidden = !opening;
    more.setAttribute('aria-expanded', String(opening));
  };
  const more = iconButton('dotsVertical', t('music.guest.more', { name: isolate(title) }), toggle);
  more.setAttribute('aria-expanded', 'false');
  const row = listRow({
    title,
    sub,
    image: item.image,
    label: t('music.guest.addNamed', { name: isolate(title) }),
    onOpen: toggle,
    acts: [more],
    after: bar,
  });
  return row;
}

/** "Add to playlist": the house's playlists as buttons, and a new one by name. */
function createChooser({ api, playlists, notify }) {
  return {
    async open(item, bar) {
      const field = el('input', {
        class: 'hd-mm__input',
        attrs: { type: 'text', placeholder: 'New playlist', 'aria-label': 'New playlist name', enterkeyhint: 'done' },
      });
      const add = async (playlist) => {
        bar.replaceChildren(el('span', { class: 'hd-mm__status', text: `Adding to ${isolate(playlist.name)}…` }));
        try {
          await api.musicPlaylistAdd(playlist.id, [item.uri]);
          bar.replaceChildren(el('span', { class: 'hd-mm__status', dataset: { tone: 'ok' }, text: `Added to ${isolate(playlist.name)}` }));
        } catch (error) {
          bar.replaceChildren(el('span', { class: 'hd-mm__status', dataset: { tone: 'error' }, text: error?.message || 'Could not add that' }));
        }
      };
      const create = async () => {
        const name = field.value.trim();
        if (!name) return field.focus();
        try {
          const made = await api.musicPlaylistCreate(name);
          const playlist = made?.playlist ?? made;
          playlists.load(true).catch(() => {});
          if (playlist?.id !== undefined) await add({ id: playlist.id, name });
        } catch (error) {
          notify(error?.message || 'Could not make that playlist', 'error');
        }
      };
      field.addEventListener('keydown', (event) => {
        if (event.key === 'Enter') create();
      });
      bar.replaceChildren(el('span', { class: 'hd-mm__status', text: 'Loading playlists…' }));
      let list = [];
      try {
        list = (await playlists.load()).filter((playlist) => playlist.editable !== false);
      } catch {
        // Offered without them: a new playlist still works.
      }
      bar.replaceChildren(
        ...list.map((playlist) => nameButton(textButton(playlist.name, () => add(playlist)))),
        el('span', { class: 'hd-mm__newlist', children: [field, textButton('Create', create, 'is-primary')] }),
      );
    },
  };
}

export function createSearch({ api, controller, chooser, guest = null }) {
  const { row: searchRow, field, note } = searchBox({
    placeholder: guest ? t('music.guest.search') : 'Search songs, albums, artists, playlists',
    label: 'Search music',
  });
  const kinds = el('div', { class: 'hd-mm__kinds', attrs: { role: 'group', 'aria-label': 'Narrow the results' } });
  const results = el('div', { class: 'hd-mm__results' });
  // A guest adds songs one at a time (#67): songs are all it is shown.
  let kind = guest ? 'tracks' : '';
  let groups = {};
  // YouTube Music through Music Assistant: its filter, and a pasted link's row.
  let youtube = false;
  let linked = null;
  let timer = 0;
  let run = 0;
  // The mic (core/voice-search.js): the words go in the field and search now.
  const voice = createVoiceSearch({
    api,
    field,
    note,
    onText: (text) => {
      clearTimeout(timer);
      search(text);
    },
  });
  searchRow.append(voice.button);
  const root = el('div', { class: 'hd-mm__search', children: [searchRow, voice.rooms, kinds, note, results] });

  kinds.hidden = Boolean(guest);
  const paintKinds = () => {
    if (guest) return;
    const offered = youtube ? [...SEARCH_KINDS, YOUTUBE] : SEARCH_KINDS;
    kinds.replaceChildren(...offered.map((k) => el('button', {
      class: 'hd-mm__kind',
      attrs: { type: 'button', 'aria-pressed': String(k === kind) },
      text: k === YOUTUBE ? t('music.youtube.kind') : k ? KIND_LABELS[k] : 'All',
      on: {
        click: () => {
          const was = kind;
          kind = k;
          paintKinds();
          // YouTube is a search of its own; leaving it, the house's search again.
          if ((was === YOUTUBE) !== (k === YOUTUBE) && field.value.trim()) search(field.value.trim());
          else paintResults();
        },
      },
    })));
  };
  Promise.resolve(api.musicYoutube?.()).then((body) => {
    youtube = Boolean(body?.available);
    if (youtube) paintKinds();
  }).catch(() => {});

  const paintResults = () => {
    const narrowed = kind === YOUTUBE ? '' : kind;
    const shown = SEARCH_KINDS.filter(Boolean).filter((k) => (!narrowed || k === narrowed) && groups[k]?.length);
    const link = linked ? [el('section', {
      class: 'hd-mm__group',
      children: [
        el('h4', { class: 'hd-mm__label', text: t('music.youtube.fromLink') }),
        el('ul', { class: 'hd-mm__list', children: [resultRow(linked, { controller, chooser, guest })] }),
      ],
    })] : [];
    results.replaceChildren(...link, ...shown.map((k) => el('section', {
      class: 'hd-mm__group',
      children: [
        el('h4', { class: 'hd-mm__label', text: KIND_LABELS[k] }),
        el('ul', {
          class: 'hd-mm__list',
          children: groups[k].slice(0, narrowed ? 30 : 6).map((item) => resultRow(item, { controller, chooser, guest })),
        }),
      ],
    })));
  };

  const search = async (query) => {
    run += 1;
    const mine = run;
    linked = null;
    if (!query) {
      groups = {};
      note.textContent = '';
      paintResults();
      return;
    }
    // A pasted YouTube or YouTube Music link: the one thing it names, to play here.
    if (hasYoutubeLink(query)) {
      groups = {};
      note.textContent = t('music.youtube.looking');
      try {
        const found = await api.musicYoutubeLink(query);
        if (mine !== run) return;
        linked = found?.item ? { ...found.item, name: found.item.name || t('music.youtube.untitled') } : null;
        note.textContent = linked ? '' : t('music.youtube.notALink');
      } catch (error) {
        if (mine !== run) return;
        note.textContent = error?.code === 'no_youtube_music' ? t('music.youtube.none')
          : error?.code === 'not_youtube' ? t('music.youtube.notALink') : (error?.message || t('music.youtube.failed'));
      }
      paintResults();
      return;
    }
    note.textContent = 'Searching…';
    try {
      const found = kind === YOUTUBE ? await api.musicYoutubeSearch(query) : await api.musicSearch(query, { limit: 12 });
      if (mine !== run) return;
      groups = found?.results ?? {};
      const any = SEARCH_KINDS.some((k) => k && (!guest || k === kind) && groups[k]?.length);
      note.textContent = any ? '' : `Nothing found for “${isolate(query)}”`;
      paintResults();
    } catch (error) {
      if (mine !== run) return;
      note.textContent = error?.message || 'Search is not answering';
    }
  };

  field.addEventListener('input', () => {
    clearTimeout(timer);
    timer = setTimeout(() => search(field.value.trim()), SEARCH_DEBOUNCE_MS);
  });
  field.addEventListener('keydown', (event) => {
    if (event.key === 'Enter') {
      clearTimeout(timer);
      search(field.value.trim());
    }
    // Escape empties the field first; only an empty one lets it close the
    // screen (detail/screen.js), so a typo never throws music mode away.
    if (event.key === 'Escape' && field.value) {
      event.preventDefault();
      event.stopPropagation();
      field.value = '';
      clearTimeout(timer);
      search('');
    }
  });
  paintKinds();

  return {
    root,
    /* Opening the tab takes the caret only where that raises no keyboard over
     * the screen: a mouse or a remote's keyboard. A finger taps the field
     * when it wants to type — the kitchen's keyboard stood over the results
     * every time the tab was opened to look at them. */
    focus: () => {
      if (field.value) return;
      let fine = false;
      try {
        fine = Boolean(globalThis.matchMedia?.('(pointer: fine)')?.matches);
      } catch {
        fine = false;
      }
      if (fine) field.focus({ preventScroll: true });
    },
    destroy: () => { voice.destroy(); clearTimeout(timer); run += 1; },
    _search: search,
    _field: field,
  };
}

export function createPlaylists({ api, controller, notify, playlists, chooser }) {
  const list = el('ul', { class: 'hd-mm__list' });
  const status = el('p', { class: 'hd-mm__status' });
  const field = el('input', {
    class: 'hd-mm__input',
    attrs: { type: 'text', placeholder: 'New playlist', 'aria-label': 'New playlist name', enterkeyhint: 'done' },
  });
  const create = async () => {
    const name = field.value.trim();
    if (!name) return field.focus();
    status.textContent = `Making ${isolate(name)}…`;
    try {
      await api.musicPlaylistCreate(name);
      field.value = '';
      status.textContent = '';
      await showList(true);
    } catch (error) {
      status.textContent = error?.message || 'Could not make that playlist';
      status.dataset.tone = 'error';
    }
  };
  field.addEventListener('keydown', (event) => { if (event.key === 'Enter') create(); });
  const make = el('div', { class: 'hd-mm__newlist', children: [field, textButton('Create', create, 'is-primary')] });
  const head = el('div', { class: 'hd-mm__plhead' });
  const root = el('div', { class: 'hd-mm__playlists', children: [head, status, list] });

  async function showList(force = false) {
    head.replaceChildren(make);
    status.textContent = 'Loading playlists…';
    delete status.dataset.tone;
    list.replaceChildren();
    try {
      const all = await playlists.load(force);
      status.textContent = all.length ? '' : 'No playlists yet. Make one above.';
      list.replaceChildren(...all.map((playlist) => {
        const count = Number(playlist.track_count ?? playlist.tracks);
        return listRow({
          title: playlist.name,
          sub: Number.isFinite(count) ? `${count} ${count === 1 ? 'track' : 'tracks'}` : '',
          image: playlist.image,
          label: `Open ${isolate(playlist.name)}`,
          onOpen: () => openPlaylist(playlist),
          acts: [iconButton('play', `Play ${isolate(playlist.name)}`, () => controller.play({ ...playlist, kind: 'playlist' }, 'play'))],
        });
      }));
    } catch (error) {
      status.textContent = error?.message || 'Playlists are not answering';
      status.dataset.tone = 'error';
    }
  }

  async function openPlaylist(playlist) {
    const back = textButton('← Playlists', () => showList());
    const asItem = { ...playlist, kind: 'playlist' };
    head.replaceChildren(
      back,
      el('h4', { class: 'hd-mm__plname', text: playlist.name, attrs: { ...NAME } }),
      el('span', {
        class: 'hd-mm__placts',
        children: [
          textButton('Play', () => controller.play(asItem, 'play'), 'is-primary'),
          textButton('Add to queue', () => controller.play(asItem, 'add')),
        ],
      }),
    );
    status.textContent = 'Loading tracks…';
    delete status.dataset.tone;
    list.replaceChildren();
    let tracks = [];
    const paint = () => {
      status.textContent = tracks.length ? '' : 'This playlist is empty.';
      list.replaceChildren(...tracks.map((track, i) => resultRow(
        { ...track, kind: 'track', name: nameOf(track) },
        {
          controller,
          chooser,
          extra: playlist.editable === false ? [] : [['Remove from playlist', () => removeAt(i)]],
        },
      )));
    };
    /* Optimistic, like every other tap: the row goes at once and comes back
     * if the server says no. */
    const removeAt = async (i) => {
      const before = tracks;
      const position = Number.isInteger(tracks[i]?.position) ? tracks[i].position : i;
      tracks = tracks.filter((_, j) => j !== i);
      paint();
      try {
        await api.musicPlaylistRemove(playlist.id, [position]);
      } catch (error) {
        tracks = before;
        paint();
        notify(error?.message || 'Could not remove that', 'error');
      }
    };
    try {
      const body = await api.musicPlaylistTracks(playlist.id);
      tracks = Array.isArray(body) ? body : body?.tracks ?? body?.items ?? [];
      paint();
    } catch (error) {
      status.textContent = error?.message || 'Could not open that playlist';
      status.dataset.tone = 'error';
    }
  }

  let shown = false;
  return {
    root,
    show() {
      if (!shown) {
        shown = true;
        showList();
      }
    },
  };
}

/** `guest`: a "queue only" screen (#67), `{ playNext }`: search adds songs, and no playlists. */
export function createFinders({ api, controller, notify, guest = null }) {
  const playlists = createPlaylistStore(api);
  const chooser = createChooser({ api, playlists, notify });
  return {
    search: createSearch({ api, controller, chooser, guest }),
    playlists: guest ? null : createPlaylists({ api, controller, notify, playlists, chooser }),
  };
}
