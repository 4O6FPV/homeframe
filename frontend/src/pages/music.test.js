/**
 * The music face — the surface the whole Media tab can be.
 *
 * Four things here are worth more than the rest.
 *
 * A search on this house takes tens of seconds against cold providers, so
 * searches overlap: the one you typed first can land after the one you typed
 * second. A face that painted whichever finished last would show results for a
 * query nobody is looking at any more.
 *
 * A result must never just play *somewhere*. Eleven speakers means the room is
 * part of the request, so the rooms are standing chips — multi-selected,
 * `aria-pressed` — and the selection rides along with every play. Several rooms
 * are one request, not N: the server grouping them is the contract, and
 * play-to-each would give rooms drifting apart within a minute.
 *
 * The board's scope decides which chips *stand*, and deliberately does not
 * decide what you can group. "From any room you can group speakers or ungroup
 * speakers or play to the whole house" — so the rest of the house is one
 * disclosure away and the whole house is one button, on every board.
 *
 * And the face has to be able to BE a page. `ownsPage` is what a Media tab
 * authored as nothing but this asks, and getting it wrong either way is
 * visible: a card frame around a full-screen search box, or a tile with no
 * frame sitting in a grid of framed ones.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { HOUSE_AFTER_MS, _resetHealth, setHaConnected } from '../core/health.js';
import { setResting } from '../core/rest.js';
import { readRuntimeCss } from '../../tools/runtime-css.mjs';
import musicWidget, {
  createMusicFace,
  groupingNote,
  initialSelection,
  KIND_LABELS,
  orderPlayers,
  ownsPage,
  partitionPlayers,
  subtitleFor,
} from './music.js';
import { createRoomChip } from './music/room-chip.js';
import { setMusicAccess } from '../core/music-access.js';

const PLAYERS = [
  { id: 'ma-kitchen', name: 'Kitchen', available: true, playing: false },
  { id: 'ma-living', name: 'Living Room', available: true, playing: true },
  { id: 'ma-office', name: 'Office', available: true, playing: false },
  { id: 'ma-bedroom', name: 'Bedroom', available: true, playing: false },
  { id: 'ma-attic', name: 'Attic', available: false, playing: false },
];

const TRACKS = {
  results: {
    tracks: [
      { uri: 'sp://t/1', name: 'Birdland', kind: 'track',
        artist: 'Weather Report', album: 'Heavy Weather', image: null },
    ],
  },
};

/** The live house's names: HA says "Kitchen speaker", MA says "Kitchen". */
const STATES = {
  'media_player.kitchen': { state: 'idle', attributes: { friendly_name: 'Kitchen speaker' } },
  'media_player.living_room': { state: 'playing', attributes: { friendly_name: 'Living Room' } },
  'media_player.office_sonos': { state: 'idle', attributes: { friendly_name: 'Office Sonos' } },
  'media_player.bedroom': { state: 'idle', attributes: { friendly_name: 'Bedroom speaker' } },
};

function ctxWith({ dashboard = null, api = {}, states = STATES } = {}) {
  return {
    states,
    dashboard,
    api: {
      musicSearch: vi.fn(() => Promise.resolve(TRACKS)),
      musicPlayers: vi.fn(() => Promise.resolve({ players: PLAYERS })),
      musicPlay: vi.fn(() => Promise.resolve({ ok: true })),
      ...api,
    },
    notify: vi.fn(),
  };
}

/** Mount the face the way the runtime does, and let the players land. */
async function mount(ctx, options = {}) {
  const face = createMusicFace(ctx, options);
  document.body.appendChild(face.root);
  await vi.runAllTimersAsync();
  return face;
}

const results = () => [...document.querySelectorAll('.hd-result')];
const note = () => document.querySelector('.hd-search__note')?.textContent ?? '';
const chips = (scope = '') =>
  [...document.querySelectorAll(`${scope} .hd-roomchip[data-player]`)];
const chip = (playerId) => document.querySelector(`.hd-roomchip[data-player="${playerId}"]`);
const pressed = () =>
  chips().filter((c) => c.getAttribute('aria-pressed') === 'true').map((c) => c.dataset.player);
const house = () => document.querySelector('.hd-roomchip--house');
const more = () => document.querySelector('.hd-roomchip--more');
const restRow = () => document.querySelector('.hd-musicface__rooms--rest');

async function type(face, text) {
  face._field.value = text;
  face._field.dispatchEvent(new Event('input', { bubbles: true }));
  await vi.runAllTimersAsync();
}

beforeEach(() => {
  document.body.replaceChildren();
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
  // The saver's word is module state (core/rest.js); a test that put the
  // panel to rest must not leave the next one asleep.
  setResting(false);
});

// --- pure helpers ---------------------------------------------------------

describe('reading a result', () => {
  it('gives a track its artist and its album', () => {
    expect(subtitleFor({ kind: 'track', artist: 'Weather Report', album: 'Heavy Weather' }))
      .toBe('Weather Report · Heavy Weather');
  });

  it('does not repeat itself when the two are the same', () => {
    // A self-titled album otherwise reads "Weather Report · Weather Report".
    expect(subtitleFor({ kind: 'track', artist: 'Weather Report', album: 'Weather Report' }))
      .toBe('Weather Report');
  });

  it('says nothing under a playlist', () => {
    expect(subtitleFor({ kind: 'playlist', artist: 'Smooth Jazz Chill', album: '' })).toBe('');
  });

  it('isolates a right-to-left artist from the album beside it', () => {
    expect(subtitleFor({ kind: 'track', artist: 'فرقة النور 2', album: 'Live' }))
      .toBe('\u2068فرقة النور 2\u2069 · Live');
  });
});

describe('right-to-left room names', () => {
  it('isolates each room in the group sentence', () => {
    expect(groupingNote(['Kitchen', 'غرفة المعيشة 2'], 4))
      .toBe('Kitchen + \u2068غرفة المعيشة 2\u2069 will play as one group');
  });

  it('gives a room chip\'s name its own direction and isolates it in the spoken label', () => {
    const chip = createRoomChip({ key: 'player', id: 'ma-salon', onClick: () => {} });
    chip.paint({ name: 'غرفة المعيشة 2', playing: true });
    expect(chip.root.querySelector('.hd-roomchip__name').getAttribute('dir')).toBe('auto');
    expect(chip.root.getAttribute('aria-label')).toBe('\u2068غرفة المعيشة 2\u2069, playing');
  });
});

describe('ordering the speakers', () => {
  it('offers somewhere already playing first', () => {
    expect(orderPlayers(PLAYERS)[0].id).toBe('ma-living');
  });

  it('leaves out a speaker that cannot be reached', () => {
    expect(orderPlayers(PLAYERS).map((p) => p.id)).not.toContain('ma-attic');
  });

  it('survives being asked before the players have arrived', () => {
    expect(orderPlayers(undefined)).toEqual([]);
  });
});

describe('splitting the house into the board’s rooms and the rest', () => {
  it('puts the board’s rooms first, in the order the board authored them', () => {
    // Not alphabetical and not "whoever is playing": the first entry is the
    // room the panel hangs in, and it is the default selection.
    const split = partitionPlayers(
      PLAYERS, ['media_player.kitchen', 'media_player.living_room'], STATES,
    );
    expect(split.scoped.map((p) => p.id)).toEqual(['ma-kitchen', 'ma-living']);
  });

  it('keeps every other speaker reachable rather than hiding it', () => {
    // Scope decides what stands, never what you may group.
    const split = partitionPlayers(PLAYERS, ['media_player.kitchen'], STATES);
    expect(split.rest.map((p) => p.id)).toEqual(
      expect.arrayContaining(['ma-living', 'ma-office', 'ma-bedroom']),
    );
    expect(split.rest.map((p) => p.id)).not.toContain('ma-kitchen');
  });

  it('bridges the two name-spaces through a device-type suffix', () => {
    // The live house: HA's entity is "Office Sonos", MA's player is "Office".
    const split = partitionPlayers(PLAYERS, ['media_player.office_sonos'], STATES);
    expect(split.scoped.map((p) => p.id)).toEqual(['ma-office']);
  });

  it('names a scoped speaker Music Assistant has never heard of', () => {
    // An authoring mistake that must not read as a missing chip.
    const split = partitionPlayers(PLAYERS, ['media_player.garage'], STATES);
    expect(split.scoped).toEqual([]);
    expect(split.missing).toEqual(['media_player.garage']);
  });

  it('gives an unscoped board the whole house, which is the old behaviour', () => {
    const split = partitionPlayers(PLAYERS, [], STATES);
    expect(split.scoped).toHaveLength(4);
    expect(split.rest).toEqual([]);
  });

  it('keeps an unreachable speaker as the board’s own room, but not in the picker', () => {
    // Field correction: Music Assistant reports an idle Sonos as
    // `available: false`, so dropping it entirely made the desk panel accuse
    // its own board of naming a speaker the server "does not have" — about a
    // speaker sitting in the server's list. A board's declared room stays its
    // room; offering a dead speaker in the general picker is still noise.
    const split = partitionPlayers(PLAYERS, ['media_player.attic'], STATES);
    expect(split.scoped.map((p) => p.id)).toEqual(['ma-attic']);
    expect(split.missing).toEqual([]);
    expect(split.rest.map((p) => p.id)).not.toContain('ma-attic');
  });
});

