import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

import { _resetMusicMode, getMusicMode, setMusicMode } from '../../core/music-mode.js';
import { createNowPlaying } from '../../runtime/nowplaying.js';
import { createMockMusicServer } from './mock.js';
import { parseLyrics } from './lyrics.js';
import { matchRooms, musicModeTier, musicModeScreen, openMusicMode, closeMusicMode } from './index.js';
import { createMusicModeView, END_MESSAGE } from './view.js';
import { WALL_ZOOM } from './tier.js';
import { sessionRoomsFor } from '../music/playback.js';

// The screen's code is loaded on demand (./screen.js); a panel has it by the
// first tap (core/lazy.js prefetchParts), and so do these.
beforeAll(() => musicModeScreen.load());

const wait = (ms = 15) => new Promise((resolve) => setTimeout(resolve, ms));
const WIDE = { tier: 'high', held: '', width: 1280, height: 800 };

let server;
let views;
let stop;

function mount(options = {}) {
  const view = createMusicModeView({ api: server.api, surface: WIDE, ...options });
  document.body.append(view.root);
  views.push(view);
  return view;
}

const chip = (root, id) => root.querySelector(`.hd-mm__chips [data-room="${id}"]`);

beforeEach(() => {
  _resetMusicMode();
  document.body.replaceChildren();
  server = createMockMusicServer({ latency: 1, images: false });
  stop = server.subscribe((state) => setMusicMode(state));
  views = [];
});

afterEach(() => {
  for (const view of views) view.destroy();
  stop();
  closeMusicMode();
});

describe('starting', () => {
  it('preselects the rooms it was opened for and starts there', async () => {
    const start = vi.spyOn(server.api, 'musicModeStart');
    const view = mount({ preferRooms: ['Kitchen speaker'] });
    await wait();
    const live = view.root.querySelector('.hd-mm__start');
    expect(live.hidden).toBe(false);
    expect(live.querySelector('[data-room="kitchen"]').getAttribute('aria-pressed')).toBe('true');
    // A room the server says is unavailable stands, disabled.
    expect(live.querySelector('[data-room="garage"]').disabled).toBe(true);
    live.querySelector('[data-room="office"]').click();
    view.root.querySelector('.hd-mm__startbtn').click();
    expect(start).toHaveBeenCalledWith(['kitchen', 'office'], {});
    await wait();
    expect(getMusicMode().active).toBe(true);
    expect(view.root.querySelector('.hd-mm__live').hidden).toBe(false);
  });

  it('matches rooms by id or name, never an unavailable one', () => {
    const rooms = server.state.rooms;
    expect(matchRooms(rooms, ['office', 'Living Room', 'Garage'])).toEqual(['office', 'living_room']);
    expect(matchRooms(rooms, [])).toEqual([]);
  });
});

describe('a screen\'s sound from the start view (#265)', () => {
  it('is not on the start view of a house that never turned it on', async () => {
    const view = mount();
    await wait();
    expect(view.root.querySelector('.hd-mm__start').hidden).toBe(false);
    expect(view.root.querySelector('.hd-mm__sound--start').hidden).toBe(true);
    expect(view.root.querySelector('.hd-mm__soundstart')).toBeNull();
  });

  it('with it on, starts a screen\'s sound in the rooms picked there', async () => {
    const view = mount({ preferRooms: ['Kitchen speaker'] });
    await wait();
    const start = vi.fn(() => new Promise(() => {}));
    server.api.screenSoundStart = start;
    setMusicMode({ ...getMusicMode(), screen_sound: { sources: [{ screen: 'hall-screen', name: 'Hall' }], on: null } });
    const part = view.root.querySelector('.hd-mm__sound--start');
    expect(part.hidden).toBe(false);
    view.root.querySelector('.hd-mm__start [data-room="office"]').click();
    part.querySelector('.hd-mm__soundstart').click();
    expect(start).toHaveBeenCalledWith(['kitchen', 'office'], 'hall-screen');
    // "Start music mode" is still its own button, untouched.
    expect(view.root.querySelector('.hd-mm__startbtn').disabled).toBe(false);
  });
});

