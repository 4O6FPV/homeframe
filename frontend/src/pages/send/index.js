/**
 * "Send to a screen" (`/send`, backend api/send.py): a phone's browser, no
 * app, sends a YouTube video or playlist to a wall screen, or a song, album or
 * playlist to the house's speakers.
 *
 * - **What**: a link pasted, or shared from another app (Android's share sheet
 *   opens this page with it: the page's own manifest, backend
 *   pages/send-manifest.json), or words to search for: YouTube's videos and
 *   playlists where the household's key is set, YouTube Music's songs,
 *   albums and playlists where Music Assistant has it.
 * - **Where**: the screens that play YouTube (`/api/media/youtube`), and the
 *   speakers: into the music that is playing (play now, next, or at the end of
 *   the queue), or starting it in one room.
 *
 * Everything goes through the routes the screens use, so the server holds a
 * Kid's hours, a guest's "queue only" and a profile with no watching exactly
 * as there; a refusal is said in its own words.
 */

import { el } from '../../core/dom.js';
import { coverAt } from '../../core/music-mode.js';
import { deviceLocales, loadCatalogs, registerCatalog, registerCatalogLoaders, resolveLocale, setLocale, t } from '../../core/i18n.js';
import { createApi } from '../../runtime/api.js';
import { isVideo, linkOf, thumbnail, styles as youtubeStyles } from '../../widgets/media-youtube.js';
import sheetUrl from './send.css?url';
import { lazySheet } from '../../core/lazy.js';
import words from '../../i18n/en/send.json';

registerCatalog('en', words);
registerCatalogLoaders(import.meta.glob(['../../i18n/*/send.json', '!../../i18n/en/**'], { import: 'default' }));

/** What a share brought: the link where it says one, else its words. */
export function sharedText(search = '') {
  const params = new URLSearchParams(search);
  const url = params.get('url')?.trim();
  const text = params.get('text')?.trim();
  const title = params.get('title')?.trim();
  // Android's YouTube app puts the link in `text`; others in `url`; `title` is the video's name.
  return url || text || title || '';
}

const MUSIC_KINDS = ['tracks', 'albums', 'playlists'];

/**
 * @param {object} deps `api` (the runtime's), `search` (the page's query),
 *   `prepare` (styles and words; tests pass a no-op)
 * @returns {Promise<HTMLElement>} the page, with `_refs` for tests
 */