describe('which room starts pressed', () => {
  const split = (ids) => partitionPlayers(PLAYERS, ids, STATES);

  it('is the board’s first room', () => {
    expect(initialSelection(split(['media_player.kitchen', 'media_player.living_room'])))
      .toBe('ma-kitchen');
  });

  it('is the board’s first room even when another of its rooms is playing', () => {
    // The room you are standing in is not a heuristic. A kitchen panel whose
    // living room is on must still target the kitchen when somebody presses
    // play on it.
    expect(initialSelection(split(['media_player.kitchen', 'media_player.living_room'])))
      .toBe('ma-kitchen');
  });

  it('falls back to the room playing only on a board that named nothing', () => {
    // No scope, no room identity — "already playing" is the only signal left.
    expect(initialSelection(split([]))).toBe('ma-living');
  });

  it('is the named room when a screen opened from one', () => {
    expect(initialSelection(split([]), 'Kitchen')).toBe('ma-kitchen');
  });

  it('selects NOTHING when the named room matches no speaker', () => {
    // The audited bug: "Garage" matched nothing and the old fallback pressed
    // the first alphabetical room in the house — the office panel opened with
    // "✓ Bedroom" pressed and one tap started music in somebody else's
    // room. No guess beats a wrong room.
    expect(initialSelection(split([]), 'Garage')).toBeNull();
  });

  it('reaches outside the scope for a named room', () => {
    // The player screen for a speaker this board does not own still opens with
    // that speaker pressed — it is the room you are looking at.
    expect(initialSelection(split(['media_player.kitchen']), 'Bedroom')).toBe('ma-bedroom');
  });

  it('presses nothing at all when there are no speakers', () => {
    expect(initialSelection({ scoped: [], rest: [] })).toBeNull();
  });
});

describe('the grouping note', () => {
  it('never sits blank while rooms exist', () => {
    expect(groupingNote([], 3)).toBe('Pick at least one room');
  });

  it('explains what picking a second room would do', () => {
    expect(groupingNote(['Kitchen'], 4)).toContain('synced group');
  });

  it('names the group', () => {
    expect(groupingNote(['Kitchen', 'Living Room'], 4)).toBe(
      'Kitchen + Living Room will play as one group',
    );
  });

  it('calls the whole house the whole house', () => {
    expect(groupingNote(['A', 'B', 'C'], 3)).toContain('whole house');
  });
});

describe('whether the face owns its page', () => {
  const board = (widgets) => ({ pages: [{ id: 'media', widgets }] });

  it('owns a page that is nothing but it', () => {
    expect(ownsPage(board([{ id: 'w1', type: 'music' }]), 'media', 'w1')).toBe(true);
  });

  it('still owns it beside the chrome the tab is reached by', () => {
    // A tab strip is furniture, not a card sharing the page.
    expect(ownsPage(
      board([{ id: 'tabs', type: 'tabs' }, { id: 'w1', type: 'music' }]), 'media', 'w1',
    )).toBe(true);
  });

  it('does not own a page it shares with a card', () => {
    expect(ownsPage(
      board([{ id: 'w1', type: 'music' }, { id: 'w2', type: 'light' }]), 'media', 'w1',
    )).toBe(false);
  });

  it('answers no rather than throwing on a board it is not in', () => {
    expect(ownsPage(null, 'media', 'w1')).toBe(false);
    expect(ownsPage(board([]), 'media', 'w1')).toBe(false);
  });
});

// --- the face -------------------------------------------------------------

describe('searching', () => {
  it('does not search for a single letter', async () => {
    // One letter matches everything and costs a slow round trip to say so.
    const ctx = ctxWith();
    const face = await mount(ctx);
    await type(face, 'j');
    expect(ctx.api.musicSearch).not.toHaveBeenCalled();
  });

  it('searches once for a burst of typing', async () => {
    const ctx = ctxWith();
    const face = await mount(ctx);
    face._field.value = 'ja';
    face._field.dispatchEvent(new Event('input', { bubbles: true }));
    face._field.value = 'jaz';
    face._field.dispatchEvent(new Event('input', { bubbles: true }));
    await type(face, 'jazz');
    expect(ctx.api.musicSearch).toHaveBeenCalledTimes(1);
    expect(ctx.api.musicSearch).toHaveBeenCalledWith('jazz');
  });

  it('lists art, title and artist under a heading a person recognises', async () => {
    const face = await mount(ctxWith());
    await type(face, 'birdland');

    expect(results()).toHaveLength(1);
    expect(results()[0].textContent).toContain('Birdland');
    expect(results()[0].textContent).toContain('Weather Report · Heavy Weather');
    expect(results()[0].querySelector('.hd-result__art')).not.toBeNull();
    expect(results()[0].querySelector('.hd-result__go').textContent).toBe('Play');
    expect(document.body.textContent).toContain(KIND_LABELS.tracks);
  });

  it('a row is two controls side by side, never one inside the other (WCAG 4.1.2)', async () => {
    const face = await mount(ctxWith());
    await type(face, 'birdland');
    const row = results()[0];
    const buttons = [...row.querySelectorAll('button')];
    expect(buttons.map((b) => b.className)).toEqual(['hd-result__hit', 'hd-result__more']);
    // No control holds another, and each says what it does.
    for (const b of buttons) expect(b.querySelector('button, [tabindex], a[href], input')).toBeNull();
    expect(buttons[0].getAttribute('aria-label')).toMatch(/^Play /);
    expect(buttons[1].getAttribute('aria-label')).toMatch(/^Options for /);
    // A key on the row's play is the row's click: it plays.
    buttons[0].click();
    await vi.advanceTimersByTimeAsync(0);
    expect(row.dataset.state).toBeTruthy();
  });

  it('a cover that fails to load becomes the blank face, not a broken image', async () => {
    /* USER-REPORTED: "on media we aren't loading all album art covers".
     * Measured on the kitchen wall: 37 covers, 29 loaded, 8 failed — some to a
     * provider's own fallback logo on a host the panel cannot reach, one to a
     * CDN URL that 404s. `item.image` comes from whichever provider indexed the
     * track, so a proportion of it will always be dead; that is a permanent
     * condition to render well, not a fault to fix upstream once. With no error
     * path the browser draws its broken-image glyph and the shelf reads as
     * half-loaded. */
    // The shared fixture has no artwork, and a result with none never had an
    // <img> to fail — so this needs one that does.
    const withArt = {
      results: {
        tracks: [{
          uri: 'sp://t/1', name: 'Birdland', kind: 'track',
          artist: 'Weather Report', album: 'Heavy Weather',
          image: 'http://192.0.2.71:8080/logo.png',
        }],
      },
    };
    const face = await mount(ctxWith({
      api: { musicSearch: vi.fn(() => Promise.resolve(withArt)) },
    }));
    await type(face, 'birdland');

    const art = results()[0].querySelector('img.hd-result__art');
    expect(art, 'the fixture result should start with a real <img>').not.toBeNull();

    art.dispatchEvent(new Event('error'));

    expect(results()[0].querySelector('img.hd-result__art')).toBeNull();
    const blank = results()[0].querySelector('.hd-result__art--blank');
    expect(blank, 'a failed cover should fall back to the blank face').not.toBeNull();
    // Still one piece of art in the row, in the same slot — not a hole.
    expect(results()[0].querySelectorAll('.hd-result__art')).toHaveLength(1);
  });

  it('answers on the row that was pressed, not only at the top of the card', async () => {
    /* USER-REPORTED: "pressing an album cover doesn't do anything the screen
     * just shrinks and then gets bigger." The press landed and `play` ran — the
     * shrink and grow is the press affordance — but the outcome went to a note
     * measured at y=351 on a 1080-tall panel, hundreds of pixels above the
     * shelf a finger is on. */
    const face = await mount(ctxWith());
    await type(face, 'birdland');
    const row = results()[0];
    expect(row.querySelector('.hd-result__go').textContent).toBe('Play');

    row.click();
    await Promise.resolve();
    await Promise.resolve();

    expect(row.querySelector('.hd-result__go').textContent).toMatch(/playing/i);
    expect(row.dataset.state).toBe('ok');
  });

  it('leaves the failure on the row, so the same press is not invited again', async () => {
    const face = await mount(ctxWith({
      api: { musicPlay: vi.fn(() => Promise.reject(new Error('Speaker unreachable'))) },
    }));
    await type(face, 'birdland');
    const row = results()[0];

    row.click();
    await Promise.resolve();
    await Promise.resolve();

    expect(row.querySelector('.hd-result__go').textContent).toBe('Speaker unreachable');
    expect(row.dataset.state).toBe('error');
    // And the note still carries it, so a live region announces it once.
    expect(note()).toContain('Speaker unreachable');
  });

  it('the stand-in wears the record\'s own colour, the same one every time', async () => {
    /* A shelf of album art with gray holes in it reads as broken, and the holes
     * are permanent — some of this library has no artwork, and some of what it
     * has points at a host the panel cannot reach. Deterministic on purpose: a
     * random hue per render would make the shelf flicker on every repaint,
     * which is the whole subject of this session. */
    const withoutArt = {
      results: {
        tracks: [{ uri: 'sp://t/1', name: 'Birdland', kind: 'track', artist: 'Weather Report', image: null }],
      },
    };
    const face = await mount(ctxWith({
      api: { musicSearch: vi.fn(() => Promise.resolve(withoutArt)) },
    }));
    await type(face, 'birdland');

    const art = results()[0].querySelector('.hd-result__art--blank');
    expect(art, 'a result with no picture should get the stand-in').not.toBeNull();
    expect(art.querySelector('.hd-result__initial').textContent).toBe('B');
    const hue = art.style.getPropertyValue('--art-hue');
    expect(hue, 'the tile should carry a hue derived from the title').not.toBe('');

    // Render it again: same record, same color.
    const second = await mount(ctxWith({
      api: { musicSearch: vi.fn(() => Promise.resolve(withoutArt)) },
    }));
    await type(second, 'birdland');
    expect(results().at(-1).querySelector('.hd-result__art--blank').style
      .getPropertyValue('--art-hue')).toBe(hue);
  });

  it('says so plainly when there is nothing', async () => {
    const face = await mount(ctxWith({ api: { musicSearch: vi.fn(() => Promise.resolve({ results: {} })) } }));
    await type(face, 'asdfgh');
    expect(note()).toContain('Nothing found');
  });

  it('keeps the old results up when a search fails', async () => {
    // Old results are more useful than none, and a failed search here is
    // usually transient — the music server restarts for updates.
    const musicSearch = vi.fn(() => Promise.resolve(TRACKS));
    const face = await mount(ctxWith({ api: { musicSearch } }));
    await type(face, 'birdland');
    expect(results()).toHaveLength(1);

    musicSearch.mockRejectedValueOnce(new Error('Could not reach Music Assistant'));
    await type(face, 'birdlands');

    expect(results()).toHaveLength(1);
    expect(note()).toContain('Could not reach');
  });

  it('ignores a slow search that finished after a newer one', async () => {
    let resolveFirst;
    const musicSearch = vi
      .fn()
      .mockImplementationOnce(() => new Promise((resolve) => { resolveFirst = resolve; }))
      .mockImplementationOnce(() => Promise.resolve(TRACKS));

    const face = await mount(ctxWith({ api: { musicSearch } }));
    await type(face, 'slow one');
    await type(face, 'birdland');
    expect(results()[0].textContent).toContain('Birdland');

    resolveFirst({ results: { tracks: [{ uri: 'x', name: 'Stale', kind: 'track' }] } });
    await vi.runAllTimersAsync();

    expect(results()[0].textContent).toContain('Birdland');
    expect(document.body.textContent).not.toContain('Stale');
  });

  it('offers a way in before anything is typed, rather than an empty page', async () => {
    await mount(ctxWith());
    expect(document.querySelector('.hd-musicface__empty').hidden).toBe(false);
    expect(document.body.textContent).toContain('Search the library');
  });

  it('drops the invitation once there are results', async () => {
    const face = await mount(ctxWith());
    await type(face, 'birdland');
    expect(document.querySelector('.hd-musicface__empty').hidden).toBe(true);
  });

  it('does not paint into a face that has been torn down', async () => {
    // A search in flight when the panel navigates away would otherwise write
    // into detached DOM, and on a wall that is a leak nobody notices.
    let resolveSearch;
    const face = await mount(ctxWith({
      api: { musicSearch: vi.fn(() => new Promise((resolve) => { resolveSearch = resolve; })) },
    }));
    await type(face, 'birdland');

    face.destroy();
    face.root.remove();
    resolveSearch(TRACKS);
    await vi.runAllTimersAsync();

    expect(document.querySelectorAll('.hd-result')).toHaveLength(0);
  });
});