describe('a running session', () => {
  beforeEach(async () => {
    server.seed({ rooms: ['kitchen', 'office'] });
    await wait();
  });

  it('two screens draw the same thing from the same push', async () => {
    const a = mount();
    const b = mount();
    await server.api.musicModeRooms({ add: ['bedroom'] });
    await wait();
    for (const view of [a, b]) {
      expect(chip(view.root, 'bedroom').getAttribute('aria-pressed')).toBe('true');
      expect(view.root.querySelector('.hd-mm__title').textContent).toBe('Paper Planes at Dusk');
    }
    expect(a.root.querySelector('.hd-mm__where').textContent).toBe(b.root.querySelector('.hd-mm__where').textContent);
  });

  it('adds a room at once, and takes it back when the server says no', async () => {
    const notify = vi.fn();
    const view = mount({ notify });
    await wait(); // the screen's own first read
    server.failNext('The bedroom is not answering');
    chip(view.root, 'bedroom').click();
    // Optimistic: pressed before any answer.
    expect(chip(view.root, 'bedroom').getAttribute('aria-pressed')).toBe('true');
    await wait();
    expect(chip(view.root, 'bedroom').getAttribute('aria-pressed')).toBe('false');
    expect(notify).toHaveBeenCalledWith('The bedroom is not answering', 'error');
  });

  it('play/pause flips under the finger', async () => {
    const view = mount();
    const play = view.root.querySelector('.hd-mm__play');
    expect(play.getAttribute('aria-label')).toBe('Pause');
    play.click();
    expect(play.getAttribute('aria-label')).toBe('Play');
    await wait();
    expect(getMusicMode().now_playing.state).toBe('paused');
  });

  it('a room\'s mute is that room\'s; only "Mute all" mutes the house, and says so', async () => {
    const view = mount();
    await wait();
    const banner = view.root.querySelector('.hd-mm__allmuted');
    view.controller.setMute(true, 'kitchen');
    await wait();
    expect(server.state.rooms.find((room) => room.id === 'kitchen').muted).toBe(true);
    expect(server.state.rooms.find((room) => room.id === 'office').muted).toBe(false);
    expect(getMusicMode().all_muted).toBe(false);
    expect(banner.hidden).toBe(true);

    view.root.querySelector('.hd-mm__volrow .hd-mm__mute').click();
    expect(getMusicMode().all_muted).toBe(true);
    expect(banner.hidden).toBe(false);
    expect(banner.textContent).toContain('Every room is muted');
    await wait();
    banner.click();
    expect(banner.hidden).toBe(true);
    await wait();
    expect(server.state.rooms.filter((room) => room.in).every((room) => !room.muted)).toBe(true);
  });

  it('the global level moves every room, keeping their balance', async () => {
    const view = mount();
    const before = getMusicMode().rooms.filter((room) => room.in).map((room) => room.volume);
    view.controller.setVolume(getMusicMode().volume * 2);
    const after = getMusicMode().rooms.filter((room) => room.in).map((room) => room.volume);
    expect(after).toEqual(before.map((v) => v * 2));
    await wait();
    expect(server.state.rooms.find((room) => room.id === 'kitchen').volume).toBe(before[0] * 2);
  });

  it('up next: play from here, move, remove', async () => {
    const queue = vi.spyOn(server.api, 'musicModeQueue');
    const view = mount();
    const rows = () => [...view.root.querySelectorAll('.hd-mm__queue .hd-mm__row')];
    expect(rows()).toHaveLength(4);
    const second = rows()[1];
    const id = second.dataset.id;
    second.querySelector('[aria-label^="Move"][aria-label$="up"]').click();
    expect(queue).toHaveBeenLastCalledWith('move', { itemId: id, to: 2 });
    expect(rows()[0].dataset.id).toBe(id);
    await wait();
    rows()[0].querySelector('[aria-label^="Remove"]').click();
    expect(rows().map((row) => row.dataset.id)).not.toContain(id);
    await wait();
    const target = rows()[0].dataset.id;
    rows()[0].querySelector('.hd-mm__rowmain').click();
    expect(queue).toHaveBeenLastCalledWith('play_index', { itemId: target });
    // The tapped track is now playing, so it leaves up next.
    expect(rows().map((row) => row.dataset.id)).not.toContain(target);
  });

  it('says how much of the queue is beyond the window it was sent', () => {
    setMusicMode({ ...server.state, queue: { ...server.state.queue, offset: 0, total: 250 }, updated_at: Date.now() / 1000 + 9 });
    const view = mount();
    const more = view.root.querySelector('.hd-mm__more');
    expect(more.hidden).toBe(false);
    expect(more.textContent).toBe(`and ${250 - server.state.queue.items.length} more`);
  });

  it('search: play next puts it after this track', async () => {
    const play = vi.spyOn(server.api, 'musicModePlay');
    const view = mount();
    view.root.querySelector('[aria-controls="hd-mm-pane-search"]').click();
    const field = view.root.querySelector('.hd-mm__search .hd-search__field');
    field.value = 'harbor';
    field.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter' }));
    await wait();
    const first = view.root.querySelector('.hd-mm__results .hd-mm__row');
    first.querySelector('[aria-label^="More for"]').click();
    [...first.querySelectorAll('.hd-mm__verbs button')].find((b) => b.textContent === 'Play next').click();
    expect(play).toHaveBeenCalledWith('library://track/s0', 'next');
  });

  it('playlists: open one, remove a track, and get it back on failure', async () => {
    const notify = vi.fn();
    const view = mount({ notify });
    view.root.querySelector('[aria-controls="hd-mm-pane-playlists"]').click();
    await wait();
    view.root.querySelector('.hd-mm__playlists .hd-mm__rowmain').click();
    await wait();
    const tracks = () => view.root.querySelectorAll('.hd-mm__playlists .hd-mm__list > .hd-mm__row');
    expect(tracks()).toHaveLength(3);
    server.failNext('No');
    const row = tracks()[0];
    row.querySelector('[aria-label^="More for"]').click();
    [...row.querySelectorAll('.hd-mm__verbs button')].find((b) => b.textContent === 'Remove from playlist').click();
    expect(tracks()).toHaveLength(2);
    await wait();
    expect(tracks()).toHaveLength(3);
    expect(notify).toHaveBeenCalledWith('No', 'error');
  });

  it('lyrics stand only when there are some', async () => {
    const view = mount();
    const tab = view.root.querySelector('[aria-controls="hd-mm-pane-lyrics"]');
    expect(tab.hidden).toBe(false);
    view.controller.next();
    await wait();
    expect(tab.hidden).toBe(true);
  });

  it('ending asks first, and says what it resets', async () => {
    const end = vi.spyOn(server.api, 'musicModeEnd');
    const view = mount();
    view.root.querySelector('.hd-mm__end').click();
    const confirm = view.root.querySelector('.hd-mm__confirm');
    expect(confirm.hidden).toBe(false);
    expect(confirm.textContent).toContain(END_MESSAGE);
    expect(END_MESSAGE).toMatch(/volume/);
    expect(END_MESSAGE).toMatch(/TV/);
    confirm.querySelector('.hd-mm__danger').click();
    expect(end).toHaveBeenCalled();
    await wait();
    expect(view.root.querySelector('.hd-mm__start').hidden).toBe(false);
  });

  it('an end from another screen flips this one to "ended"', async () => {
    const view = mount();
    await wait();
    expect(view.root.dataset.active).toBe('true');
    await server.api.musicModeEnd();
    await wait();
    expect(view.root.dataset.ended).toBe('true');
    expect(view.root.querySelector('.hd-mm__end').hidden).toBe(true);
    expect(view.root.textContent).toContain('Music mode ended');
  });

  it('a push never opens anything', async () => {
    setMusicMode({ ...server.state, updated_at: Date.now() / 1000 + 5 });
    await wait();
    expect(document.querySelector('.hd-detail')).toBeNull();
  });

  it('opens as a screen, once', () => {
    const one = openMusicMode({ api: server.api });
    const two = openMusicMode({ api: server.api });
    expect(two).toBe(one);
    expect(document.querySelectorAll('.hd-detail--musicmode')).toHaveLength(1);
  });

  it('asked for again while buried under a screen opened from it, it comes back to the front (L7)', async () => {
    const { openDetail } = await import('../../detail/screen.js');
    const one = openMusicMode({ api: server.api });
    const body = document.createElement('div');
    openDetail({ title: 'A speaker', body });
    expect(one.root.isConnected).toBe(false);
    const again = openMusicMode({ api: server.api });
    expect(again).toBe(one);
    expect(one.root.isConnected).toBe(true);
    expect(body.isConnected).toBe(false);
    expect(document.querySelectorAll('.hd-detail--musicmode')).toHaveLength(1);
  });

  it('the dock offers the way in while the session runs', () => {
    const open = vi.fn();
    const root = document.createElement('div');
    const dock = createNowPlaying({ root, callService: async () => ({}), onOpenMusicMode: open, storage: null });
    const modeChip = dock.root.querySelector('.hd-dock__mode');
    expect(modeChip.hidden).toBe(false);
    expect(modeChip.textContent).toBe('Music mode · 2 rooms');
    modeChip.click();
    expect(open).toHaveBeenCalled();
  });
});