export async function createSendPage({ api = createApi(), search = '', prepare = null } = {}) {
  await (prepare ? prepare() : Promise.all([youtubeStyles(), lazySheet(sheetUrl), loadCatalogs()]));
  let screens = [];
  let canSearch = false;
  let music = false;
  let session = null;
  let picked = null;
  let busy = false;

  const input = el('input', {
    class: ['hd-input', 'hd-send__input'],
    attrs: { type: 'search', autocomplete: 'off', enterkeyhint: 'go', 'aria-label': t('send.field'), dir: 'auto' },
  });
  const go = el('button', { class: 'hd-send__go', attrs: { type: 'submit' }, text: t('send.go') });
  const form = el('form', { class: 'hd-send__form', children: [input, go] });
  const said = el('p', { class: 'hd-send__said', attrs: { role: 'status' } });
  const results = el('div', { class: 'hd-send__results' });
  const chosen = el('div', { class: 'hd-send__chosen', attrs: { hidden: '' } });
  const where = el('div', { class: 'hd-send__where', attrs: { role: 'group', 'aria-label': t('send.where') } });
  const help = el('p', { class: 'hd-send__help' });
  const root = el('main', {
    class: 'hd-send',
    children: [el('h1', { class: 'hd-send__title', text: t('send.title') }), form, said, chosen, where, results, help],
  });

  const say = (text = '', tone = '') => {
    said.textContent = text;
    if (tone) said.dataset.tone = tone;
    else delete said.dataset.tone;
  };
  const failed = (error) => say(error?.message || t('send.failed'), 'error');

  function paintHelp() {
    const lines = [];
    if (!screens.length && !music) lines.push(t('send.nowhere'));
    else if (!canSearch && !music) lines.push(t('send.linkOnly'));
    help.textContent = lines.join(' ');
  }

  function row({ title, sub, picture, onPick }) {
    const line = el('button', {
      class: 'hd-send__row',
      attrs: { type: 'button', dir: 'auto' },
      children: [
        picture,
        el('span', {
          class: 'hd-send__words',
          children: [el('span', { class: 'hd-send__name', text: title }), sub ? el('span', { class: 'hd-send__sub', text: sub }) : null],
        }),
      ],
    });
    line.addEventListener('click', onPick);
    return line;
  }

  const cover = (image) => {
    const src = coverAt(image, 96);
    return src ? el('img', { class: 'hd-send__cover', attrs: { src, alt: '', loading: 'lazy', width: '48', height: '48' } }) : null;
  };

  /** A YouTube result or link: plays on a screen; on the speakers where YouTube Music is there. */
  const youtubeThing = (video) => ({
    kind: 'youtube',
    title: video.title || t(video.list_id && !video.video_id ? 'youtube.untitledList' : 'youtube.untitled'),
    sub: video.channel || '',
    link: linkOf(video),
    picture: video.thumbnail,
  });
  /** A YouTube Music item from Music Assistant: plays on the speakers. */
  const musicThing = (item) => ({
    kind: 'music', title: item.name || t('send.untitled'), sub: item.artist || '', uri: item.uri, image: item.image,
  });

  function paintWhere() {
    where.replaceChildren();
    chosen.hidden = !picked;
    if (!picked) return;
    chosen.replaceChildren(row({
      title: picked.title,
      sub: picked.sub,
      picture: picked.kind === 'youtube' ? thumbnail(picked.picture) : cover(picked.image),
      onPick: () => {},
    }));
    const buttons = [];
    if (picked.kind === 'youtube') {
      for (const screen of screens) {
        buttons.push(button(t('send.onScreen', { name: screen.name }), () => toScreen(screen)));
      }
    }
    if (music && (picked.uri || picked.kind === 'youtube')) {
      if (session?.active) {
        buttons.push(button(t('send.playNow'), () => toSpeakers('play'), true));
        buttons.push(button(t('send.playNext'), () => toSpeakers('next')));
        buttons.push(button(t('send.addToQueue'), () => toSpeakers('add')));
      } else {
        for (const room of (session?.rooms ?? []).filter((each) => each.available !== false)) {
          buttons.push(button(t('send.inRoom', { name: room.name }), () => toSpeakers('start', room)));
        }
      }
    }
    if (!buttons.length) say(t(picked.kind === 'youtube' ? 'send.noScreen' : 'send.noSpeakers'), 'error');
    where.replaceChildren(...buttons);
  }

  function button(label, run, primary = false) {
    const node = el('button', { class: ['hd-send__to', primary ? 'is-primary' : null].filter(Boolean), attrs: { type: 'button', dir: 'auto' }, text: label });
    node.addEventListener('click', run);
    return node;
  }

  function pick(thing) {
    picked = thing;
    say('');
    paintWhere();
    chosen.scrollIntoView?.({ block: 'nearest' });
  }

  async function guarded(work, done) {
    if (busy) return;
    busy = true;
    say(t('send.sending'));
    try {
      await work();
      say(done, 'ok');
    } catch (error) {
      failed(error);
    } finally {
      busy = false;
    }
  }

  function toScreen(screen) {
    return guarded(() => api.youtubePlay({ url: picked.link, screen: screen.id, title: picked.kind === 'youtube' ? picked.title : '' }),
      t('send.sentScreen', { name: screen.name }));
  }

  /** The speakers' address of what was picked: a YouTube link is looked up as YouTube Music's. */
  async function musicUri() {
    if (picked.uri) return picked.uri;
    const found = await api.musicYoutubeLink(picked.link);
    if (!found?.item?.uri) throw new Error(t('send.failed'));
    picked.uri = found.item.uri;
    return picked.uri;
  }

  function toSpeakers(how, room = null) {
    return guarded(async () => {
      const uri = await musicUri();
      if (how === 'start') await api.musicModeStart([room.id], { uri });
      else await api.musicModePlay(uri, how);
      session = await api.musicMode().catch(() => session);
      paintWhere();
    }, room ? t('send.sentRoom', { name: room.name }) : t(how === 'add' ? 'send.added' : how === 'next' ? 'send.next' : 'send.playing'));
  }

  async function find(query, title = '') {
    results.replaceChildren();
    picked = null;
    paintWhere();
    if (isVideo(query, { ids: !canSearch })) {
      pick(youtubeThing({ url: query, title }));
      return;
    }
    if (!canSearch && !music) { say(t('send.linkOnly'), 'error'); return; }
    say(t('send.searching'));
    const asks = [];
    if (canSearch) {
      asks.push(api.youtubeSearch(query, 'video').then((body) => ['youtube.videos', (body?.results ?? []).map(youtubeThing)]));
      asks.push(api.youtubeSearch(query, 'playlist').then((body) => ['youtube.playlists', (body?.results ?? []).map(youtubeThing)]));
    }
    if (music) {
      asks.push(api.musicYoutubeSearch(query).then((body) => [
        'send.youtubeMusic', MUSIC_KINDS.flatMap((kind) => body?.results?.[kind] ?? []).map(musicThing),
      ]));
    }
    const answers = await Promise.allSettled(asks);
    const groups = answers.filter((each) => each.status === 'fulfilled' && each.value[1].length).map((each) => each.value);
    results.replaceChildren(...groups.map(([heading, things]) => el('section', {
      class: 'hd-send__group',
      children: [
        el('h2', { class: 'hd-send__heading', text: t(heading) }),
        ...things.map((thing) => row({
          title: thing.title,
          sub: thing.sub,
          picture: thing.kind === 'youtube' ? thumbnail(thing.picture) : cover(thing.image),
          onPick: () => pick(thing),
        })),
      ],
    })));
    const refused = answers.find((each) => each.status === 'rejected');
    if (groups.length) say('');
    else if (refused) failed(refused.reason);
    else say(t('send.nothing'));
  }

  form.addEventListener('submit', (event) => {
    event.preventDefault();
    const typed = input.value.trim();
    if (typed) find(typed);
  });

  const [youtube, ytMusic] = await Promise.all([
    api.youtubeStatus().catch(() => null),
    api.musicYoutube().catch(() => null),
  ]);
  screens = youtube?.on && Array.isArray(youtube.screens) ? youtube.screens : [];
  canSearch = Boolean(youtube?.on && youtube.search);
  music = Boolean(ytMusic?.available);
  if (music) session = await api.musicMode().catch(() => null);
  input.placeholder = t(canSearch || music ? 'send.placeholderSearch' : 'send.placeholder');
  paintHelp();

  const shared = sharedText(search);
  if (shared) {
    input.value = shared;
    // A share's `title` is the video's name, where the app sent one with its link.
    const title = new URLSearchParams(search).get('title')?.trim() ?? '';
    find(shared, title !== shared ? title.slice(0, 200) : '');
  }
  root._refs = { input, form, said, results, chosen, where, help, find };
  return root;
}

/** The page on its own (runtime/main.js, when the server says `surface: "send"`). */
export async function mountSend(mountPoint) {
  await setLocale(resolveLocale({ device: deviceLocales() }));
  document.title = t('send.title');
  mountPoint.replaceChildren(await createSendPage({ search: globalThis.location?.search ?? '' }));
}