describe('the room chips', () => {
  const KITCHEN_BOARD = { media_players: ['media_player.kitchen', 'media_player.living_room'] };

  it('stand under the search box without anything being opened', async () => {
    // The whole point: no hunting through a sheet to reach search or rooms.
    await mount(ctxWith({ dashboard: KITCHEN_BOARD }));
    expect(chips('.hd-musicface__rooms').length).toBeGreaterThan(0);
    for (const c of chips()) expect(c.getAttribute('aria-pressed')).toMatch(/^(true|false)$/);
  });

  it('show the board’s rooms standing and the rest folded away', async () => {
    await mount(ctxWith({ dashboard: KITCHEN_BOARD }));
    const standing = [...document.querySelectorAll(
      '.hd-musicface__rooms:not(.hd-musicface__rooms--rest) .hd-roomchip',
    )];
    expect(standing.map((c) => c.dataset.player)).toEqual(['ma-kitchen', 'ma-living']);
    expect(restRow().hidden).toBe(true);
  });

  it('start with the board’s first room pressed and narrate the grouping', async () => {
    await mount(ctxWith({ dashboard: KITCHEN_BOARD }));
    expect(pressed()).toEqual(['ma-kitchen']);
    expect(note()).toContain('One room selected');
    expect(note()).toContain('synced group');
  });

  it('toggle on and off, several at a time', async () => {
    await mount(ctxWith({ dashboard: KITCHEN_BOARD }));

    chip('ma-living').click();
    expect(pressed().sort()).toEqual(['ma-kitchen', 'ma-living']);
    expect(note()).toContain('as one group');

    chip('ma-kitchen').click();
    expect(pressed()).toEqual(['ma-living']);

    chip('ma-living').click();
    expect(pressed()).toEqual([]);
    expect(note()).toContain('Pick at least one room');
  });

  it('name a scoped speaker Music Assistant has never heard of', async () => {
    // Silently survivable is the worst kind of authoring mistake: without
    // this the chip is simply absent and the board looks deliberate.
    await mount(ctxWith({
      dashboard: { media_players: ['media_player.kitchen', 'media_player.garage'] },
    }));
    const said = document.querySelector('.hd-musicface__missing');
    expect(said.hidden).toBe(false);
    expect(said.textContent).toContain('media_player.garage');
    // …and the speakers it DID find still work.
    expect(pressed()).toEqual(['ma-kitchen']);
  });

  it('say nothing when every scoped speaker was found', async () => {
    await mount(ctxWith({ dashboard: KITCHEN_BOARD }));
    expect(document.querySelector('.hd-musicface__missing').hidden).toBe(true);
  });

  it('say when no speakers came back at all', async () => {
    await mount(ctxWith({ api: { musicPlayers: vi.fn(() => Promise.reject(new Error('down'))) } }));
    expect(chips()).toHaveLength(0);
    expect(document.body.textContent).toContain('No speakers available');
  });

  it('re-mark a room that started playing without losing the selection', async () => {
    // Music Assistant's ids are its own (a Sonos RINCON here), and the board
    // speaks entity ids; the bridge is `entityFor`. Looking the state up by
    // the MA id is what left the eyebrow reading "Nothing playing in Kitchen"
    // while the kitchen played — this only ever passed with an id that
    // happened to be an entity id.
    const players = [{ id: 'RINCON_74CA60A61B5A01400', name: 'Kitchen', available: true, playing: false }];
    const face = await mount(ctxWith({
      dashboard: { media_players: ['media_player.kitchen'] },
      states: { 'media_player.kitchen': { state: 'idle', attributes: { friendly_name: 'Kitchen' } } },
      api: { musicPlayers: vi.fn(() => Promise.resolve({ players })) },
    }));
    expect(pressed()).toEqual(['RINCON_74CA60A61B5A01400']);

    face.update(
      { 'media_player.kitchen': { state: 'playing', attributes: { friendly_name: 'Kitchen' } } },
      ['media_player.kitchen'],
    );
    expect(chip('RINCON_74CA60A61B5A01400').textContent).toContain('Playing');
    expect(pressed()).toEqual(['RINCON_74CA60A61B5A01400']);
    expect(face.root.querySelector('.hd-musicstart__eyebrow').textContent).toBe('Playing in Kitchen');
  });

  it('re-mark a buffering room as playing too', async () => {
    // Batch 1a: the chip's mark is a phase. A speaker that has been asked
    // for a track and is fetching it is not idle, and a chip that says
    // nothing is on for that second is the flicker nobody can explain.
    const players = [{ id: 'RINCON_74CA60A61B5A01400', name: 'Kitchen', available: true, playing: false }];
    const face = await mount(ctxWith({
      dashboard: { media_players: ['media_player.kitchen'] },
      states: { 'media_player.kitchen': { state: 'idle', attributes: { friendly_name: 'Kitchen' } } },
      api: { musicPlayers: vi.fn(() => Promise.resolve({ players })) },
    }));

    face.update(
      { 'media_player.kitchen': { state: 'buffering', attributes: { friendly_name: 'Kitchen' } } },
      ['media_player.kitchen'],
    );
    expect(chip('RINCON_74CA60A61B5A01400').textContent).toContain('Playing');
  });

  it('say why when Music Assistant is not answering, and keep asking', async () => {
    /* With the server down the tab read NO SPEAKERS AVAILABLE over a blank
     * card and never said why. The backend's reason rides the error now
     * (api.js), and the face says it — then retries with backoff while the
     * tab is open, so the chips arrive without anybody leaving and coming
     * back. Mounted by hand rather than through `mount()`: that helper runs
     * every timer to exhaustion, and a retry that keeps rescheduling has no
     * exhaustion. */
    const down = Object.assign(new Error('Could not reach Music Assistant'), { code: 'not_connected' });
    const musicPlayers = vi.fn(() => Promise.reject(down));
    const ctx = ctxWith({ api: { musicPlayers } });
    const face = createMusicFace(ctx);
    document.body.appendChild(face.root);
    await face._loaded;

    expect(chips()).toHaveLength(0);
    expect(note()).toBe('Could not reach Music Assistant');
    expect(document.querySelector('.hd-search__note').dataset.tone).toBe('error');
    expect(face.root.querySelector('.hd-musicstart__eyebrow').textContent)
      .toBe('Could not reach Music Assistant');

    // The server comes back: the first retry (5 s) finds it.
    musicPlayers.mockImplementation(() => Promise.resolve({ players: PLAYERS }));
    await vi.advanceTimersByTimeAsync(5000);
    expect(chips().length).toBeGreaterThan(0);
    expect(note()).not.toContain('Could not reach');
    face.destroy();
  });

  it('say nothing about a house that simply has no Music Assistant', async () => {
    // A 503 not_configured is the unconfigured default, not an outage.
    const unconfigured = Object.assign(new Error('Music Assistant is not configured'), { code: 'not_configured' });
    await mount(ctxWith({ api: { musicPlayers: vi.fn(() => Promise.reject(unconfigured)) } }));
    expect(chips()).toHaveLength(0);
    expect(note()).not.toContain('not configured');
    expect(document.querySelector('.hd-search__note').dataset.tone).not.toBe('error');
  });
});

