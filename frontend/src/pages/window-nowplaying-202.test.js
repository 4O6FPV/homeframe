// @vitest-environment jsdom
/**
 * Now Playing follow-ups (#202): the screen's own switch, what is up next on
 * a Music Assistant speaker outside a music mode session, and the line a
 * resting window shows. Made-up rooms and songs throughout.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { _resetHealth } from '../core/health.js';
import { setMusicAccess } from '../core/music-access.js';
import { _resetMusicMode, setMusicMode } from '../core/music-mode.js';
import { nowPlayingShown, onNowPlayingShown, setNowPlayingShown } from '../core/now-playing-pref.js';
import { setResting } from '../core/rest.js';
import { signalUpNext } from '../core/up-next-signal.js';
import {
  boxesMeet, cardState, createNowPlayingCard, createSpeakerQueue, hasOwnQueue, QUEUE_ASK_GAP_MS, QUEUE_FRESH_MS, QUEUE_POLL_MS,
  REST_SETTLE_MS, restWords,
} from './window-nowplaying.js';

const DEN = 'media_player.den';
const KITCHEN = 'media_player.kitchen';

const speaker = (state, { title = 'Blue Hour', artist = 'The Lanterns', ma = true, ...extra } = {}) => ({
  state,
  attributes: {
    friendly_name: 'Den Speaker',
    volume_level: 0.3,
    ...(ma ? { mass_player_type: 'player' } : {}),
    ...(state === 'playing' || state === 'paused' ? { media_title: title, media_artist: artist } : {}),
    ...extra,
  },
});
const house = (den = speaker('idle')) => ({ [DEN]: den, [KITCHEN]: speaker('idle') });

const NEXT = [
  { id: 'c', title: 'Paper Boats', artist: 'The Lanterns' },
  { id: 'd', title: 'Night Bus', artist: 'Field Notes' },
  { id: 'e', title: 'Low Tide', artist: '' },
  { id: 'f', title: 'Far Shore', artist: 'Field Notes' },
];
const settle = async () => { for (let i = 0; i < 6; i += 1) await Promise.resolve(); };

describe("the screen's own switch", () => {
  afterEach(() => setNowPlayingShown(true));

  it('is on until the server says off, and tells who listens once per change', () => {
    const heard = [];
    const stop = onNowPlayingShown((on) => heard.push(on));
    expect(nowPlayingShown()).toBe(true);
    // A hello from a server that does not know the switch.
    setNowPlayingShown(undefined);
    setNowPlayingShown(true);
    setNowPlayingShown(false);
    setNowPlayingShown(false);
    expect(nowPlayingShown()).toBe(false);
    setNowPlayingShown(true);
    stop();
    setNowPlayingShown(false);
    expect(heard).toEqual([false, true]);
  });

  it('off is no card, whatever plays', () => {
    const followed = { entity: DEN, here: DEN, own: false, playing: true };
    expect(cardState({ followed, shown: false })).toEqual({ show: 'nothing', controls: 'none' });
    expect(cardState({ followed }).show).toBe('playing');
  });
});

describe("a speaker's own queue", () => {
  it('asks once per track, never twice at once, and not within the gap', async () => {
    let now = 1000;
    const asked = [];
    const changed = vi.fn();
    vi.useFakeTimers();
    const queue = createSpeakerQueue(async (entity) => { asked.push(entity); return { items: NEXT }; }, changed, { now: () => now });
    queue.want(DEN, 'Blue Hour');
    queue.want(DEN, 'Blue Hour');
    await settle();
    expect(asked).toEqual([DEN]);
    expect(queue.items.map((item) => item.title)).toEqual(['Paper Boats', 'Night Bus', 'Low Tide']);
    expect(changed).toHaveBeenCalledTimes(1);

    // A title that flaps asks once more, when the gap is over, for where it ended.
    now += 100;
    queue.want(DEN, 'Paper Boats');
    queue.want(DEN, 'Blue Hour');
    queue.want(DEN, 'Paper Boats');
    await settle();
    expect(asked).toHaveLength(1);
    now += QUEUE_ASK_GAP_MS;
    vi.advanceTimersByTime(QUEUE_ASK_GAP_MS);
    await settle();
    expect(asked).toHaveLength(2);
    // An answer a moment behind still lists the song now playing: left out.
    expect(queue.items.map((item) => item.title)).toEqual(['Night Bus', 'Low Tide', 'Far Shore']);
    vi.useRealTimers();
  });

  it('asks again for a list somebody opens once it is old, and forgets on drop', async () => {
    let now = 0;
    const ask = vi.fn(async () => ({ items: NEXT }));
    const queue = createSpeakerQueue(ask, () => {}, { now: () => now });
    queue.want(DEN, 'Blue Hour');
    await settle();
    queue.refresh();
    expect(ask).toHaveBeenCalledTimes(1);
    now += QUEUE_FRESH_MS;
    queue.refresh();
    await settle();
    expect(ask).toHaveBeenCalledTimes(2);
    queue.drop();
    expect(queue.items).toEqual([]);
    queue.refresh();
    expect(ask).toHaveBeenCalledTimes(2);
  });

  it('takes a failed ask, or an answer for a speaker it left, as no queue', async () => {
    let now = 0;
    const answers = [];
    const queue = createSpeakerQueue(() => new Promise((resolve, reject) => answers.push({ resolve, reject })), () => {}, { now: () => now });
    queue.want(DEN, 'Blue Hour');
    await settle();
    answers[0].reject(new Error('away'));
    await settle();
    expect(queue.items).toEqual([]);
    now += QUEUE_ASK_GAP_MS;
    queue.want(KITCHEN, 'Night Bus');
    await settle();
    expect(answers).toHaveLength(2);
    // Back to the den before the kitchen's answer is in: it is nobody's list now.
    queue.drop();
    answers[1].resolve({ items: NEXT });
    await settle();
    expect(queue.items).toEqual([]);
  });

  it('is only a speaker of Music Assistant’s', () => {
    expect(hasOwnQueue(speaker('playing'))).toBe(true);
    expect(hasOwnQueue(speaker('playing', { ma: false }))).toBe(false);
    expect(hasOwnQueue(undefined)).toBe(false);
  });
});

describe('the line at rest', () => {
  const followed = { entity: DEN, here: DEN, own: false, playing: true };

  it('says the track and who by while the room plays at rest, and nothing otherwise', () => {
    const states = house(speaker('playing'));
    expect(restWords(states, followed, { resting: true })).toBe('Blue Hour · The Lanterns');
    expect(restWords(house(speaker('playing', { artist: '' })), followed, { resting: true })).toBe('Blue Hour');
    expect(restWords(states, followed, { resting: false })).toBeNull();
    expect(restWords(states, followed, { resting: true, night: true })).toBeNull();
    expect(restWords(states, followed, { resting: true, shown: false })).toBeNull();
    expect(restWords(states, { ...followed, playing: false }, { resting: true })).toBeNull();
    expect(restWords(states, null, { resting: true })).toBeNull();
    expect(restWords(states, { entity: null, here: null, own: true, playing: true, local: {} }, { resting: true })).toBeNull();
    expect(restWords(house(speaker('playing', { title: '' })), followed, { resting: true })).toBeNull();
  });

  it('knows when two boxes share the glass', () => {
    const box = (left, top, width, height) => ({ left, top, width, height, right: left + width, bottom: top + height });
    expect(boxesMeet(box(0, 0, 100, 40), box(50, 20, 100, 40))).toBe(true);
    expect(boxesMeet(box(0, 0, 100, 40), box(100, 0, 100, 40))).toBe(false);
    expect(boxesMeet(box(0, 0, 100, 40), box(0, 60, 100, 40))).toBe(false);
    // Not drawn (display: none): nothing to stand over.
    expect(boxesMeet(box(0, 0, 0, 0), box(0, 0, 100, 40))).toBe(false);
    expect(boxesMeet(null, box(0, 0, 100, 40))).toBe(false);
  });
});

describe('the card, with its follow-ups', () => {
  let card;
  let w;
  let api;

  const mount = ({ night = false, withApi = true } = {}) => {
    const root = document.createElement('div');
    root.className = night ? 'hd-win is-night' : 'hd-win';
    const glance = document.createElement('div');
    glance.className = 'hd-win__glance';
    glance.append(document.createElement('div'));
    root.append(glance);
    document.body.append(root);
    api = { musicUpNext: vi.fn(async () => ({ available: true, current: { title: 'Blue Hour' }, items: NEXT })) };
    w = {
      root,
      live: { states: {}, callService: () => {}, ...(withApi ? { api } : {}) },
      roomSpeaker: () => DEN,
      speakers: () => [DEN, KITCHEN],
      openMedia: () => {},
      showNote: () => {},
      awayPainters: new Set(),
    };
    card = createNowPlayingCard(w);
    root.append(card.root, card.rest);
    return card;
  };
  const q = (selector) => card.card.querySelector(selector);

  beforeEach(() => {
    _resetMusicMode();
    _resetHealth();
    setMusicAccess({ music: 'full' });
    setResting(false);
    setNowPlayingShown(true);
  });

  afterEach(() => {
    card?.destroy();
    card = null;
    document.body.replaceChildren();
    setResting(false);
    setNowPlayingShown(true);
    _resetMusicMode();
    vi.useRealTimers();
  });

  it('leaves at once when the screen’s switch goes off, and comes back with it', () => {
    mount();
    card.paint(house(speaker('playing')));
    expect(card.root.hidden).toBe(false);
    setNowPlayingShown(false);
    expect(card.root.hidden).toBe(true);
    setNowPlayingShown(true);
    expect(card.root.hidden).toBe(false);
  });

  it('asks nothing of the server while the switch is off', async () => {
    setNowPlayingShown(false);
    mount();
    card.paint(house(speaker('playing')));
    await settle();
    expect(api.musicUpNext).not.toHaveBeenCalled();
  });

  it('lists what is up next on a Music Assistant speaker outside a session, asked once per track', async () => {
    mount();
    const states = house(speaker('playing'));
    card.paint(states);
    expect(q('.hd-win__now-btn--queue').hidden).toBe(true);
    await settle();
    expect(api.musicUpNext).toHaveBeenCalledTimes(1);
    expect(api.musicUpNext).toHaveBeenCalledWith(DEN, 3);
    expect(q('.hd-win__now-btn--queue').hidden).toBe(false);
    q('.hd-win__now-btn--queue').click();
    expect(q('.hd-win__now-next').hidden).toBe(false);
    expect([...q('.hd-win__now-next-list').querySelectorAll('b')].map((b) => b.textContent))
      .toEqual(['Paper Boats', 'Night Bus', 'Low Tide']);
    // The same track again, however often the states come: nothing more is asked.
    for (let i = 0; i < 5; i += 1) card.paint({ ...states });
    await settle();
    expect(api.musicUpNext).toHaveBeenCalledTimes(1);
  });

  it('asks nothing for a speaker that is not Music Assistant’s, or without the server’s route', async () => {
    mount();
    card.paint(house(speaker('playing', { ma: false })));
    await settle();
    expect(api.musicUpNext).not.toHaveBeenCalled();
    expect(q('.hd-win__now-btn--queue').hidden).toBe(true);
    card.destroy();
    document.body.replaceChildren();
    mount({ withApi: false });
    expect(() => card.paint(house(speaker('playing')))).not.toThrow();
    expect(q('.hd-win__now-btn--queue').hidden).toBe(true);
  });

  it('reads the session’s queue, not the speaker’s, while the room plays music mode', async () => {
    mount();
    setMusicMode({
      active: true,
      rooms: [{ id: 'den', name: 'Den', in: true, available: true }],
      now_playing: { title: 'Blue Hour', artist: 'The Lanterns', state: 'playing' },
      queue: { index: 0, items: [{ id: 'b', title: 'Blue Hour' }, { id: 'z', title: 'From The Session' }], offset: 0, total: 2 },
    });
    card.paint(house(speaker('playing')));
    await settle();
    expect(api.musicUpNext).not.toHaveBeenCalled();
    expect(q('.hd-win__now-next-list').textContent).toContain('From The Session');
  });

  it('asks nothing at rest, and shows one quiet line once the glass has settled', async () => {
    vi.useFakeTimers();
    mount();
    card.paint(house(speaker('playing')));
    await settle();
    expect(card.rest.hidden).toBe(true);
    setResting(true);
    expect(card.root.hidden).toBe(true);
    expect(card.rest.hidden).toBe(false);
    expect(card.rest.textContent).toBe('Blue Hour · The Lanterns');
    // Held back until it is seen to stand clear of the clock.
    expect(card.rest.classList.contains('is-crowded')).toBe(true);
    vi.advanceTimersByTime(REST_SETTLE_MS);
    expect(card.rest.classList.contains('is-crowded')).toBe(false);
    // The next track at rest changes the words and asks for no queue.
    card.paint(house(speaker('playing', { title: 'Night Bus', artist: 'Field Notes' })));
    await settle();
    expect(card.rest.textContent).toBe('Night Bus · Field Notes');
    expect(api.musicUpNext).toHaveBeenCalledTimes(1);
    // The music stops: no line. The wake: no line, the card again.
    card.paint(house());
    expect(card.rest.hidden).toBe(true);
    card.paint(house(speaker('playing')));
    setResting(false);
    expect(card.rest.hidden).toBe(true);
    expect(card.root.hidden).toBe(false);
  });

  it('stays out of the way of the clock: a line that would stand over it is not drawn', () => {
    vi.useFakeTimers();
    mount();
    const box = (left, top, width, height) => () => ({ left, top, width, height, right: left + width, bottom: top + height });
    card.rest.getBoundingClientRect = box(600, 560, 300, 24);
    w.root.querySelector('.hd-win__glance > *').getBoundingClientRect = box(40, 300, 700, 280);
    card.paint(house(speaker('playing')));
    setResting(true);
    vi.advanceTimersByTime(REST_SETTLE_MS);
    expect(card.rest.hidden).toBe(false);
    expect(card.rest.classList.contains('is-crowded')).toBe(true);
  });

  it('shows no line at night, nor with the screen’s switch off', () => {
    mount({ night: true });
    card.paint(house(speaker('playing')));
    setResting(true);
    expect(card.rest.hidden).toBe(true);
    card.destroy();
    document.body.replaceChildren();
    setResting(false);
    mount();
    card.paint(house(speaker('playing')));
    setResting(true);
    expect(card.rest.hidden).toBe(false);
    setNowPlayingShown(false);
    expect(card.rest.hidden).toBe(true);
  });
});

describe('a queue edited without a track change (#241)', () => {
  it('asks again when the server says so, and repaints only when the songs differ', async () => {
    let now = 0;
    const lists = [NEXT, NEXT, NEXT.slice(1)];
    const ask = vi.fn(async () => ({ queue_id: 'ma_den', items: lists[Math.min(ask.mock.calls.length - 1, 2)] }));
    const changed = vi.fn();
    vi.useFakeTimers();
    const queue = createSpeakerQueue(ask, changed, { now: () => now });
    queue.want(DEN, 'Blue Hour');
    await settle();
    expect(changed).toHaveBeenCalledTimes(1);

    // Another room's queue is not this one's.
    now += QUEUE_ASK_GAP_MS;
    queue.poke('ma_kitchen');
    await settle();
    expect(ask).toHaveBeenCalledTimes(1);

    // The same songs again: asked, but nothing repaints.
    queue.poke('ma_den');
    await settle();
    expect(ask).toHaveBeenCalledTimes(2);
    expect(changed).toHaveBeenCalledTimes(1);

    // A song removed: repaints.
    now += QUEUE_ASK_GAP_MS;
    queue.poke('ma_den');
    await settle();
    expect(ask).toHaveBeenCalledTimes(3);
    expect(changed).toHaveBeenCalledTimes(2);
    queue.drop();
    vi.useRealTimers();
  });

  it('asks on a timer only while the list is open', async () => {
    let now = 0;
    const ask = vi.fn(async () => ({ items: NEXT }));
    vi.useFakeTimers();
    const queue = createSpeakerQueue(ask, () => {}, { now: () => now });
    queue.want(DEN, 'Blue Hour');
    await settle();
    now += QUEUE_POLL_MS;
    vi.advanceTimersByTime(QUEUE_POLL_MS * 3);
    await settle();
    expect(ask).toHaveBeenCalledTimes(1);

    queue.setOpen(true);
    now += QUEUE_POLL_MS;
    vi.advanceTimersByTime(QUEUE_POLL_MS);
    await settle();
    expect(ask).toHaveBeenCalledTimes(2);

    queue.setOpen(false);
    now += QUEUE_POLL_MS;
    vi.advanceTimersByTime(QUEUE_POLL_MS * 3);
    await settle();
    expect(ask).toHaveBeenCalledTimes(2);
    queue.drop();
    vi.useRealTimers();
  });

  it('a signal that nobody listens to is harmless', () => {
    expect(() => signalUpNext('ma_den')).not.toThrow();
  });
});
