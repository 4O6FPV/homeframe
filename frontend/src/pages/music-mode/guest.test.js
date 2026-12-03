/**
 * Guest music, "queue only" (#67): what a guest's screen draws. It sees what
 * plays and the queue and adds songs; the controls that change the music
 * (transport, seek, volume, rooms, reorder, remove, clear, end, playlists,
 * play now) are not drawn at all. The server refuses them anyway
 * (backend tests/integration/test_guest_music_api.py).
 */
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

import { _resetMusicMode, setMusicMode } from '../../core/music-mode.js';
import { addedWords, ordinal, queueOnly, setMusicAccess } from '../../core/music-access.js';
import { createMockMusicServer } from './mock.js';
import { closeMusicMode, musicModeScreen } from './index.js';
import { createMusicModeView } from './view.js';

beforeAll(() => musicModeScreen.load());

const wait = (ms = 15) => new Promise((resolve) => setTimeout(resolve, ms));
const WIDE = { tier: 'high', held: '', width: 1280, height: 800 };
const PHONE = { tier: 'standard', held: 'phone', width: 390, height: 844 };

let server;
let views;
let stop;

function mount(options = {}) {
  const view = createMusicModeView({ api: server.api, surface: WIDE, ...options });
  document.body.append(view.root);
  views.push(view);
  return view;
}

async function searchFor(view, words = 'harbor') {
  view.root.querySelector('[aria-controls="hd-mm-pane-search"]').click();
  const field = view.root.querySelector('.hd-mm__search .hd-search__field');
  field.value = words;
  field.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter' }));
  await wait();
}

const labels = (root) => [...root.querySelectorAll('button')].map((b) => b.getAttribute('aria-label') || b.textContent.trim());

beforeEach(() => {
  _resetMusicMode();
  document.body.replaceChildren();
  server = createMockMusicServer({ latency: 1, images: false });
  stop = server.subscribe((state) => setMusicMode(state));
  views = [];
  setMusicAccess({ music: 'queue', play_next: false });
});

afterEach(() => {
  for (const view of views) view.destroy();
  stop();
  closeMusicMode();
  setMusicAccess(null);
});

describe('the access hello gives', () => {
  it('is full unless the server says less', () => {
    setMusicAccess(null);
    expect(queueOnly()).toBe(false);
    setMusicAccess({ music: 'queue' });
    expect(queueOnly()).toBe(true);
    setMusicAccess({ music: 'nonsense' });
    expect(queueOnly()).toBe(false);
  });

  it('says where an added song landed', () => {
    expect([1, 2, 3, 4, 11, 12, 13, 21, 102].map(ordinal)).toEqual(
      ['1st', '2nd', '3rd', '4th', '11th', '12th', '13th', '21st', '102nd']);
    expect(addedWords({ added: { position: 3 } })).toBe('Added · 3rd in line');
    expect(addedWords({ ok: true })).toBe('Added');
  });
});