describe('grouping beyond the board’s scope', () => {
  const OFFICE_BOARD = { media_players: ['media_player.office_sonos'] };

  it('offers the rest of the house behind one disclosure', async () => {
    await mount(ctxWith({ dashboard: OFFICE_BOARD }));
    expect(restRow().hidden).toBe(true);
    expect(more().textContent).toContain('More rooms');

    more().click();
    expect(restRow().hidden).toBe(false);
    expect([...restRow().querySelectorAll('.hd-roomchip')].map((c) => c.dataset.player))
      .toEqual(expect.arrayContaining(['ma-kitchen', 'ma-living', 'ma-bedroom']));
  });

  it('lets an out-of-scope room join the group', async () => {
    // "From any room you can group speakers." The office board plays to the
    // office and the kitchen without the kitchen being the office's business.
    const ctx = ctxWith({ dashboard: OFFICE_BOARD });
    const face = await mount(ctx);
    more().click();
    chip('ma-kitchen').click();
    await type(face, 'birdland');
    results()[0].click();
    await vi.runAllTimersAsync();

    expect(ctx.api.musicPlay).toHaveBeenCalledWith('sp://t/1', ['ma-office', 'ma-kitchen']);
  });

  it('plays to the whole house in one press', async () => {
    const ctx = ctxWith({ dashboard: OFFICE_BOARD });
    const face = await mount(ctx);
    house().click();

    expect(house().getAttribute('aria-pressed')).toBe('true');
    expect(pressed()).toHaveLength(4);
    expect(note()).toContain('whole house');

    await type(face, 'birdland');
    results()[0].click();
    await vi.runAllTimersAsync();
    // One request, and the board's own room leads it.
    expect(ctx.api.musicPlay).toHaveBeenCalledTimes(1);
    expect(ctx.api.musicPlay.mock.calls[0][1]).toHaveLength(4);
    expect(ctx.api.musicPlay.mock.calls[0][1][0]).toBe('ma-office');
  });

  it('gives the room back when the whole house is pressed again', async () => {
    await mount(ctxWith({ dashboard: OFFICE_BOARD }));
    house().click();
    house().click();
    expect(pressed()).toEqual(['ma-office']);
    expect(house().getAttribute('aria-pressed')).toBe('false');
  });

  it('offers no disclosure when the board already has the house', async () => {
    await mount(ctxWith({ dashboard: null }));
    expect(more().hidden).toBe(true);
  });
});

describe('playing something', () => {
  const KITCHEN_BOARD = { media_players: ['media_player.kitchen', 'media_player.living_room'] };

  async function open(dashboard = KITCHEN_BOARD, api = {}) {
    const ctx = ctxWith({ dashboard, api });
    const face = await mount(ctx);
    await type(face, 'birdland');
    return { ctx, face };
  }

  it('plays to the selected room, as a list the server can group', async () => {
    const { ctx } = await open();
    results()[0].click();
    await vi.runAllTimersAsync();

    // Always the list form — one entry plays plainly, several group. The
    // payload shape is the contract with /api/music/play.
    expect(ctx.api.musicPlay).toHaveBeenCalledWith('sp://t/1', ['ma-kitchen']);
    expect(note()).toContain('Kitchen');
  });

  it('plays several selected rooms in one request, never one each', async () => {
    const { ctx } = await open();
    chip('ma-living').click();
    results()[0].click();
    await vi.runAllTimersAsync();

    expect(ctx.api.musicPlay).toHaveBeenCalledTimes(1);
    expect(ctx.api.musicPlay).toHaveBeenCalledWith('sp://t/1', ['ma-kitchen', 'ma-living']);
    expect(note()).toContain('Kitchen + Living Room');
  });

  it('refuses to play into no room at all', async () => {
    const { ctx } = await open();
    chip('ma-kitchen').click();
    results()[0].click();

    expect(ctx.api.musicPlay).not.toHaveBeenCalled();
    expect(note()).toContain('Pick a room');
  });

  it('says so when the room list could not be fetched', async () => {
    const { ctx } = await open(KITCHEN_BOARD, {
      musicPlayers: vi.fn(() => Promise.reject(new Error('down'))),
    });
    results()[0].click();

    expect(ctx.api.musicPlay).not.toHaveBeenCalled();
    expect(note()).toContain('No speakers available');
  });

  it('reports a refused play rather than looking like it worked', async () => {
    await open(KITCHEN_BOARD, { musicPlay: vi.fn(() => Promise.reject(new Error('Nope'))) });
    results()[0].click();
    await vi.runAllTimersAsync();

    expect(note()).toContain('Nope');
  });
});

// --- the widget -----------------------------------------------------------

describe('the widget', () => {
  it('renders the face into a card', async () => {
    const ctx = { ...ctxWith(), widgetId: 'w1', pageId: 'media' };
    const root = musicWidget.render(ctx);
    document.body.appendChild(root);
    await vi.runAllTimersAsync();
    expect(root.querySelector('.hd-musicface')).not.toBeNull();
    expect(root.querySelector('.hd-search__field')).not.toBeNull();
    root._destroy();
  });

  it('goes full-bleed when it is the only thing on its page', async () => {
    const ctx = {
      ...ctxWith({ dashboard: {
        media_players: ['media_player.kitchen'],
        pages: [{ id: 'media', widgets: [{ id: 'w1', type: 'music' }, { id: 't', type: 'tabs' }] }],
      } }),
      widgetId: 'w1',
      pageId: 'media',
    };
    const root = musicWidget.render(ctx);
    document.body.appendChild(root);
    await vi.runAllTimersAsync();
    expect(root.dataset.ownPage).toBe('true');
    root._destroy();
  });

  it('keeps its card frame when it shares the page', async () => {
    const ctx = {
      ...ctxWith({ dashboard: {
        pages: [{ id: 'media', widgets: [{ id: 'w1', type: 'music' }, { id: 'w2', type: 'light' }] }],
      } }),
      widgetId: 'w1',
      pageId: 'media',
    };
    const root = musicWidget.render(ctx);
    document.body.appendChild(root);
    await vi.runAllTimersAsync();
    expect(root.dataset.ownPage).toBe('false');
    root._destroy();
  });

  it('stands still under the saver and repays one update on wake', async () => {
    /* `watchesEverything` puts the face in every state flush, and the Media
     * tab is where a kitchen rests. Under the saver that was a repaint per
     * batch into a canvas nobody could see; a resting face now only
     * remembers, and paints once on wake from the last batch it was handed. */
    const ctx = { ...ctxWith(), widgetId: 'w1', pageId: 'media' };
    const root = musicWidget.render(ctx);
    document.body.appendChild(root);
    await vi.runAllTimersAsync();
    const update = vi.spyOn(root._face, 'update');

    setResting(true);
    musicWidget.update(root, ctx);
    const later = { ...ctx, states: { ...ctx.states } };
    musicWidget.update(root, later);
    expect(update).not.toHaveBeenCalled();

    setResting(false);
    expect(update).toHaveBeenCalledTimes(1);
    expect(update).toHaveBeenLastCalledWith(later.states, []);

    // Awake, every batch reaches the face as it always did.
    musicWidget.update(root, ctx);
    expect(update).toHaveBeenCalledTimes(2);
    // A rest that missed nothing repays nothing.
    setResting(true);
    setResting(false);
    expect(update).toHaveBeenCalledTimes(2);

    // A widget that has left the page owes no repaint.
    root._destroy();
    setResting(true);
    musicWidget.update(root, ctx);
    setResting(false);
    expect(update).toHaveBeenCalledTimes(2);
  });

  it('is authorable as a page, not as a tile', () => {
    // Authoring this at tile size is almost never what somebody means.
    expect(musicWidget.defaultSize.w).toBeGreaterThanOrEqual(12);
    expect(musicWidget.defaultSize.h).toBeGreaterThanOrEqual(8);
  });

  it('renders in the builder canvas, where there is no api at all', async () => {
    /* Live probe of the Living Room editor: `ctx.api` is absent in the
     * builder's WidgetHost context, and loadPlayers dereferenced it without
     * the guard its sibling loadShelves carries — a synchronous throw before
     * any .catch, so every board with a music widget said "Music failed to
     * render". */
    const ctx = {
      states: STATES, dashboard: null, notify: vi.fn(),
      widgetId: 'w1', pageId: 'media', mode: 'builder',
    };
    let root;
    expect(() => {
      root = musicWidget.render(ctx);
    }).not.toThrow();
    document.body.appendChild(root);
    await vi.runAllTimersAsync();
    // The face stands, honestly empty: the search prompt, no shelf headings.
    expect(root.querySelector('.hd-musicface')).not.toBeNull();
    root._destroy();
  });
});

