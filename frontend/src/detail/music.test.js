/**
 * The music face, opened as a detail screen.
 *
 * The face's own behaviour is tested where it lives (`pages/music.test.js`).
 * What is tested here is the framing, and specifically the two things a second
 * mount can get wrong: the room the screen was opened from must reach the
 * chips, and closing must tear the face down — a search in flight painting into
 * a screen that has gone is a leak that never gets noticed on a wall.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { openMusicSearch, subtitleFor } from './music.js';
import { closeAllDetails, closeDetail } from './screen.js';

const PLAYERS = [
  { id: 'ma-office', name: 'Office', available: true, playing: false },
  { id: 'ma-kitchen', name: 'Kitchen', available: true, playing: false },
];

const TRACKS = {
  results: {
    tracks: [{ uri: 'sp://t/1', name: 'Birdland', kind: 'track', artist: 'Weather Report' }],
  },
};

function ctxWith(overrides = {}) {
  return {
    states: {},
    dashboard: null,
    api: {
      musicSearch: vi.fn(() => Promise.resolve(TRACKS)),
      musicPlayers: vi.fn(() => Promise.resolve({ players: PLAYERS })),
      musicPlay: vi.fn(() => Promise.resolve({ ok: true })),
      ...overrides,
    },
    notify: vi.fn(),
  };
}

const pressed = () =>
  [...document.querySelectorAll('.hd-roomchip[data-player]')]
    .filter((c) => c.getAttribute('aria-pressed') === 'true')
    .map((c) => c.dataset.player);

beforeEach(() => {
  document.body.replaceChildren();
  vi.useFakeTimers();
});

afterEach(() => {
  closeAllDetails();
  vi.useRealTimers();
});

describe('the screen around the face', () => {
  it('carries the search field and the chips, on one surface', async () => {
    openMusicSearch(ctxWith());
    await vi.runAllTimersAsync();
    expect(document.querySelector('.hd-search__field')).not.toBeNull();
    expect(document.querySelectorAll('.hd-roomchip[data-player]').length).toBe(2);
  });

  it('opens with the speaker it was opened from pressed', async () => {
    // The live house: the entity is "Office Sonos", the MA player is "Office".
    openMusicSearch(ctxWith(), { preferName: 'Office Sonos' });
    await vi.runAllTimersAsync();
    expect(pressed()).toEqual(['ma-office']);
  });

  it('presses nothing when the named room matches no speaker', async () => {
    openMusicSearch(ctxWith(), { preferName: 'Garage' });
    await vi.runAllTimersAsync();
    expect(pressed()).toEqual([]);
    expect(document.querySelector('.hd-search__note').textContent).toContain('Pick a room');
  });

  it('marks itself as a media player screen, for the palette', async () => {
    const screen = openMusicSearch(ctxWith());
    await vi.runAllTimersAsync();
    expect(screen.root.dataset.domain).toBe('media_player');
  });

  it('does not paint into a screen that has closed', async () => {
    let resolveSearch;
    const screen = openMusicSearch(
      ctxWith({ musicSearch: vi.fn(() => new Promise((resolve) => { resolveSearch = resolve; })) }),
    );
    await vi.runAllTimersAsync();
    screen._field.value = 'birdland';
    screen._field.dispatchEvent(new Event('input', { bubbles: true }));
    await vi.runAllTimersAsync();

    closeDetail();
    resolveSearch(TRACKS);
    await vi.runAllTimersAsync();

    expect(document.querySelectorAll('.hd-result')).toHaveLength(0);
  });

  it('re-exports the helpers its callers already reach for here', () => {
    expect(subtitleFor({ kind: 'track', artist: 'A', album: 'B' })).toBe('A · B');
  });
});
