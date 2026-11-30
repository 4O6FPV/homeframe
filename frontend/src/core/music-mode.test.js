import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  _resetMusicMode,
  clock,
  coverAt,
  getMusicMode,
  livePosition,
  musicModeLabel,
  nextRepeat,
  onMusicMode,
  patchMusicMode,
  scaleRooms,
  setMusicMode,
  SETTLE_NET_MS,
  PATCH_MAX_AGE_MS,
} from './music-mode.js';

const session = (over = {}) => ({
  active: true,
  rooms: [
    { id: 'kitchen', name: 'Kitchen', in: true, available: true, volume: 40, muted: false },
    { id: 'office', name: 'Office', in: true, available: true, volume: 20, muted: false },
    { id: 'garage', name: 'Garage', in: false, available: false, volume: 30, muted: false },
  ],
  volume: 30,
  now_playing: { state: 'playing', title: 'One', duration: 200, position: 10, position_at: 1000 },
  queue: { index: 0, items: [{ id: 'a', title: 'One' }, { id: 'b', title: 'Two' }] },
  shuffle: false,
  repeat: 'off',
  updated_at: 1000,
  ...over,
});

beforeEach(() => _resetMusicMode());
afterEach(() => vi.useRealTimers());

describe('the music mode session', () => {
  it('takes a push and tells the listeners', () => {
    const heard = vi.fn();
    onMusicMode(heard);
    expect(setMusicMode(session(), 1_000_000)).toBe(true);
    expect(heard).toHaveBeenCalledTimes(1);
    expect(getMusicMode().rooms.map((room) => room.id)).toEqual(['kitchen', 'office', 'garage']);
  });

  it('drops a state older than the one it holds (a reply that crossed a push)', () => {
    setMusicMode(session({ updated_at: 2000, volume: 50 }), 2_000_000);
    expect(setMusicMode(session({ updated_at: 1500, volume: 10 }), 2_000_000)).toBe(false);
    expect(getMusicMode().volume).toBe(50);
  });

  it('shapes whatever arrives', () => {
    setMusicMode({ active: 1, repeat: 'sideways', queue: null, rooms: [{ id: 3 }] });
    const view = getMusicMode();
    expect(view.active).toBe(true);
    expect(view.repeat).toBe('off');
    expect(view.queue).toEqual({ index: -1, items: [], offset: 0, total: 0 });
    expect(view.rooms[0]).toMatchObject({ id: '3', name: '3', available: true, in: false });
    expect(setMusicMode(null)).toBe(false);
  });
});

describe('the backend as built', () => {
  it('reads the queue as a window, with where it starts and how long it is', () => {
    setMusicMode(session({ queue: { index: null, offset: 180, total: 400, items: [{ id: 'x' }] } }));
    expect(getMusicMode().queue).toMatchObject({ index: -1, offset: 180, total: 400 });
  });

  it('an end drops what was patched over the session, even a patch still waiting', () => {
    setMusicMode(session({ updated_at: 2000 }));
    patchMusicMode((draft) => {
      draft.active = true;
      draft.volume = 77;
      return draft;
    });
    setMusicMode({ active: false, rooms: [], updated_at: 2001 });
    expect(getMusicMode().active).toBe(false);
  });

  it('keeps a start patch made while the session was off', () => {
    setMusicMode({ active: false, rooms: [], updated_at: 2000 });
    patchMusicMode((draft) => {
      draft.active = true;
      return draft;
    });
    setMusicMode({ active: false, rooms: [], updated_at: 2001 });
    expect(getMusicMode().active).toBe(true);
  });

  it('takes a read after a reconnect as the truth, whatever its stamp', () => {
    setMusicMode(session({ updated_at: 5000 }));
    expect(setMusicMode({ active: false, rooms: [], updated_at: 10 })).toBe(false);
    expect(setMusicMode({ active: false, rooms: [], updated_at: 10 }, Date.now(), { fresh: true })).toBe(true);
    expect(getMusicMode().active).toBe(false);
  });
});

