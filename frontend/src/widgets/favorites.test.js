/**
 * The idle face's favorite chips — the cold-start half of the media fabric.
 *
 * Three things carry the weight. The chips only exist when tapping one would
 * work: a house without Music Assistant, an empty favorites config, or an
 * active player each mean no chips, not chips that apologize. The HA-entity →
 * MA-player bridge is by *name* and never fuzzy, because a guess that starts
 * music in the wrong room is worse than an error that names the mismatch. And
 * a tap that cannot play says so out loud — an unavailable speaker or a match
 * failure notifies rather than swallowing the press.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';

import { matchMusicPlayer } from '../core/playing.js';
import { createFavoritesRow, parseFavorites } from './favorites.js';

const PLAYERS = [
  { id: 'ma_kitchen', name: 'Kitchen', available: true, playing: false },
  { id: 'ma_office', name: 'Office', available: true, playing: false },
  { id: 'ma_office2', name: 'Office 2', available: true, playing: false },
  { id: 'ma_attic', name: 'Attic', available: false, playing: false },
];

const FAVORITES = [
  { name: 'Morning jazz', uri: 'library://playlist/5' },
  { name: 'News', uri: 'radio://station/npr' },
];

function makeCtx(overrides = {}) {
  return {
    config: {
      entity_id: 'media_player.kitchen',
      favorites: FAVORITES,
      ...overrides.config,
    },
    states: {
      'media_player.kitchen': {
        entity_id: 'media_player.kitchen',
        state: 'idle',
        attributes: { friendly_name: 'Kitchen' },
      },
      ...overrides.states,
    },
    api: {
      musicStatus: vi.fn(() => Promise.resolve({ available: true })),
      musicPlayers: vi.fn(() => Promise.resolve({ players: PLAYERS })),
      musicPlay: vi.fn(() => Promise.resolve({ ok: true })),
      ...overrides.api,
    },
    notify: vi.fn(),
  };
}

function mount(ctx) {
  const row = createFavoritesRow({
    live: () => ctx,
    targetEntity: () => ctx.config?.entity_id,
  });
  document.body.append(row.root);
  return row;
}

const chips = () => [...document.querySelectorAll('.hd-fav')];
const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

beforeEach(() => {
  document.body.replaceChildren();
});

describe('reading the authored favorites', () => {
  it('takes the canonical [{name, uri}] form', () => {
    expect(parseFavorites(FAVORITES)).toEqual(FAVORITES);
  });

  it('takes the admin text form, split at the first equals only', () => {
    // URIs may carry their own '=' — the split must not eat it.
    expect(parseFavorites('Morning jazz=library://playlist/5, News=radio://x?a=b'))
      .toEqual([
        { name: 'Morning jazz', uri: 'library://playlist/5' },
        { name: 'News', uri: 'radio://x?a=b' },
      ]);
  });

  it('drops junk rather than rendering a chip that plays nothing', () => {
    expect(parseFavorites([null, { name: 'x' }, { uri: 'y' }, { name: '', uri: 'z' },
      { name: 42, uri: 'u' }, { name: 'Good', uri: 'ok://1' }]))
      .toEqual([{ name: 'Good', uri: 'ok://1' }]);
    expect(parseFavorites('no separator here')).toEqual([]);
    expect(parseFavorites(undefined)).toEqual([]);
    expect(parseFavorites(7)).toEqual([]);
  });
});

describe('naming the Music Assistant player', () => {
  it('matches the entity name exactly, ignoring case and punctuation', () => {
    expect(matchMusicPlayer(PLAYERS, 'kitchen')?.id).toBe('ma_kitchen');
    expect(matchMusicPlayer(PLAYERS, 'Office-2')?.id).toBe('ma_office2');
  });

  it('never matches by prefix — the wrong room is worse than an error', () => {
    // "Office" must not quietly pick "Office 2", nor the other way round.
    expect(matchMusicPlayer(PLAYERS, 'Office')?.id).toBe('ma_office');
    expect(matchMusicPlayer(PLAYERS, 'Offi')).toBeNull();
  });

  it('answers null for nothing, not something', () => {
    expect(matchMusicPlayer(PLAYERS, '')).toBeNull();
    expect(matchMusicPlayer(undefined, 'Kitchen')).toBeNull();
  });

  it('sheds one trailing device-type word: "Office Sonos" finds "Office"', () => {
    // The live house: HA calls the entity "Office Sonos", MA calls the
    // player "Office" — every favorites tap resolved to the named error. A
    // *type* suffix is taxonomy, not identity, so this rung stays exact.
    expect(matchMusicPlayer(PLAYERS, 'Office Sonos')?.id).toBe('ma_office');
    expect(matchMusicPlayer(PLAYERS, 'Kitchen Speaker')?.id).toBe('ma_kitchen');
  });

  it('the suffix rung refuses to answer when the strip is ambiguous', () => {
    const twins = [
      { id: 'a', name: 'Office', available: true },
      { id: 'b', name: 'office', available: true },
    ];
    // Two players normalize to the stripped name: no guess, no match.
    expect(matchMusicPlayer(twins, 'Office Sonos')).toBeNull();
    // And a non-suffix word is never stripped: "Office North" is a place.
    expect(matchMusicPlayer(PLAYERS, 'Office North')).toBeNull();
  });
});

describe('when the chips appear', () => {
  it('renders a chip per favorite once Music Assistant answers', async () => {
    const row = mount(makeCtx());
    row.refresh(true);
    await flush();

    expect(row.root.hidden).toBe(false);
    expect(chips().map((c) => c.textContent)).toEqual(['Morning jazz', 'News']);
    expect(chips().map((c) => c.dataset.uri))
      .toEqual(['library://playlist/5', 'radio://station/npr']);
  });

  it('shows nothing for an empty favorites config', async () => {
    const ctx = makeCtx({ config: { favorites: [] } });
    const row = mount(ctx);
    row.refresh(true);
    await flush();

    expect(row.root.hidden).toBe(true);
    expect(chips()).toHaveLength(0);
    // And never even asks whether music exists — nothing to gate.
    expect(ctx.api.musicStatus).not.toHaveBeenCalled();
  });

  it('shows nothing in a house without Music Assistant', async () => {
    const row = mount(makeCtx({
      api: { musicStatus: vi.fn(() => Promise.resolve({ available: false })) },
    }));
    row.refresh(true);
    await flush();
    expect(row.root.hidden).toBe(true);
  });

  it('leaves when the player is active, and returns when it goes idle', async () => {
    const row = mount(makeCtx());
    row.refresh(true);
    await flush();
    expect(row.root.hidden).toBe(false);

    row.refresh(false);
    expect(row.root.hidden).toBe(true);

    row.refresh(true);
    expect(row.root.hidden).toBe(false);
  });
});

describe('tapping a chip', () => {
  it('fires the play endpoint at the matched Music Assistant player', async () => {
    const ctx = makeCtx();
    const row = mount(ctx);
    row.refresh(true);
    await flush();

    chips()[0].click();
    await flush();

    expect(ctx.api.musicPlay).toHaveBeenCalledWith('library://playlist/5', 'ma_kitchen');
    expect(ctx.notify).toHaveBeenCalledWith('Playing Morning jazz', 'info');
  });

  it('plays at the pinned player when the board named one', async () => {
    const ctx = makeCtx({ config: { music_player: 'ma_office' } });
    const row = mount(ctx);
    row.refresh(true);
    await flush();

    chips()[0].click();
    await flush();

    expect(ctx.api.musicPlayers).not.toHaveBeenCalled();
    expect(ctx.api.musicPlay).toHaveBeenCalledWith('library://playlist/5', 'ma_office');
  });

  it('names the mismatch when no player wears the entity name', async () => {
    const ctx = makeCtx({
      states: {
        'media_player.kitchen': {
          entity_id: 'media_player.kitchen',
          state: 'idle',
          attributes: { friendly_name: 'Kuche' },
        },
      },
    });
    const row = mount(ctx);
    row.refresh(true);
    await flush();

    chips()[0].click();
    await flush();

    expect(ctx.api.musicPlay).not.toHaveBeenCalled();
    expect(ctx.notify).toHaveBeenCalledWith(expect.stringContaining('Kuche'), 'error');
  });

  it('says the speaker is unavailable rather than playing into a wall', async () => {
    const ctx = makeCtx({
      states: {
        'media_player.kitchen': {
          entity_id: 'media_player.kitchen',
          state: 'unavailable',
          attributes: { friendly_name: 'Attic' },
        },
      },
    });
    const row = mount(ctx);
    row.refresh(true);
    await flush();

    chips()[0].click();
    await flush();

    expect(ctx.api.musicPlay).not.toHaveBeenCalled();
    expect(ctx.notify).toHaveBeenCalledWith(expect.stringContaining("isn't available"), 'error');
  });

  it('reports a refused play rather than looking like it worked', async () => {
    const ctx = makeCtx({ api: { musicPlay: vi.fn(() => Promise.reject(new Error('Nope'))) } });
    const row = mount(ctx);
    row.refresh(true);
    await flush();

    chips()[0].click();
    await flush();

    expect(ctx.notify).toHaveBeenCalledWith('Nope', 'error');
  });

  it('retries the player list on the next tap after a failed fetch', async () => {
    const musicPlayers = vi
      .fn()
      .mockImplementationOnce(() => Promise.reject(new Error('down')))
      .mockImplementation(() => Promise.resolve({ players: PLAYERS }));
    const ctx = makeCtx({ api: { musicPlayers } });
    const row = mount(ctx);
    row.refresh(true);
    await flush();

    chips()[0].click();
    await flush();
    expect(ctx.api.musicPlay).not.toHaveBeenCalled();
    expect(ctx.notify).toHaveBeenCalledWith('down', 'error');

    chips()[0].click();
    await flush();
    // A dead cached promise would fail every future tap for the mount's life.
    expect(ctx.api.musicPlay).toHaveBeenCalledWith('library://playlist/5', 'ma_kitchen');
  });
});