describe('a quiet speaker is still the room (live regression)', () => {
  // Measured on the desk wall: Music Assistant reported Office and Kitchen with
  // `available: false` while idle, so `orderPlayers` dropped them and the face
  // told the user the board named a speaker "Music Assistant does not have" —
  // about a speaker sitting in the server's own list.
  const PLAYERS = [
    { id: 'ma_office', name: 'Office', available: false, playing: false },
    { id: 'ma_kitchen', name: 'Kitchen', available: false, playing: false },
    { id: 'ma_living', name: 'Living Room', available: true, playing: false },
    { id: 'ma_whole', name: 'Whole House', available: true, playing: false },
  ];
  const states = {
    'media_player.office': {
      entity_id: 'media_player.office', state: 'idle',
      attributes: { friendly_name: 'Office' },
    },
  };

  it('keeps the room and does not call it missing', () => {
    const out = partitionPlayers(PLAYERS, ['media_player.office'], states);
    expect(out.missing).toEqual([]);
    expect(out.scoped.map((p) => p.id)).toEqual(['ma_office']);
  });

  it('still reports a speaker the server genuinely has never heard of', () => {
    const out = partitionPlayers(PLAYERS, ['media_player.garage'], {});
    expect(out.missing).toEqual(['media_player.garage']);
  });
});

describe('the tab opens ready to play, not asking a question', () => {
  /* "on media I'd prefer to even just have suggestions loaded have it ready to
   * play etc just like music assistant ... a list of playlists or songs already
   * etc make it easy."
   *
   * The face used to mount showing an empty search box and a prompt. These pin
   * the shelves — and, as much, the three ways they must decline. */
  const SHELVES = {
    shelves: {
      recent: [{ uri: 'library://track/9', name: 'Bloom', kind: 'tracks', artists: ['Odesza'] }],
      playlists: [
        { uri: 'library://playlist/4', name: '500 Random tracks (from library)', kind: 'playlists' },
        { uri: 'library://playlist/1', name: 'All favorited tracks', kind: 'playlists' },
      ],
      albums: [{ uri: 'library://album/6', name: 'Bloom', kind: 'albums' }],
    },
  };

  const headings = () =>
    [...document.querySelectorAll('.hd-results .hd-musicface__label')]
      .map((n) => n.textContent.trim());

  it('shows the library before anybody types', async () => {
    await mount(ctxWith({ api: { musicLibrary: vi.fn(() => Promise.resolve(SHELVES)) } }));
    expect(results()).toHaveLength(4);
    expect(headings().join(' ')).toContain('Your playlists');
  });

  it('playlists and albums are a wall of covers; songs stay a list', async () => {
    // A playlist is recognized by its artwork before its name is read; a track
    // is identified by title and artist. Two shapes, on purpose.
    await mount(ctxWith({ api: { musicLibrary: vi.fn(() => Promise.resolve(SHELVES)) } }));
    const walls = [...document.querySelectorAll('.hd-results__list--wall')];
    expect(walls).toHaveLength(2);
    const rows = [...document.querySelectorAll('.hd-results__list')]
      .filter((n) => !n.classList.contains('hd-results__list--wall'));
    expect(rows).toHaveLength(1);
  });

  it('reading the same library again repaints nothing (no covers popping in again)', async () => {
    const lib = vi.fn(() => Promise.resolve(JSON.parse(JSON.stringify(SHELVES))));
    const face = await mount(ctxWith({ api: { musicLibrary: lib } }));
    const first = results()[0];
    await face.refresh();
    await vi.runAllTimersAsync();
    expect(lib).toHaveBeenCalledTimes(2);
    expect(results()[0]).toBe(first);
    lib.mockImplementation(() => Promise.resolve({ shelves: { ...SHELVES.shelves, recent: [{ uri: 'x://1', name: 'New one', kind: 'tracks' }] } }));
    await face.refresh();
    await vi.runAllTimersAsync();
    expect(results()[0]).not.toBe(first);
  });

  it('an empty library leaves the search prompt alone', async () => {
    // A server with nothing in it must not get a shelf heading over nothing.
    await mount(ctxWith({ api: { musicLibrary: vi.fn(() => Promise.resolve({ shelves: {} })) } }));
    expect(results()).toHaveLength(0);
    expect(document.querySelector('.hd-musicface__empty')?.hidden).toBe(false);
  });

  it('an unreachable Music Assistant says nothing rather than apologising', async () => {
    // The search box still works and the prompt already explains the screen.
    const face = await mount(
      ctxWith({ api: { musicLibrary: vi.fn(() => Promise.reject(new Error('offline'))) } }),
    );
    expect(face.root.isConnected).toBe(true);
    expect(results()).toHaveLength(0);
  });

  it('a slow library never lands on top of results somebody searched for', async () => {
    // The failure this prevents: you type, you get hits, and two seconds later
    // the shelves replace them because a request from before you typed came
    // back. Same class as the search run-counter directly above.
    let release;
    const slow = new Promise((resolve) => { release = resolve; });
    const ctx = ctxWith({ api: { musicLibrary: vi.fn(() => slow) } });
    await mount(ctx);

    const field = document.querySelector('.hd-search__field');
    field.value = 'bloom';
    field.dispatchEvent(new Event('input', { bubbles: true }));
    await vi.runAllTimersAsync();
    const searched = results().length;
    expect(searched).toBeGreaterThan(0);

    release(SHELVES);
    await vi.runAllTimersAsync();
    expect(results()).toHaveLength(searched);
  });

  it('works at all when the api has no library reader — the builder preview', async () => {
    const ctx = ctxWith();
    delete ctx.api.musicLibrary;
    const face = await mount(ctx);
    expect(face.root.isConnected).toBe(true);
  });
});