describe('tiers', () => {
  it('tiers by what the surface can do', () => {
    expect(musicModeTier({ tier: 'high', width: 1920, height: 1080 })).toMatchObject({ layout: 'full', backdrop: true, columns: 2 });
    expect(musicModeTier({ tier: 'standard', held: 'tablet', width: 1280, height: 800 })).toMatchObject({ layout: 'full', backdrop: true });
    // A phone is a phone at every tier and either way up: an app's player.
    expect(musicModeTier({ tier: 'standard', held: 'phone', width: 390, height: 844 })).toMatchObject({ layout: 'phone', columns: 1, zoom: 1, backdrop: true });
    expect(musicModeTier({ tier: 'low', held: 'phone', width: 390, height: 844 })).toMatchObject({ layout: 'phone', backdrop: false, motion: false });
    expect(musicModeTier({ tier: 'standard', width: 1920, height: 1080 })).toMatchObject({ layout: 'full', backdrop: false });
    expect(musicModeTier({ tier: 'standard', width: 800, height: 480 })).toMatchObject({ layout: 'compact', backdrop: false });
    expect(musicModeTier({ tier: 'low', width: 1024, height: 600 })).toMatchObject({ layout: 'compact', motion: false });
    expect(musicModeTier({ tier: 'low', width: 800, height: 480 })).toMatchObject({ layout: 'minimal', backdrop: false });
    expect(musicModeTier({ tier: 'high', width: 1920, height: 1080, reducedMotion: true }).motion).toBe(false);
    // Judged in the screen's own units: a tablet drawn at 1.5x has an 853x533
    // screen's room, the compact layout (2026-11-27); upright it stays full.
    expect(musicModeTier({ tier: 'standard', held: 'tablet', width: 1280, height: 800, scale: 1.5 })).toMatchObject({ layout: 'compact', columns: 1 });
    expect(musicModeTier({ tier: 'standard', held: 'tablet', width: 800, height: 1280, scale: 1.5 })).toMatchObject({ layout: 'full', columns: 1 });
    expect(musicModeTier({ tier: 'standard', held: 'phone', width: 844, height: 390 })).toMatchObject({ layout: 'phone' });
    expect(musicModeTier({ tier: 'standard', held: 'tablet', width: 1280, height: 800, scale: 1 })).toMatchObject({ layout: 'full', columns: 2 });
    expect(musicModeTier({ tier: 'high', width: 1920, height: 1080, scale: 1 })).toMatchObject({ columns: 2 });
  });

  it('minimal is now playing, play/pause/skip and volume', async () => {
    server.seed();
    await wait();
    const view = mount({ surface: { tier: 'low', width: 800, height: 480 } });
    expect(view.root.dataset.layout).toBe('minimal');
    expect(view.root.querySelector('.hd-mm__panel')).toBeNull();
    expect(view.root.querySelector('.hd-mm__backdrop')).toBeNull();
    expect(view.root.querySelectorAll('.hd-mm__transport button')).toHaveLength(3);
    expect(view.root.querySelector('.hd-mm__volrow').hidden).toBe(false);
  });

  it('the backdrop is drawn only once there is a cover, blurred on a small canvas into a picture', async () => {
    const drawn = [];
    const ctx = { drawImage: (img) => drawn.push(img.src), set filter(v) { ctx.filters.push(v); }, filters: [] };
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(ctx);
    vi.spyOn(HTMLCanvasElement.prototype, 'toDataURL').mockReturnValue('data:image/png;base64,QUJD');
    vi.stubGlobal('Image', class { decode() { return Promise.resolve(); } });
    try {
      const view = mount({ surface: { tier: 'high', width: 1920, height: 1080 } });
      const backdrop = view.root.querySelector('.hd-mm__backdrop');
      expect(backdrop.hidden).toBe(true);
      server.seed();
      await wait();
      setMusicMode({ ...getMusicMode(), now_playing: { ...getMusicMode().now_playing, image: 'https://covers.example/a.jpg' }, updated_at: Date.now() / 1000 + 9 });
      await wait();
      expect(backdrop.hidden).toBe(false);
      expect(drawn.at(-1)).toContain('/api/media/cover?w=64');
      expect(ctx.filters[0]).toMatch(/blur/);
      // A plain picture of the blurred thumbnail: no canvas in the screen (its own layer).
      expect(backdrop.querySelector('img.hd-mm__backdropimg').getAttribute('src')).toMatch(/^data:image\/png/);
      expect(backdrop.querySelector('canvas')).toBeNull();
    } finally {
      vi.unstubAllGlobals();
      vi.restoreAllMocks();
    }
  });

  it('the backdrop has no CSS filter to raster', async () => {
    const { readRuntimeCss } = await import('../../../tools/runtime-css.mjs');
    const css = readRuntimeCss();
    const rule = css.slice(css.indexOf('.hd-mm__backdropimg {'), css.indexOf('}', css.indexOf('.hd-mm__backdropimg {')));
    expect(rule).not.toMatch(/filter/);
  });

  it('compact keeps the panel behind a tap', async () => {
    server.seed();
    await wait();
    const view = mount({ surface: { tier: 'standard', width: 800, height: 480 } });
    expect(view.root.querySelector('.hd-mm__panel').hidden).toBe(true);
    view.root.querySelector('[aria-controls="hd-mm-pane-queue"]').click();
    expect(view.root.querySelector('.hd-mm__panel').hidden).toBe(false);
    expect(view.root.dataset.pane).toBe('queue');
    view.root.querySelector('.hd-mm__backtoplayer').click();
    expect(view.root.dataset.pane).toBe('none');
  });
});