describe('a guest\'s music mode', () => {
  beforeEach(async () => {
    server.seed({ rooms: ['kitchen', 'office'] });
    await wait();
  });

  it('shows what plays and the queue, with none of the controls', async () => {
    const view = mount();
    await wait();
    const root = view.root;
    expect(root.dataset.music).toBe('queue');
    expect(root.querySelector('.hd-mm__title').textContent).toBeTruthy();
    expect(root.querySelector('.hd-mm__guest').textContent).toBe('Guest · you can add songs');
    // No transport, volume, mute, rooms, end.
    for (const gone of ['.hd-mm__transport', '.hd-mm__volrow', '.hd-mm__allmuted', '.hd-mm__chips', '.hd-mm__end',
      '.hd-mm__roomspane', '#hd-mm-pane-playlists']) {
      expect(root.querySelector(gone), gone).toBeNull();
    }
    const said = labels(root);
    for (const verb of ['Play', 'Pause', 'Next', 'Previous', 'Shuffle', 'Mute all rooms', 'End music mode']) {
      expect(said).not.toContain(verb);
    }
    // The bar says how far in; it is not a slider to seek with.
    expect(root.querySelector('.hd-mm__track').getAttribute('role')).toBe('progressbar');
    expect(root.querySelector('.hd-mm__track').tabIndex).toBe(-1);
  });

  it('reads the queue: no play from here, no move, no remove, no clear', async () => {
    const queueCalls = vi.spyOn(server.api, 'musicModeQueue');
    const view = mount();
    await wait();
    const rows = view.root.querySelectorAll('.hd-mm__queue .hd-mm__row');
    expect(rows.length).toBeGreaterThan(0);
    for (const row of rows) {
      expect(row.querySelector('button')).toBeNull();
      expect(row.querySelector('.hd-mm__grip')).toBeNull();
    }
    const clear = [...view.root.querySelectorAll('.hd-mm__queuebox button')].find((b) => b.textContent === 'Clear up next');
    expect(!clear || clear.hidden).toBe(true);
    rows[0].querySelector('.hd-mm__rowmain').click();
    expect(queueCalls).not.toHaveBeenCalled();
  });

  it('search finds songs and adds one to the end, and says where it is in line', async () => {
    const play = vi.spyOn(server.api, 'musicModePlay');
    const view = mount();
    await searchFor(view);
    // Songs only: no albums, artists or playlists to add whole.
    expect(view.root.querySelector('.hd-mm__kinds').hidden).toBe(true);
    const headings = [...view.root.querySelectorAll('.hd-mm__results h4')].map((h) => h.textContent);
    expect(headings).toEqual(['Songs']);
    const first = view.root.querySelector('.hd-mm__results .hd-mm__row');
    // A tap on the row offers the verbs; it never plays now.
    first.querySelector('.hd-mm__rowmain').click();
    const verbs = [...first.querySelectorAll('.hd-mm__verbs button')].map((b) => b.textContent);
    expect(verbs).toEqual(['Add to queue']);
    expect(play).not.toHaveBeenCalled();
    first.querySelector('.hd-mm__verbs button').click();
    expect(play).toHaveBeenCalledWith('library://track/s0', 'add');
    await wait();
    const status = first.querySelector('.hd-mm__verbs .hd-mm__status');
    expect(status.textContent).toMatch(/^Added · \d+(st|nd|rd|th) in line$/);
    expect(status.dataset.tone).toBe('ok');
  });

  it('offers play next where the screen allows it', async () => {
    setMusicAccess({ music: 'queue', play_next: true });
    const play = vi.spyOn(server.api, 'musicModePlay');
    const view = mount();
    await searchFor(view);
    const first = view.root.querySelector('.hd-mm__results .hd-mm__row');
    first.querySelector('[aria-label^="More for"]').click();
    const next = [...first.querySelectorAll('.hd-mm__verbs button')].find((b) => b.textContent === 'Play next');
    next.click();
    expect(play).toHaveBeenCalledWith('library://track/s0', 'next');
    await wait();
    expect(first.querySelector('.hd-mm__status').textContent).toBe('Added · 1st in line');
  });

  it('says so, kindly, when the room has enough guest songs', async () => {
    const view = mount();
    await searchFor(view);
    server.api.musicModePlay = () => Promise.reject(Object.assign(
      new Error('The queue already has 3 songs from guests. Add another once one has played.'),
      { status: 429, code: 'guest_limit' }));
    const first = view.root.querySelector('.hd-mm__results .hd-mm__row');
    first.querySelector('.hd-mm__rowmain').click();
    first.querySelector('.hd-mm__verbs button').click();
    await wait();
    const status = first.querySelector('.hd-mm__status');
    expect(status.textContent).toBe('The queue already has 3 songs from guests. Add another once one has played.');
    expect(status.dataset.tone).toBe('error');
  });

  it('a phone: close and the note in the head, no rooms chip or menu', async () => {
    const view = mount({ surface: PHONE });
    await wait();
    const head = view.root.querySelector('.hd-mm__head');
    expect(head.querySelector('.hd-mm__close')).toBeTruthy();
    expect(head.querySelector('.hd-mm__guest')).toBeTruthy();
    expect(head.querySelector('.hd-mm__roomsbtn')).toBeNull();
    expect(head.querySelector('.hd-mm__menubtn')).toBeNull();
    const tabs = [...view.root.querySelectorAll('.hd-mm__tab')].filter((t) => !t.hidden).map((t) => t.textContent);
    expect(tabs).toEqual(['Playing', 'Up next', 'Add songs']);
  });

  it('draws itself again when the screen is given full music', async () => {
    const view = mount();
    await wait();
    expect(view.root.querySelector('.hd-mm__transport')).toBeNull();
    setMusicAccess(null);
    await wait();
    expect(view.root.querySelector('.hd-mm__transport')).toBeTruthy();
    expect(view.root.dataset.music).toBe('full');
  });
});

describe('without a session', () => {
  it('a guest cannot start the music: the screen says so', async () => {
    const view = mount();
    await wait();
    const start = view.root.querySelector('.hd-mm__start');
    expect(start.hidden).toBe(false);
    expect(start.querySelector('.hd-mm__startbtn')).toBeNull();
    expect(start.querySelector('.hd-mm__startnote').textContent).toBe('Music is not playing right now. Your host can start it.');
  });
});

describe('a host\'s queue', () => {
  it('shows who added a guest\'s song when the server says', async () => {
    setMusicAccess(null);
    server.seed({ rooms: ['kitchen'] });
    await wait();
    const state = JSON.parse(JSON.stringify(server.state));
    state.queue.items[state.queue.index + 1].added_by = 'Kitchen';
    state.updated_at = Date.now() / 1000 + 9;
    setMusicMode(state);
    const view = mount();
    await wait();
    const badge = view.root.querySelector('.hd-mm__queue .hd-mm__badge');
    expect(badge.textContent).toBe('Guest added · Kitchen');
  });

  it('a guest does not see the badges', async () => {
    server.seed({ rooms: ['kitchen'] });
    await wait();
    const state = JSON.parse(JSON.stringify(server.state));
    state.queue.items[state.queue.index + 1].added_by = 'Kitchen';
    state.updated_at = Date.now() / 1000 + 9;
    setMusicMode(state);
    const view = mount();
    await wait();
    expect(view.root.querySelector('.hd-mm__badge')).toBeNull();
  });
});