describe('the media tab starts with somewhere to start', () => {
  /* The artifact's Media tab is two cards. The left one exists so you can put
   * music on without reading a single cover: which room you are in, whether it
   * is silent, and five one-tap starts. Ours was one full-bleed surface where
   * the only route to sound was browsing album art.
   */
  const shelves = {
    playlists: [
      { uri: 'library://playlist/1', name: 'DnB', kind: 'playlists' },
      { uri: 'library://playlist/2', name: 'Deadbeats', kind: 'playlists' },
      { uri: 'library://playlist/3', name: 'Discover Weekly', kind: 'playlists' },
      { uri: 'library://playlist/4', name: 'Daily Mix 1', kind: 'playlists' },
      { uri: 'library://playlist/5', name: 'Main playlist', kind: 'playlists' },
      { uri: 'library://playlist/6', name: 'Sixth', kind: 'playlists' },
    ],
  };

  /* The shared PLAYERS fixture has the Living Room already playing, which is
   * the *other* case this card has to get right — so the quiet one is stated
   * explicitly rather than assumed. Finding that out was the test being
   * correct and my expectation being wrong. */
  const QUIET = PLAYERS.map((player) => ({ ...player, playing: false }));

  const start = async ({ players = QUIET } = {}) => {
    const ctx = ctxWith({
      api: {
        musicPlayers: vi.fn(() => Promise.resolve({ players })),
        musicLibrary: vi.fn(() => Promise.resolve({ shelves })),
        musicSearch: vi.fn(() => Promise.resolve({ results: {} })),
      },
    });
    const face = await mount(ctx);
    await vi.runAllTimersAsync();
    return { face, ctx };
  };

  it('names the room the tap would land in, and that it is quiet', async () => {
    const { face } = await start();
    expect(face.root.querySelector('.hd-musicstart__eyebrow').textContent)
      .toMatch(/^Nothing playing in /);
    expect(face.root.querySelector('.hd-musicstart__title').textContent).toBe('Start something');
  });

  it('offers five one-tap starts, no more', async () => {
    // Six playlists in the library; the card is an invitation, not an index.
    const { face } = await start();
    expect(face.root.querySelectorAll('.hd-musicstart__fav')).toHaveLength(5);
    expect(face.root.querySelector('.hd-musicstart__fav').textContent).toContain('DnB');
  });

  it('grows past five when the shelf is measurably big enough', async () => {
    /* The other half of "offers five, no more". Five is the INVITATION and the
     * right answer on a phone; it was also the answer on a 1920px wall with
     * room for three times as many, and that is what made the kitchen's music
     * card 92% dead space — measured on the glass, and the reason the user
     * reported "I can't tap any of the media". The touch stack was perfect;
     * there was simply nothing under the finger.
     *
     * jsdom has no layout, so the shelf's box is stated here. Without this the
     * growth path is never executed by any test and the fix is a claim. */
    const rect = (w, h) => ({ width: w, height: h, top: 0, left: 0, right: w, bottom: h, x: 0, y: 0 });
    const original = Element.prototype.getBoundingClientRect;
    Element.prototype.getBoundingClientRect = function stubbed() {
      if (this.classList?.contains('hd-musicstart__favs')) return rect(800, 400);
      if (this.classList?.contains('hd-musicstart__fav')) return rect(96, 130);
      return original.call(this);
    };
    try {
      const { face } = await start();
      // 800/96 = 8 across, 400/130 = 3 down: room for far more than the six
      // playlists the fixture has, so it should show all six.
      expect(face.root.querySelectorAll('.hd-musicstart__fav')).toHaveLength(6);
    } finally {
      Element.prototype.getBoundingClientRect = original;
    }
  });

  it('stays at five when the shelf has room for no more', async () => {
    /* The self-test. If the stub above were the only case, a fit function that
     * ignored its measurements entirely would still pass it. */
    const rect = (w, h) => ({ width: w, height: h, top: 0, left: 0, right: w, bottom: h, x: 0, y: 0 });
    const original = Element.prototype.getBoundingClientRect;
    Element.prototype.getBoundingClientRect = function stubbed() {
      if (this.classList?.contains('hd-musicstart__favs')) return rect(200, 130);
      if (this.classList?.contains('hd-musicstart__fav')) return rect(96, 130);
      return original.call(this);
    };
    try {
      const { face } = await start();
      // Two across, one down: room for two. The invitation floor keeps five.
      expect(face.root.querySelectorAll('.hd-musicstart__fav')).toHaveLength(5);
    } finally {
      Element.prototype.getBoundingClientRect = original;
    }
  });

  it('plays a shortcut into the rooms the chips have selected', async () => {
    const { face, ctx } = await start();
    face.root.querySelector('.hd-musicstart__fav').click();
    await vi.waitFor(() => {
      if (!ctx.api.musicPlay.mock.calls.length) throw new Error('no call');
    });
    const [uri, players] = ctx.api.musicPlay.mock.calls[0];
    expect(uri).toBe('library://playlist/1');
    expect(players.length).toBeGreaterThan(0);
  });

  it('a re-tap while the play is on the wire does not restart it, and the tile says so', async () => {
    /* The tile gave no sign of having been pressed and a second tap sent a
     * second play — the playlist restarted from the top the moment the first
     * had begun. One play per item at a time, and the tile wears the round
     * trip: Starting…, then Playing. */
    let settle;
    const pending = new Promise((resolve) => { settle = resolve; });
    const { face, ctx } = await start();
    ctx.api.musicPlay.mockImplementation(() => pending);

    const tile = face.root.querySelector('.hd-musicstart__fav');
    tile.click();
    tile.click();
    await vi.advanceTimersByTimeAsync(0);
    expect(ctx.api.musicPlay).toHaveBeenCalledTimes(1);
    expect(tile.dataset.state).toBe('busy');
    expect(tile.getAttribute('aria-busy')).toBe('true');

    settle({ ok: true });
    await vi.advanceTimersByTimeAsync(0);
    expect(tile.dataset.state).toBe('ok');
    expect(tile.hasAttribute('aria-busy')).toBe(false);
  });

  it('a result row and "Play here" refuse a second play for the same item while one is pending', async () => {
    let settle;
    const pending = new Promise((resolve) => { settle = resolve; });
    const ctx = ctxWith({
      dashboard: { media_players: ['media_player.kitchen'] },
      api: { musicPlay: vi.fn(() => pending) },
    });
    const face = await mount(ctx);
    await type(face, 'birdland');

    const row = document.querySelector('.hd-result');
    row.click();
    row.click();
    row.querySelector('.hd-result__more').click();
    [...document.querySelectorAll('.hd-musicopts__act')]
      .find((node) => node.querySelector('b').textContent === 'Play here')
      .click();
    await vi.advanceTimersByTimeAsync(0);
    expect(ctx.api.musicPlay).toHaveBeenCalledTimes(1);
    expect(row.getAttribute('aria-busy')).toBe('true');

    settle({ ok: true });
    await vi.advanceTimersByTimeAsync(0);
    // Answered: a fresh press is a fresh play again.
    row.click();
    await vi.advanceTimersByTimeAsync(0);
    expect(ctx.api.musicPlay).toHaveBeenCalledTimes(2);
  });

  it('stops inviting when the room it would start in is already playing', async () => {
    const { face } = await start();
    const selected = [...face._state.selected][0];
    for (const player of [...face._state.scoped, ...face._state.rest]) {
      if (player.id === selected) player.playing = true;
    }
    // Repainting the chips repaints the eyebrow — they must never disagree
    // about which room the next tap lands in.
    face._state.selected = new Set([selected]);
    face.root.querySelector(`.hd-roomchip[data-player="${selected}"]`)?.click();
    face.root.querySelector(`.hd-roomchip[data-player="${selected}"]`)?.click();
    expect(face.root.querySelector('.hd-musicstart__eyebrow').textContent)
      .toMatch(/^Playing in /);
    expect(face.root.querySelector('.hd-musicstart__title').textContent)
      .toBe('Put on something else');
  });
});

describe('a shortcut with no artwork is still a tile', () => {
  /* USER-REPORTED, from a tablet screenshot: under "Put on something else",
   * "500 Random tracks" and "All favorited tracks" were a bare play triangle
   * floating on the background — while the SAME two playlists on the shelf
   * beside them showed their stand-in tiles correctly.
   *
   * The wash was `background-image: linear-gradient(...)` and the widget sets
   * an inline `background-image: url(...)` when there is artwork. Inline wins,
   * so the gradient was not behind the picture, it was replaced by it — and a
   * cover that 404s left nothing at all. The wash is a background-COLOR now, a
   * different property, so the picture sits on it rather than instead of it.
   */
  it('keeps the wash on a different property from the picture', () => {
    const css = readRuntimeCss();
    const washes = css.match(/\.hd-musicstart__art\[data-wash='\d'\][^}]*}/g) ?? [];
    expect(washes.length, 'the five washes should still exist').toBe(5);
    for (const rule of washes) {
      expect(rule, 'a wash set as background-image is erased by the inline cover')
        .not.toMatch(/background-image/);
      expect(rule).toMatch(/background-color/);
    }
  });
});

describe('arriving before the library has answered', () => {
  it('draws the shortcuts at full size before any data exists', () => {
    // MEASURED on the kitchen wall via the panel's own compositor output: a tab
    // change to Media produced THREE distinct pictures where a clean swap needs
    // two — empty at +227ms, filled at +405ms. The hole is what moves.
    // Deliberately NOT awaited: this is the frame before the library answers.
    const face = createMusicFace(ctxWith());
    document.body.appendChild(face.root);

    const grid = face.root.querySelector('.hd-musicstart__favs');
    expect(grid.hidden).toBe(false);
    const waiting = grid.querySelectorAll('.hd-musicstart__fav--waiting');
    expect(waiting.length).toBeGreaterThan(0);
    // Furniture, not controls: a screen reader must not be offered five
    // unlabelled buttons where the artwork is going to be.
    for (const tile of waiting) {
      expect(tile.tagName).not.toBe('BUTTON');
      expect(tile.getAttribute('aria-hidden')).toBe('true');
    }
  });

  it('clears them too when the house has no Music Assistant: a refusal is an answer', async () => {
    // The library route raises for the no-server codes now (client.py
    // NO_SERVER_CODES), where it used to answer an empty shelf; a shelf
    // loader that swallowed that kept five placeholders forever — measured
    // 123px past the foot of the gallery's short card and wrapping into a
    // clipped second row on the desk's Media tab. Unconfigured is not "not
    // yet"; it is "no music here", and the shelf hides the way an empty
    // library does.
    const unconfigured = Object.assign(new Error('Music Assistant is not configured'), { code: 'not_configured' });
    const face = await mount(ctxWith({ api: { musicLibrary: vi.fn(() => Promise.reject(unconfigured)) } }));
    const grid = face.root.querySelector('.hd-musicstart__favs');
    expect(grid.querySelectorAll('.hd-musicstart__fav--waiting')).toHaveLength(0);
    expect(grid.hidden).toBe(true);
  });

  it('keeps them while a retry is coming, and asks for the shelves again with the players', async () => {
    // A server that is down is "not yet": the placeholders stay, and the
    // retry that asks for the players asks for the library in the same
    // breath, so the shortcuts arrive without anybody leaving the tab.
    const down = Object.assign(new Error('Could not reach Music Assistant'), { code: 'not_connected' });
    const musicPlayers = vi.fn(() => Promise.reject(down));
    const musicLibrary = vi.fn(() => Promise.reject(down));
    const face = createMusicFace(ctxWith({ api: { musicPlayers, musicLibrary } }));
    document.body.appendChild(face.root);
    await face._loaded;
    const grid = face.root.querySelector('.hd-musicstart__favs');
    expect(grid.querySelectorAll('.hd-musicstart__fav--waiting').length).toBeGreaterThan(0);
    expect(musicLibrary).toHaveBeenCalledTimes(1);

    musicPlayers.mockImplementation(() => Promise.resolve({ players: PLAYERS }));
    musicLibrary.mockImplementation(() => Promise.resolve({
      shelves: { playlists: [{ uri: 'library://playlist/4', name: 'Morning', kind: 'playlists' }] },
    }));
    await vi.advanceTimersByTimeAsync(5000);
    expect(musicLibrary).toHaveBeenCalledTimes(2);
    expect(grid.querySelectorAll('.hd-musicstart__fav--waiting')).toHaveLength(0);
    expect(grid.querySelectorAll('.hd-musicstart__fav').length).toBeGreaterThan(0);
    face.destroy();
  });

  it('clears every placeholder once the library has answered', async () => {
    // Whatever the answer is — shortcuts, or an empty library — the "not yet"
    // furniture must not survive it. A placeholder that outlives the fetch is
    // a permanent lie about something still loading.
    const face = await mount(ctxWith());
    const grid = face.root.querySelector('.hd-musicstart__favs');
    expect(grid.querySelectorAll('.hd-musicstart__fav--waiting')).toHaveLength(0);
  });
});

