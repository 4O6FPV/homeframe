/**
 * YouTube on the Watch page (#265): a link or a search, the recent row, and
 * which screen it plays on. A part of the media center (media-center.js),
 * fetched only once the server says the household's "YouTube on wall
 * screens" is on (backend api/youtube.py), with its own styles and words.
 *
 * A video plays in YouTube's own embedded player on a screen that may play
 * video itself and allows YouTube (pages/wall-watch/player.js); this part
 * only says which video and where. It loads nothing from YouTube itself: a
 * search result's small picture (`thumbnail`, one of YouTube's and nothing
 * else) comes through this server (backend api/youtube.py `picture`, #240),
 * only as its row nears the view:
 *
 * - **A link or an id** typed or pasted into the field plays at once.
 * - **Words** are a search where the household's own YouTube API key is set
 *   in the admin (the server asks YouTube; the key never reaches a page).
 *   Results are YouTube's words and pictures as they came, and say so.
 * - **Where**: this screen where it may, else (a phone, a Pi) the screens
 *   that may; with more than one, the card's "play on" sheet asks.
 * - **Recently played** in the house, with Clear.
 */

import sheetUrl from './media-youtube.css?url';
import { withBase } from '../core/base.js';
import { el, icon as iconEl } from '../core/dom.js';
import { loadCatalogs, registerCatalog, registerCatalogLoaders, t } from '../core/i18n.js';
import { ICONS } from '../core/icons.js';
import { lazySheet } from '../core/lazy.js';
import words from '../i18n/en/youtube.json';

registerCatalog('en', words);
registerCatalogLoaders(import.meta.glob(['../i18n/*/youtube.json', '!../i18n/en/**'], { import: 'default' }));

export const styles = () => Promise.all([lazySheet(sheetUrl), loadCatalogs()]);

const VIDEO_ID = /^[A-Za-z0-9_-]{11}$/;
const LINK = /(^|[/.])(youtube\.com|youtube-nocookie\.com|youtu\.be)\//i;

/** Whether what was typed names one video: a YouTube link, or (`ids`) a bare id. */
export function isVideo(text, { ids = true } = {}) {
  const typed = String(text ?? '').trim();
  if (!typed || /\s/.test(typed)) return false;
  return LINK.test(typed) || (ids && VIDEO_ID.test(typed));
}

/** One of YouTube's pictures of a video (the server's own check is media/youtube.py `picture_url`). */
const PICTURE = /^https:\/\/i[0-9]?\.ytimg\.com\/vi(_webp)?\/[A-Za-z0-9_-]{11}\/[A-Za-z0-9_]{1,40}\.(jpg|webp)$/;

/**
 * A search result's picture, through this server, or null where it has none
 * this page will load.
 * It is beside the title that names the video, so it says nothing of its own
 * to a screen reader. Lazy: a row below the fold fetches nothing until it is
 * scrolled near. The size is said ahead so the row does not jump when the
 * picture arrives; one that fails to load leaves the row as words alone.
 */
export function thumbnail(url) {
  if (typeof url !== 'string' || !PICTURE.test(url)) return null;
  const picture = el('img', {
    class: 'hd-yt__thumb',
    attrs: { src: withBase(`/api/media/youtube/picture?url=${encodeURIComponent(url)}`), alt: '', loading: 'lazy', decoding: 'async', referrerpolicy: 'no-referrer', width: '160', height: '90' },
  });
  picture.addEventListener('error', () => picture.remove(), { once: true });
  return picture;
}

const FAILED = {
  not_youtube: 'youtube.notAVideo',
  youtube_off: 'youtube.screenOff',
  off: 'youtube.screenOff',
  not_capable: 'youtube.screenOff',
  youtube_feature_off: 'youtube.off',
  offline: 'youtube.screenOffline',
  not_permitted: 'youtube.notNow',
  quota: 'youtube.searchQuota',
  bad_key: 'youtube.searchKey',
  no_key: 'youtube.searchNoKey',
  unreachable: 'youtube.searchUnreachable',
};

/**
 * @param {object} deps
 *   `status`: the server's answer (`{ on, search, screens, recent, here }`);
 *   `api()`: the live api; `here()`: whether this screen plays YouTube itself;
 *   `ask(heading, choices)`: the card's "play on" sheet.
 * @returns {HTMLElement} the section, with `_refs` for tests
 */