describe('lyrics', () => {
  it('reads LRC, and leaves plain text plain', () => {
    expect(parseLyrics('[00:01.50] one\n[01:02.00] two')).toEqual([{ time: 1.5, text: 'one' }, { time: 62, text: 'two' }]);
    expect(parseLyrics('just words\nmore words')).toBeNull();
  });
});

describe('the review of 2026-11-26', () => {
  it('draws bigger on large wall glass, never in a hand', () => {
    expect(musicModeTier({ tier: 'high', width: 1920, height: 1080 }).zoom).toBe(WALL_ZOOM);
    expect(musicModeTier({ tier: 'standard', held: 'tablet', width: 1920, height: 1200 }).zoom).toBe(1);
    expect(musicModeTier({ tier: 'low', width: 1280, height: 720 }).zoom).toBe(1);
    const view = mount({ surface: { tier: 'high', held: '', width: 1920, height: 1080 } });
    expect(view.root.style.zoom).toBe(String(WALL_ZOOM));
    expect(view.root.style.getPropertyValue('--mm-zoom')).toBe(String(WALL_ZOOM));
  });

  it('keeps the bar on its timeline through a push that re-reads the position (core/progress.js)', async () => {
    server.seed({ rooms: ['kitchen'] });
    await wait(20);
    const view = mount();
    await wait(20);
    const fill = view.root.querySelector('.hd-mm__fill');
    const before = fill.style.transform;
    const np = getMusicMode().now_playing;
    // the same moment, re-read 0.8 s off: nothing redrawn
    setMusicMode({ ...getMusicMode(), updated_at: getMusicMode().updated_at + 0.001,
      now_playing: { ...np, position: np.position + 0.8 } });
    expect(fill.style.transform).toBe(before);
    // a seek: taken at once
    setMusicMode({ ...getMusicMode(), updated_at: getMusicMode().updated_at + 0.002,
      now_playing: { ...np, position: np.position + 30 } });
    expect(fill.style.transform).not.toBe(before);
  });

  it('sizes both clocks to the track, so 9:59 to 10:00 moves nothing', async () => {
    server.seed({ rooms: ['kitchen'] });
    await wait(20);
    const view = mount();
    await wait(20);
    const width = view.root.querySelector('.hd-mm__progress').style.getPropertyValue('--mm-time');
    expect(width).toMatch(/^\d+ch$/);
  });

  it('Escape empties a search before it can close the screen', async () => {
    server.seed({ rooms: ['kitchen'] });
    await wait(20);
    const view = mount();
    await wait(20);
    const field = view.root.querySelector('.hd-mm__search .hd-search__field');
    field.value = 'harbor';
    const closed = vi.fn();
    document.addEventListener('keydown', closed);
    field.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }));
    expect(field.value).toBe('');
    expect(closed).not.toHaveBeenCalled();
    field.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }));
    expect(closed).toHaveBeenCalled();
    document.removeEventListener('keydown', closed);
  });

  it('opening Search on a touch screen raises no keyboard over it', async () => {
    server.seed({ rooms: ['kitchen'] });
    await wait(20);
    vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} }));
    try {
      const view = mount();
      await wait(20);
      const tab = [...view.root.querySelectorAll('.hd-mm__tab')].find((t) => t.textContent === 'Search');
      tab.click();
      expect(document.activeElement?.classList?.contains('hd-search__field')).toBe(false);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('a play from the music face goes into the session when its rooms are the session\'s', () => {
    const session = {
      active: true,
      rooms: [
        { id: 'kitchen', name: 'Kitchen', in: true, available: true },
        { id: 'office', name: 'Office', in: false, available: true },
      ],
    };
    expect(sessionRoomsFor([{ id: 'RINCON_1', name: 'Kitchen' }], session).map((r) => r.id)).toEqual(['kitchen']);
    expect(sessionRoomsFor([{ id: 'RINCON_1', name: 'Kitchen' }, { id: 'RINCON_2', name: 'Office' }], session)).toBeNull();
    expect(sessionRoomsFor([{ id: 'RINCON_1', name: 'Kitchen' }], { ...session, active: false })).toBeNull();
  });
});