describe('the live position', () => {
  it('interpolates while playing, from position_at, never polling', () => {
    setMusicMode(session(), 1_000_000);
    expect(livePosition(getMusicMode().now_playing, 1_005_000)).toBeCloseTo(15);
  });

  it('holds still while paused and clamps to the track', () => {
    expect(livePosition({ state: 'paused', position: 50, position_at: 1, duration: 200 }, 9_999_999)).toBe(50);
    expect(livePosition({ state: 'playing', position: 190, position_at: 1000, duration: 200 }, 1_100_000)).toBe(200);
    expect(livePosition(null)).toBe(0);
  });

  it('corrects a screen whose clock is behind the server', () => {
    // The server stamps 1010 while this screen thinks it is 1000: ten seconds slow.
    setMusicMode(session({ updated_at: 1010, now_playing: { state: 'playing', duration: 200, position: 0, position_at: 1010 } }), 1_000_000);
    expect(livePosition(getMusicMode().now_playing, 1_000_000)).toBeCloseTo(0);
  });
});

describe('optimistic patches', () => {
  it('draw at once and roll back on failure', () => {
    setMusicMode(session());
    const handle = patchMusicMode((draft) => { draft.shuffle = true; return draft; });
    expect(getMusicMode().shuffle).toBe(true);
    handle.fail();
    expect(getMusicMode().shuffle).toBe(false);
  });

  it('survive a stale push while their request is out', () => {
    setMusicMode(session({ updated_at: 1000 }));
    patchMusicMode((draft) => { draft.volume = 80; return draft; });
    setMusicMode(session({ updated_at: 1001, volume: 30 }));
    expect(getMusicMode().volume).toBe(80);
  });

  it('give way to the server once answered and a newer push arrives', () => {
    setMusicMode(session({ updated_at: 1000 }));
    const handle = patchMusicMode((draft) => { draft.volume = 80; return draft; });
    handle.done();
    // No snap back in the gap between the reply and the push.
    expect(getMusicMode().volume).toBe(80);
    setMusicMode(session({ updated_at: 1002, volume: 78 }));
    expect(getMusicMode().volume).toBe(78);
  });

  it('expire if no push ever comes', () => {
    vi.useFakeTimers();
    setMusicMode(session());
    const handle = patchMusicMode((draft) => { draft.repeat = 'all'; return draft; });
    handle.done(Date.now());
    vi.advanceTimersByTime(SETTLE_NET_MS + 10);
    expect(getMusicMode().repeat).toBe('off');
  });

  it('let the server win over a patch whose request never settles', () => {
    vi.useFakeTimers();
    setMusicMode(session());
    // A half-open connection: neither done() nor fail() is ever called.
    patchMusicMode((draft) => { draft.volume = 90; return draft; });
    expect(getMusicMode().volume).toBe(90);
    vi.advanceTimersByTime(PATCH_MAX_AGE_MS - 100);
    expect(getMusicMode().volume).toBe(90);
    vi.advanceTimersByTime(200);
    expect(getMusicMode().volume).not.toBe(90);
  });
});

describe('helpers', () => {
  it('labels the session by its rooms', () => {
    setMusicMode(session());
    expect(musicModeLabel()).toBe('Music mode · 2 rooms');
    expect(musicModeLabel({ rooms: [{ in: true }] })).toBe('Music mode · 1 room');
    expect(musicModeLabel({ rooms: [] })).toBe('Music mode');
  });

  it('cycles repeat off, all, one', () => {
    expect(['off', 'all', 'one'].map(nextRepeat)).toEqual(['all', 'one', 'off']);
  });

  it('scales the rooms in the session, keeping their balance', () => {
    const rooms = session().rooms;
    const scaled = scaleRooms(rooms, 30, 60);
    expect(scaled.map((room) => room.volume)).toEqual([80, 40, 30]);
    expect(scaleRooms(rooms, 0, 25).filter((room) => room.in).map((room) => room.volume)).toEqual([25, 25]);
  });

  it('sizes covers through the server and refuses what cannot resolve', () => {
    expect(coverAt('/api/media/cover?w=1024&url=x', 64)).toBe('/api/media/cover?w=64&url=x');
    expect(coverAt('https://a.example/c.jpg', 96)).toBe('/api/media/cover?w=96&url=https%3A%2F%2Fa.example%2Fc.jpg');
    expect(coverAt('logo.png', 96)).toBeNull();
    expect(coverAt(null, 96)).toBeNull();
  });

  it('formats a clock', () => {
    expect(clock(0)).toBe('0:00');
    expect(clock(215.9)).toBe('3:35');
    expect(clock(3725)).toBe('1:02:05');
  });
});