export function createYoutubePart({ status, api, here, ask }) {
  let screens = Array.isArray(status?.screens) ? status.screens : [];
  let canSearch = Boolean(status?.search);
  let busy = false;

  const input = el('input', {
    class: ['hd-input', 'hd-yt__input'],
    attrs: { type: 'search', autocomplete: 'off', 'aria-label': t('youtube.field'), dir: 'auto' },
  });
  const go = el('button', { class: 'hd-yt__go', attrs: { type: 'submit' } });
  const said = el('div', { class: 'hd-yt__said', attrs: { role: 'status' } });
  const results = el('div', { class: 'hd-yt__list' });
  const resultsHost = el('div', {
    class: 'hd-yt__group',
    attrs: { hidden: '' },
    children: [el('div', { class: 'hd-yt__sub', text: t('youtube.results') }), results],
  });
  const recent = el('div', { class: 'hd-yt__list' });
  const clear = el('button', { class: 'hd-yt__clear', attrs: { type: 'button' }, text: t('youtube.clear') });
  const recentHost = el('div', {
    class: 'hd-yt__group',
    attrs: { hidden: '' },
    children: [el('div', { class: 'hd-yt__sub', children: [el('span', { text: t('youtube.recent') }), clear] }), recent],
  });
  const form = el('form', {
    class: 'hd-yt__form',
    children: [el('span', { class: 'hd-yt__icon', children: [iconEl(ICONS.play, { size: 20 })] }), input, go],
  });
  const root = el('section', {
    class: 'hd-yt',
    children: [el('div', { class: 'hd-yt__name', text: t('youtube.label') }), form, said, resultsHost, recentHost],
  });
  // The card under this part is a tile: a press here is not a press on it.
  for (const name of ['pointerdown', 'click']) root.addEventListener(name, (event) => event.stopPropagation());

  const say = (text = '', tone = '') => {
    said.textContent = text;
    if (tone) said.dataset.tone = tone;
    else delete said.dataset.tone;
  };
  const failed = (error) => say(FAILED[error?.code] ? t(FAILED[error.code]) : (error?.message ?? t('youtube.failed')), 'error');

  /** Everywhere a video can play, this screen first. */
  const places = () => [
    ...(here() ? [{ id: null, name: t('watch.here') }] : []),
    ...screens.filter((screen) => !(screen.here && here())),
  ];

  function paintField() {
    input.placeholder = t(canSearch ? 'youtube.placeholderSearch' : 'youtube.placeholder');
    go.textContent = t(canSearch ? 'youtube.go' : 'youtube.play');
    if (!places().length) say(t('youtube.noScreen'));
  }

  async function send(video, place) {
    if (busy) return;
    busy = true;
    say(t('youtube.sending'));
    try {
      await api().youtubePlay({
        url: video.url ?? video.video_id,
        screen: place.id,
        title: video.title ?? '',
        channel: video.channel ?? '',
        live: Boolean(video.live),
      });
      say(place.id ? t('youtube.sent', { name: place.name }) : '');
      input.value = '';
      refresh();
    } catch (error) {
      failed(error);
    } finally {
      busy = false;
    }
  }

  /** Play a video: at once with one place, else the card's sheet asks where. */
  function play(video) {
    const now = places();
    if (!now.length) { say(t('youtube.noScreen'), 'error'); return; }
    if (now.length === 1) { send(video, now[0]); return; }
    ask(t('youtube.where'), now.map((place) => ({ name: place.name, run: () => send(video, place) })));
  }

  function row(video) {
    const line = el('button', {
      class: 'hd-yt__row',
      attrs: { type: 'button', dir: 'auto' },
      children: [
        thumbnail(video.thumbnail),
        el('span', {
          class: 'hd-yt__words',
          children: [
            el('span', { class: 'hd-yt__title', text: video.title || t('youtube.untitled') }),
            video.live ? el('span', { class: 'hd-yt__live', text: t('youtube.live') }) : null,
            video.channel ? el('span', { class: 'hd-yt__channel', text: video.channel }) : null,
          ],
        }),
      ],
    });
    line.addEventListener('click', () => play(video));
    return line;
  }

  function paintRecent(rows) {
    const list = Array.isArray(rows) ? rows : [];
    recent.replaceChildren(...list.map(row));
    recentHost.hidden = !list.length;
  }

  async function search(query) {
    say(t('youtube.searching'));
    try {
      const found = (await api().youtubeSearch(query))?.results ?? [];
      results.replaceChildren(...found.map(row));
      resultsHost.hidden = !found.length;
      say(found.length ? '' : t('youtube.nothing'));
    } catch (error) {
      resultsHost.hidden = true;
      failed(error);
    }
  }

  form.addEventListener('submit', (event) => {
    event.preventDefault();
    const typed = input.value.trim();
    if (!typed) return;
    // With search, a bare word of eleven letters is a search, not an id.
    if (isVideo(typed, { ids: !canSearch })) play({ url: typed });
    else if (canSearch) search(typed);
    else say(t('youtube.linkOnly'), 'error');
  });

  clear.addEventListener('click', async () => {
    try {
      await api().youtubeClearRecent();
      paintRecent([]);
    } catch (error) {
      failed(error);
    }
  });

  /** Read the row and the screens again (something was played, or the page came back). */
  async function refresh() {
    try {
      const now = await api().youtubeStatus();
      if (!now?.on) { root.hidden = true; return; }
      root.hidden = false;
      screens = Array.isArray(now.screens) ? now.screens : [];
      canSearch = Boolean(now.search);
      paintField();
      paintRecent(now.recent);
    } catch { /* the row stays as it was */ }
  }

  paintField();
  paintRecent(status?.recent);
  root._refs = { input, form, go, said, results, resultsHost, recent, recentHost, clear, refresh, play };
  return root;
}