describe('on a phone', () => {
  const PHONE = { tier: 'standard', held: 'phone', width: 390, height: 844 };
  const phone = (options = {}) => mount({ surface: PHONE, ...options });

  it('heads the screen with close, the rooms as one chip and a menu', async () => {
    const onClose = vi.fn();
    server.seed({ rooms: ['office', 'bedroom'] });
    const view = phone({ onClose });
    await wait();
    const root = view.root;
    expect(root.dataset.layout).toBe('phone');
    expect(root.querySelector('.hd-mm__roomstext').textContent).toBe('Office + Bedroom');
    // No End button standing in the head: it is in the menu, behind a confirm.
    expect(root.querySelector('.hd-mm__head .hd-mm__end')).toBeNull();
    root.querySelector('.hd-mm__close').click();
    expect(onClose).toHaveBeenCalled();
    expect(view.firstFocus).toBe(root.querySelector('.hd-mm__close'));
  });

  it('summarises many rooms in the chip', async () => {
    server.seed({ rooms: ['kitchen', 'office', 'bedroom', 'living_room'] });
    const view = phone();
    await wait();
    expect(view.root.querySelector('.hd-mm__roomstext').textContent).toBe('Kitchen + 3 more');
  });

  it('ends only through the menu and the confirm', async () => {
    const end = vi.spyOn(server.api, 'musicModeEnd');
    server.seed({ rooms: ['office'] });
    const view = phone();
    await wait();
    const root = view.root;
    root.querySelector('.hd-mm__menubtn').click();
    const sheet = root.querySelector('.hd-mm__sheet');
    expect(sheet.hidden).toBe(false);
    // What is under the menu is out of reach while it is up.
    expect(root.querySelector('.hd-mm__inner').hasAttribute('inert')).toBe(true);
    sheet.querySelector('[data-act="end"]').click();
    expect(sheet.hidden).toBe(true);
    expect(end).not.toHaveBeenCalled();
    const confirm = root.querySelector('.hd-mm__confirm');
    expect(confirm.hidden).toBe(false);
    expect(root.querySelector('.hd-mm__inner').hasAttribute('inert')).toBe(true);
    confirm.querySelector('.hd-mm__textbtn').click();
    expect(confirm.hidden).toBe(true);
    expect(root.querySelector('.hd-mm__inner').hasAttribute('inert')).toBe(false);
    expect(end).not.toHaveBeenCalled();
    root.querySelector('.hd-mm__menubtn').click();
    sheet.querySelector('[data-act="end"]').click();
    confirm.querySelector('.hd-mm__danger').click();
    expect(end).toHaveBeenCalled();
  });

  it('opens with now playing and a tab bar that names it; the rooms chip opens the rooms', async () => {
    server.seed({ rooms: ['office', 'bedroom'] });
    const view = phone();
    await wait();
    const root = view.root;
    expect(root.dataset.pane).toBe('none');
    const tabs = [...root.querySelectorAll('.hd-mm__tab')].filter((t) => !t.hidden).map((t) => t.textContent);
    expect(tabs).toEqual(['Playing', 'Up next', 'Rooms', 'Search', 'Playlists']);
    expect(root.querySelector('.hd-mm__tab[aria-selected="true"]').textContent).toBe('Playing');
    root.querySelector('.hd-mm__roomsbtn').click();
    expect(root.dataset.pane).toBe('rooms');
    expect(root.querySelector('.hd-mm__col').hidden).toBe(true);
    root.querySelector('.hd-mm__tab').click();
    expect(root.dataset.pane).toBe('none');
    expect(root.querySelector('.hd-mm__col').hidden).toBe(false);
  });

  it('lists every room with its switch, and a level for each one playing', async () => {
    const rooms = vi.spyOn(server.api, 'musicModeRooms');
    server.seed({ rooms: ['office'] });
    const view = phone();
    await wait();
    const list = view.root.querySelector('.hd-mm__roomlist');
    const office = list.querySelector('[data-room="office"]');
    const kitchen = list.querySelector('[data-room="kitchen"]');
    expect(office.querySelector('.hd-win__switch').getAttribute('aria-checked')).toBe('true');
    expect(office.querySelector('.hd-mm__roomlevel').hidden).toBe(false);
    expect(kitchen.querySelector('.hd-mm__roomlevel').hidden).toBe(true);
    expect(list.querySelector('[data-room="garage"] .hd-win__switch').disabled).toBe(true);
    kitchen.querySelector('.hd-win__switch').click();
    expect(rooms).toHaveBeenCalledWith({ add: ['kitchen'] });
  });

  it('gives a queue row its title: one menu with the verbs, no up/down/remove standing', async () => {
    const move = vi.spyOn(server.api, 'musicModeQueue');
    server.seed({ rooms: ['office'] });
    const view = phone();
    await wait();
    const rows = view.root.querySelectorAll('.hd-mm__queue > .hd-mm__row');
    expect(rows.length).toBeGreaterThan(1);
    const second = rows[1];
    expect(second.querySelectorAll('.hd-mm__rowacts button').length).toBe(1);
    expect(second.querySelector('.hd-mm__grip')).not.toBeNull();
    second.querySelector('.hd-mm__rowmore').click();
    const sheet = view.root.querySelector('.hd-mm__sheet');
    const verbs = [...sheet.querySelectorAll('.hd-mm__sheetacts button')].map((b) => b.dataset.act);
    expect(verbs).toEqual(['play', 'next', 'up', 'down', 'remove']);
    sheet.querySelector('[data-act="up"]').click();
    expect(move).toHaveBeenCalledWith('move', expect.objectContaining({ itemId: second.dataset.id }));
    // Escape closes the menu, not the screen.
    second.querySelector('.hd-mm__rowmore').click();
    sheet.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    expect(sheet.hidden).toBe(true);
  });

  it('puts lyrics beside the title, not in a sixth tab', async () => {
    server.seed({ rooms: ['office'], lyrics: true });
    const view = phone();
    await wait();
    const button = view.root.querySelector('.hd-mm__lyricsbtn');
    expect(button.hidden).toBe(false);
    button.click();
    expect(view.root.dataset.pane).toBe('lyrics');
    button.click();
    expect(view.root.dataset.pane).toBe('none');
  });

  it('opens over a phone page without the screen header or corner close', async () => {
    server.seed({ rooms: ['office'] });
    const canvas = document.createElement('div');
    canvas.className = 'hd-canvas';
    canvas.dataset.held = 'phone';
    document.body.append(canvas);
    const screen = openMusicMode({ api: server.api });
    await wait();
    expect(screen.root.classList.contains('hd-detail--mmphone')).toBe(true);
    expect(screen.root.querySelector('.hd-detail__header').hidden).toBe(true);
    expect(screen.root.querySelector('.hd-detail__close').hidden).toBe(true);
    screen.root.querySelector('.hd-mm__close').click();
    expect(screen.root.isConnected).toBe(false);
  });
});

describe('the screen\'s own read of the session', () => {
  it('reads at once when nothing is known yet; with the push already known, only later, in idle time', async () => {
    _resetMusicMode();
    const refresh = vi.fn(async () => true);
    const controller = { refresh };
    const first = createMusicModeView({ api: server.api, surface: WIDE, controller });
    expect(refresh).toHaveBeenCalledTimes(1);
    first.destroy();
    setMusicMode({ ...server.state, updated_at: Date.now() / 1000 });
    refresh.mockClear();
    vi.useFakeTimers();
    try {
      const second = createMusicModeView({ api: server.api, surface: WIDE, controller });
      expect(refresh).not.toHaveBeenCalled();
      vi.advanceTimersByTime(2000);
      expect(refresh).toHaveBeenCalledTimes(1);
      second.destroy();
      // Closed before then: no read at all.
      refresh.mockClear();
      const third = createMusicModeView({ api: server.api, surface: WIDE, controller });
      third.destroy();
      vi.advanceTimersByTime(2000);
      expect(refresh).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });
});