// --- the D face: filters, options, volume ----------------------------------

describe('the filter chips', () => {
  const BOTH = {
    results: {
      tracks: [
        { uri: 'sp://t/1', name: 'Birdland', kind: 'track', artist: 'Weather Report', album: 'Heavy Weather', image: null },
        { uri: 'sp://t/2', name: 'Birdland (live)', kind: 'track', artist: 'Weather Report', album: '8:30', image: null },
      ],
      albums: [
        { uri: 'sp://a/1', name: 'Heavy Weather', kind: 'album', artist: 'Weather Report', image: null },
      ],
    },
  };
  const KITCHEN_BOARD = { media_players: ['media_player.kitchen'] };

  const filterChip = (kind) => document.querySelector(`.hd-filterchip[data-kind="${kind}"]`);

  it('stands only while a search is on screen, and counts each kind', async () => {
    const ctx = ctxWith({ dashboard: KITCHEN_BOARD, api: { musicSearch: vi.fn(() => Promise.resolve(BOTH)) } });
    const face = await mount(ctx);
    expect(document.querySelector('.hd-musicface__filters').hidden).toBe(true);

    await type(face, 'birdland');
    expect(document.querySelector('.hd-musicface__filters').hidden).toBe(false);
    expect(filterChip('tracks').textContent).toBe('Songs2');
    expect(filterChip('albums').textContent).toBe('Albums1');
    expect(filterChip('').getAttribute('aria-pressed')).toBe('true');
  });

  it('narrowing paints that kind only, and asks the server for more of it', async () => {
    const musicSearch = vi.fn(() => Promise.resolve(BOTH));
    const face = await mount(ctxWith({ dashboard: KITCHEN_BOARD, api: { musicSearch } }));
    await type(face, 'birdland');
    expect(results()).toHaveLength(3);

    filterChip('tracks').click();
    // Instant, from what is already here…
    expect(results()).toHaveLength(2);
    await vi.runAllTimersAsync();
    // …and one kinds-scoped request for a deeper list of just that kind.
    expect(musicSearch).toHaveBeenCalledWith('birdland', { kinds: 'tracks', limit: 20 });
  });

  it('pressing the active chip again is All', async () => {
    const face = await mount(ctxWith({ dashboard: KITCHEN_BOARD, api: { musicSearch: vi.fn(() => Promise.resolve(BOTH)) } }));
    await type(face, 'birdland');
    filterChip('albums').click();
    expect(results()).toHaveLength(1);
    filterChip('albums').click();
    expect(results()).toHaveLength(3);
  });

  it('a cleared query stands the filters down and forgets the narrowing', async () => {
    const face = await mount(ctxWith({ dashboard: KITCHEN_BOARD, api: { musicSearch: vi.fn(() => Promise.resolve(BOTH)) } }));
    await type(face, 'birdland');
    filterChip('tracks').click();
    await type(face, '');
    expect(document.querySelector('.hd-musicface__filters').hidden).toBe(true);
    expect(face._state.kind).toBe('');
  });
});

describe('a guest\'s music sheet ("queue only", #67)', () => {
  const KITCHEN_BOARD = { media_players: ['media_player.kitchen', 'media_player.living_room'] };
  const acts = () => [...document.querySelectorAll('.hd-musicopts__act')];
  const act = (label) => acts().find((node) => node.querySelector('b').textContent === label);

  beforeEach(() => setMusicAccess({ music: 'queue', play_next: false }));
  afterEach(() => setMusicAccess(null));

  it('a press offers Add to queue, never plays now, and says where it landed', async () => {
    const ctx = ctxWith({
      dashboard: KITCHEN_BOARD,
      api: { musicPlay: vi.fn(() => Promise.resolve({ ok: true, added: { position: 3 } })) },
    });
    const face = await mount(ctx);
    expect(note()).toBe('Guest · you can add songs');
    await type(face, 'birdland');
    results()[0].click();
    await vi.runAllTimersAsync();
    expect(ctx.api.musicPlay).not.toHaveBeenCalled();
    expect(acts().map((node) => node.querySelector('b').textContent)).toEqual(['Add to queue']);
    act('Add to queue').click();
    await vi.runAllTimersAsync();
    expect(ctx.api.musicPlay).toHaveBeenCalledWith('sp://t/1', ['ma-kitchen'], { enqueue: 'add' });
    expect(note()).toBe('Added · 3rd in line');
  });

  it('play next where the screen allows it; the server\'s no is said as it is', async () => {
    setMusicAccess({ music: 'queue', play_next: true });
    const ctx = ctxWith({
      dashboard: KITCHEN_BOARD,
      api: { musicPlay: vi.fn(() => Promise.reject(new Error('The queue already has 3 songs from guests. Add another once one has played.'))) },
    });
    const face = await mount(ctx);
    await type(face, 'birdland');
    document.querySelector('.hd-result__more').click();
    expect(acts().map((node) => node.querySelector('b').textContent)).toEqual(['Add to queue', 'Play next']);
    act('Play next').click();
    await vi.runAllTimersAsync();
    expect(ctx.api.musicPlay).toHaveBeenCalledWith('sp://t/1', ['ma-kitchen'], { enqueue: 'next' });
    expect(note()).toBe('The queue already has 3 songs from guests. Add another once one has played.');
  });

  it('draws no group volume', async () => {
    const states = {
      ...STATES,
      'media_player.kitchen': { state: 'idle', attributes: { friendly_name: 'Kitchen speaker', volume_level: 0.4 } },
    };
    await mount(ctxWith({ dashboard: KITCHEN_BOARD, states }));
    expect(document.querySelector('.hd-musicface__vol').hidden).toBe(true);
  });
});

describe('the row options (⋯)', () => {
  const KITCHEN_BOARD = { media_players: ['media_player.kitchen', 'media_player.living_room'] };
  const moreOf = (row) => row.querySelector('.hd-result__more');
  const acts = () => [...document.querySelectorAll('.hd-musicopts__act')];
  const act = (label) => acts().find((node) => node.querySelector('b').textContent === label);

  async function openOpts(api = {}) {
    const ctx = ctxWith({ dashboard: KITCHEN_BOARD, api });
    const face = await mount(ctx);
    await type(face, 'birdland');
    moreOf(results()[0]).click();
    return ctx;
  }

  it('opens a bar at the foot naming the item — never a popover over the rows', async () => {
    await openOpts();
    const opts = document.querySelector('.hd-musicopts');
    expect(opts.hidden).toBe(false);
    expect(opts.querySelector('.hd-musicopts__who b').textContent).toBe('Birdland');
    // The bar is the side column's last child: below the results, not on them.
    expect(opts.parentElement.lastElementChild).toBe(opts);
    // The row itself did not play — the ⋯ press stops at the options.
    expect(document.querySelectorAll('.hd-result[data-state]')).toHaveLength(0);
  });

  it('says where each verb will land', async () => {
    await openOpts();
    // The MA player's own name — the same word the chip above wears.
    expect(act('Play here').querySelector('small').textContent).toBe('Kitchen');
    expect(act('Play everywhere').querySelector('small').textContent).toBe('every speaker');
  });

  it('Play next and Add to queue ride the enqueue contract', async () => {
    const ctx = await openOpts();
    act('Play next').click();
    await vi.runAllTimersAsync();
    expect(ctx.api.musicPlay).toHaveBeenCalledWith('sp://t/1', ['ma-kitchen'], { enqueue: 'next' });

    act('Add to queue').click();
    await vi.runAllTimersAsync();
    expect(ctx.api.musicPlay).toHaveBeenCalledWith('sp://t/1', ['ma-kitchen'], { enqueue: 'add' });
  });

  it('Play everywhere plays to every speaker in one grouped call', async () => {
    const ctx = await openOpts();
    act('Play everywhere').click();
    await vi.runAllTimersAsync();
    expect(ctx.api.musicPlay).toHaveBeenCalledTimes(1);
    const [uri, ids] = ctx.api.musicPlay.mock.calls[0];
    expect(uri).toBe('sp://t/1');
    expect([...ids].sort()).toEqual(['ma-bedroom', 'ma-kitchen', 'ma-living', 'ma-office']);
  });

  it('closes from its own ×', async () => {
    await openOpts();
    document.querySelector('.hd-musicopts__close').click();
    expect(document.querySelector('.hd-musicopts').hidden).toBe(true);
  });
});

describe('the group volume track', () => {
  const KITCHEN_BOARD = { media_players: ['media_player.kitchen', 'media_player.living_room'] };
  const VOLS = {
    'media_player.kitchen': { state: 'idle', attributes: { friendly_name: 'Kitchen speaker', volume_level: 0.2 } },
    'media_player.living_room': { state: 'playing', attributes: { friendly_name: 'Living Room', volume_level: 0.6 } },
    'media_player.office_sonos': { state: 'idle', attributes: { friendly_name: 'Office Sonos' } },
    'media_player.bedroom': { state: 'idle', attributes: { friendly_name: 'Bedroom speaker' } },
  };

  async function mountVol() {
    const ctx = { ...ctxWith({ dashboard: KITCHEN_BOARD, states: VOLS }), callService: vi.fn().mockResolvedValue({}) };
    const face = await mount(ctx);
    return { ctx, face };
  }

  it('shows the selected rooms\u2019 average, through the entity bridge', async () => {
    await mountVol();
    // Kitchen alone starts pressed: its 20% is the average.
    const slider = document.querySelector('.hd-musicface__vol .hd-slider');
    expect(slider.getAttribute('aria-valuenow')).toBe('20');
    // Add Living Room: (20+60)/2 = 40.
    chip('ma-living').click();
    expect(slider.getAttribute('aria-valuenow')).toBe('40');
    expect(document.querySelector('.hd-musicface__volpct').textContent).toBe('40%');
  });

  it('commits relatively: every room moves by the delta, none are flattened', async () => {
    const { ctx } = await mountVol();
    chip('ma-living').click();
    const slider = document.querySelector('.hd-musicface__vol .hd-slider');
    slider.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }));
    const calls = ctx.callService.mock.calls.filter(([, service]) => service === 'volume_set');
    expect(calls).toEqual([
      ['media_player', 'volume_set', {
        target: { entity_id: ['media_player.kitchen'] },
        serviceData: { volume_level: 0.21 },
      }],
      ['media_player', 'volume_set', {
        target: { entity_id: ['media_player.living_room'] },
        serviceData: { volume_level: 0.61 },
      }],
    ]);
  });

  it('has one style for the gray reason line: the window\u2019s, with only a place here (#209)', () => {
    const css = readRuntimeCss().replace(/\/\*[\s\S]*?\*\//g, '');
    const body = (selector) => [...css.matchAll(/([^{}]+)\{([^}]*)\}/g)].filter((r) => r[1].trim() === selector).map((r) => r[2]).join(';');
    expect(body('.hd-musicface__away')).not.toMatch(/font-size|line-height|(^|[;\s])color:/);
    expect(body('.hd-win__away')).toMatch(/--hd-away-ink/);
  });

  it('goes gray with the reason while Home Assistant is away, and back with it (#193)', async () => {
    _resetHealth();
    setHaConnected(true);
    const { ctx, face } = await mountVol();
    const row = document.querySelector('.hd-musicface__vol');
    const slider = row.querySelector('.hd-slider');
    const why = row.querySelector('.hd-win__away');
    expect(why.hidden).toBe(true);
    expect(slider.getAttribute('aria-disabled')).not.toBe('true');

    setHaConnected(false);
    // A restart of a few seconds grays nothing.
    vi.advanceTimersByTime(HOUSE_AFTER_MS - 1000);
    expect(why.hidden).toBe(true);
    vi.advanceTimersByTime(1000);
    expect(row.classList.contains('is-house-away')).toBe(true);
    expect(why.hidden).toBe(false);
    expect(why.textContent).toBe("Home Assistant isn't answering");
    expect(slider.getAttribute('aria-disabled')).toBe('true');
    expect(slider.getAttribute('aria-describedby')).toBe(why.id);
    // A press says why instead of calling Home Assistant.
    slider.click();
    expect(ctx.callService).not.toHaveBeenCalled();
    // The rest of Find music is not held.
    expect(face._field.getAttribute('aria-disabled')).not.toBe('true');

    setHaConnected(true);
    expect(row.classList.contains('is-house-away')).toBe(false);
    expect(why.hidden).toBe(true);
    expect(slider.getAttribute('aria-disabled')).not.toBe('true');
    face.destroy();
    _resetHealth();
  });

  it('grays the room chips with the reason too, keeps More rooms live, and back (#209)', async () => {
    _resetHealth();
    setHaConnected(true);
    const { face } = await mountVol();
    const rooms = document.querySelector('.hd-musicface__rooms');
    const extras = document.querySelector('.hd-musicface__extras');
    const why = extras.nextElementSibling;
    expect(why.classList.contains('hd-win__away')).toBe(true);
    expect(why.hidden).toBe(true);

    setHaConnected(false);
    vi.advanceTimersByTime(HOUSE_AFTER_MS);
    expect(rooms.classList.contains('is-house-away')).toBe(true);
    expect(extras.classList.contains('is-house-away')).toBe(true);
    expect(why.hidden).toBe(false);
    expect(why.textContent).toBe("Home Assistant isn't answering");
    const kitchen = chip('ma-kitchen');
    expect(kitchen.getAttribute('aria-disabled')).toBe('true');
    expect(kitchen.getAttribute('aria-describedby')).toBe(why.id);
    // A press says why and chooses nothing.
    const living = chip('ma-living');
    living.click();
    expect(living.getAttribute('aria-pressed')).toBe('false');
    // The disclosure only opens a list: it stays live.
    const more = extras.querySelector('.hd-roomchip--more');
    if (more) expect(more.getAttribute('aria-disabled')).toBeNull();
    // The reason line is the window's one style, not a copy.
    expect(why.classList.contains('hd-win__away')).toBe(true);

    setHaConnected(true);
    expect(rooms.classList.contains('is-house-away')).toBe(false);
    expect(why.hidden).toBe(true);
    expect(chip('ma-kitchen').getAttribute('aria-disabled')).toBeNull();
    face.destroy();
    _resetHealth();
  });

  it('hides itself when the face cannot command or nothing reports volume', async () => {
    // No callService in the ctx (the admin builder): no track.
    await mount(ctxWith({ dashboard: KITCHEN_BOARD }));
    expect(document.querySelector('.hd-musicface__vol').hidden).toBe(true);
  });
});

describe('the favourites shelf observer (board-4)', () => {
  // The shelf re-fits itself through a ResizeObserver that nothing ever
  // disconnected, so every Media-tab visit left an observer — and through
  // it the whole detached face — alive behind the next one.
  let instances;

  beforeEach(() => {
    instances = [];
    globalThis.ResizeObserver = class {
      constructor() {
        instances.push(this);
        this.disconnected = false;
      }
      observe() {}
      disconnect() {
        this.disconnected = true;
      }
    };
  });

  afterEach(() => {
    delete globalThis.ResizeObserver;
  });

  it('is disconnected when the face is torn down', async () => {
    const face = await mount(ctxWith());
    expect(instances.length).toBeGreaterThan(0);
    face.destroy();
    face.root.remove();
    expect(instances.every((observer) => observer.disconnected)).toBe(true);
  });
});

describe('the music page comes through createTile (batch 2)', () => {
  const boardCtx = (own = true) => ({
    ...ctxWith(),
    dashboard: { pages: [{ id: 'media', widgets: own
      ? [{ id: 'w1', type: 'music' }]
      : [{ id: 'w1', type: 'music' }, { id: 'w2', type: 'clock' }] }] },
    pageId: 'media',
    widgetId: 'w1',
  });

  it('is a tile the measurement can reach, with no entity treatment', () => {
    const root = musicWidget.render(boardCtx());
    expect(root.style.getPropertyValue('container-type')).toBe('size');
    expect(root.style.getPropertyValue('container-name')).toBe('');
    expect(typeof root._fit?.reflow).toBe('function');
    expect(root.getAttribute('role')).toBeNull();
    expect(root.getAttribute('aria-disabled')).toBeNull();
    expect(root.classList.contains('is-unavailable')).toBe(false);
    expect(root.classList.contains('hd-musiccard')).toBe(true);
    expect(root.classList.contains('hd-tile--has-controls')).toBe(true);
    root._destroy();
  });

  it('keeps the face as its only child, and still knows whose page it is', () => {
    const root = musicWidget.render(boardCtx());
    expect(root.querySelector('.hd-tile__header')).toBeNull();
    expect(root.children.length).toBe(1);
    expect(root.dataset.ownPage).toBe('true');
    root._destroy();
    expect(musicWidget.render(boardCtx(false)).dataset.ownPage).toBe('false');
  });

  it('sheds nothing: the face scrolls and a whole page has no smaller form', () => {
    const root = musicWidget.render(boardCtx());
    expect(root._fitPlan()).toEqual({ regions: [], steps: [] });
    root._destroy();
  });
});

describe('one Find music page for every speaker (target)', () => {
  const board = { media_players: ['media_player.kitchen', 'media_player.living_room', 'media_player.bedroom'] };

  it('picks the asked-for room on a page already built for this one', async () => {
    const face = await mount(ctxWith({ dashboard: board }));
    expect(pressed()).toEqual(['ma-kitchen']);
    face.target('media_player.bedroom');
    expect(pressed()).toEqual(['ma-bedroom']);
    face.target('media_player.kitchen');
    expect(pressed()).toEqual(['ma-kitchen']);
  });

  it('a wish made before the players came is kept for them', async () => {
    const face = createMusicFace(ctxWith({ dashboard: board }));
    document.body.appendChild(face.root);
    face.target('media_player.living_room');
    await vi.runAllTimersAsync();
    expect(pressed()).toEqual(['ma-living']);
  });
});

describe('the library shelves on the low tier (desk Pi 3, 2026-11-28)', () => {
  afterEach(() => { delete document.documentElement.dataset.tier; });

  it('asks for fewer rows a shelf there, the server default elsewhere', async () => {
    const musicLibrary = vi.fn(() => Promise.resolve({ shelves: {} }));
    let face = await mount(ctxWith({ api: { musicLibrary } }));
    expect(musicLibrary).toHaveBeenLastCalledWith(undefined);
    face.destroy?.();
    document.documentElement.dataset.tier = 'low';
    face = await mount(ctxWith({ api: { musicLibrary } }));
    expect(musicLibrary).toHaveBeenLastCalledWith({ limit: 8 });
    face.destroy?.();
  });
});
