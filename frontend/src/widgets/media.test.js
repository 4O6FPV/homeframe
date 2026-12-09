/**
 * The media tile's tests, moved with the tile (C2-core).
 *
 * Five describes, verbatim from where they were written, one word changed in
 * each so they name the module the tile now lives in:
 *
 *   'the media tile idle face'                     tier1.test.js:703-898
 *   'the TV remote card (#125)'                    tier2.test.js:277-369
 *   'power through the Harmony, apps through the TV remote (#125)'
 *                                                  tier2.test.js:371-472
 *   'naming the running app like a person would (#125)'
 *                                                  tier2.test.js:474-498
 *   'the media card speaks the now-playing idiom (#127)'
 *                                                  tier2.test.js:570-597
 *
 * The first took its widget out of `tier1Widgets` and now imports it by name;
 * the other four kept their `await import(...)` idiom and only changed the
 * specifier. Flattening those to static imports would change module-evaluation
 * order, which is a batch-1b question and not a move's.
 */

import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { mediaWidget as media } from './media.js';
import { musicPart } from '../pages/music-lazy.js';
import { closeAllDetails } from '../detail/screen.js';

// The music screen its Find music opens is loaded on demand (pages/music-lazy.js);
// a panel has it by the time anybody presses (core/lazy.js prefetchParts).
beforeAll(() => musicPart.load());

// --- the media tile's idle face (v2 #2) --------------------------------------

describe('the media tile idle face', () => {
  const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

  const PLAYERS = [{ id: 'ma_kitchen', name: 'Kitchen', available: true, playing: false }];

  function mediaCtx(state = 'idle', config = {}) {
    const entity = {
      entity_id: 'media_player.kitchen',
      state,
      attributes: { friendly_name: 'Kitchen', volume_level: 0.4 },
    };
    return {
      config: {
        entity_id: 'media_player.kitchen',
        favorites: [
          { name: 'Morning jazz', uri: 'library://playlist/5' },
          { name: 'News', uri: 'radio://station/npr' },
        ],
        ...config,
      },
      actions: {},
      state: entity,
      states: { 'media_player.kitchen': entity },
      mode: 'runtime',
      callService: vi.fn().mockResolvedValue({}),
      notify: vi.fn(),
      api: {
        musicStatus: vi.fn(() => Promise.resolve({ available: true })),
        musicPlayers: vi.fn(() => Promise.resolve({ players: PLAYERS })),
        musicPlay: vi.fn(() => Promise.resolve({ ok: true })),
      },
      widgetId: 'w1',
    };
  }

  it('faces the board as the artifact dock: art, titles, transport, one band', () => {
    const root = media.render(mediaCtx('playing'));
    const dock = root.querySelector('.hd-media__dock');
    expect(dock).not.toBeNull();
    // The band's order is the artifact's: art left, words center, transport
    // right. Structure, not styling — the flex row rides on this order.
    const parts = [...dock.children].map((node) => node.className.split(' ')[0]);
    expect(parts).toEqual(['hd-media__art', 'hd-media__titles', 'hd-media__transport']);
    // The transport lives *in* the band, not stacked under the words.
    expect(dock.querySelector('.hd-media__playpause')).not.toBeNull();
  });

  it('grows no volume control on the board face — volume is the sheet’s job', () => {
    const root = media.render(mediaCtx('playing'));
    // The kitchen card's unlabelled amber bar, permanently banned: no slider
    // of any kind on the face, whatever the config says.
    expect(root.querySelector('.hd-slider')).toBeNull();
    expect(root.querySelector('.hd-media__volume')).toBeNull();
    expect(root.querySelector('input[type="range"]')).toBeNull();
  });

  it('says "Nothing playing" where the value goes — not the integration\'s "Idle"', () => {
    // Empty is one quiet sentence under the name; the ghost speaker glyph
    // mid-card (the old `is-blank` dock) is gone from the stylesheet.
    const root = media.render(mediaCtx('idle'));
    expect(root.querySelector('.hd-tile__value').textContent).toBe('Nothing playing');
    media.update(root, mediaCtx('playing'));
    expect(root.querySelector('.hd-tile__value').textContent).toBe('Playing');
    // A TV that is off still says Off: that is a true state, not an absence.
    const tv = mediaCtx('off');
    tv.state.attributes.supported_features = 128 | 256;
    tv.states['media_player.kitchen'] = tv.state;
    media.update(root, tv);
    expect(root.querySelector('.hd-tile__value').textContent).toBe('Off');
  });

  it('idles as the quiet face: the transport stands down, the chips speak', () => {
    // The artifact: "one quiet Play… chip when the house is silent" — an
    // idle speaker shows favorites and the search door, not a transport for
    // nothing. The is-idle class is what the stylesheet folds the dock on.
    const root = media.render(mediaCtx('idle'));
    expect(root.classList.contains('is-idle')).toBe(true);
    media.update(root, mediaCtx('playing'));
    expect(root.classList.contains('is-idle')).toBe(false);
    media.update(root, mediaCtx('paused'));
    expect(root.classList.contains('is-idle')).toBe(false);
  });

  it('offers the favorites as chips while the player is idle', async () => {
    const ctx = mediaCtx('idle');
    const root = media.render(ctx);
    await flush();

    const row = root.querySelector('.hd-media__favs');
    expect(row.hidden).toBe(false);
    expect([...row.querySelectorAll('.hd-fav')].map((c) => c.textContent))
      .toEqual(['Morning jazz', 'News']);
    // Every chip meets the touch floor by construction — the stylesheet's
    // var(--hd-touch-min) on .hd-btn/.hd-fav carries the physical size.
    for (const chip of row.querySelectorAll('.hd-fav')) {
      expect(chip.classList.contains('hd-btn')).toBe(true);
    }
  });

  it('fires the play endpoint at the tile player, one tap from rest', async () => {
    const ctx = mediaCtx('idle');
    const root = media.render(ctx);
    await flush();

    root.querySelector('.hd-fav').click();
    await flush();

    expect(ctx.api.musicPlay).toHaveBeenCalledWith('library://playlist/5', 'ma_kitchen');
    // And only the music endpoint — never a media_player service for this.
    expect(ctx.callService).not.toHaveBeenCalled();
  });

  it('lets the now-playing face win while anything is on', async () => {
    const ctx = mediaCtx('idle');
    const root = media.render(ctx);
    await flush();
    expect(root.querySelector('.hd-media__favs').hidden).toBe(false);

    for (const state of ['playing', 'paused', 'buffering']) {
      media.update(root, mediaCtx(state));
      expect(root.querySelector('.hd-media__favs').hidden).toBe(true);
    }

    media.update(root, mediaCtx('idle'));
    expect(root.querySelector('.hd-media__favs').hidden).toBe(false);
  });

  it('grows no chips at all from an empty favorites config', async () => {
    const ctx = mediaCtx('idle', { favorites: [] });
    const root = media.render(ctx);
    await flush();

    expect(root.querySelector('.hd-media__favs').hidden).toBe(true);
    expect(root.querySelectorAll('.hd-fav')).toHaveLength(0);
  });

  it('says so when the speaker cannot be reached, instead of pretending', async () => {
    // The entity is unavailable and Music Assistant reports its player gone.
    const ctx = mediaCtx('unavailable');
    ctx.api.musicPlayers = vi.fn(() => Promise.resolve({
      players: [{ id: 'ma_kitchen', name: 'Kitchen', available: false, playing: false }],
    }));
    const root = media.render(ctx);
    await flush();

    root.querySelector('.hd-fav').click();
    await flush();

    expect(ctx.api.musicPlay).not.toHaveBeenCalled();
    expect(ctx.notify).toHaveBeenCalledWith(
      expect.stringContaining("isn't available"), 'error',
    );
  });

  it('shows a visible Find music door when Music Assistant exists', async () => {
    // USER-REPORTED: the desk's Media tab had no way into music search.
    const ctx = mediaCtx('idle');
    const root = media.render(ctx);
    await flush();
    const chip = root.querySelector('.hd-media__search');
    expect(chip).not.toBeNull();
    expect(chip.hidden).toBe(false);
    expect(chip.textContent).toContain('Find music');
  });

  it('grows no search door in a house without Music Assistant', async () => {
    const ctx = mediaCtx('idle');
    ctx.api.musicStatus = vi.fn(() => Promise.resolve({ available: false }));
    const root = media.render(ctx);
    await flush();
    expect(root.querySelector('.hd-media__search').hidden).toBe(true);
  });

  it('opens the music sheet with this room already pressed', async () => {
    const ctx = mediaCtx('idle');
    const root = media.render(ctx);
    document.body.append(root);
    await flush();

    root.querySelector('.hd-media__search').click();
    await flush();
    await flush();

    const sheet = document.querySelector('.hd-detail');
    expect(sheet).not.toBeNull();
    // The room chip wearing this card's player name starts pressed — the
    // search inherits the room the way the detail screen's search does.
    const pressed = document.querySelector('.hd-roomchip[aria-pressed="true"]');
    expect(pressed?.textContent).toContain('Kitchen');
    const { closeAllDetails } = await import('../detail/screen.js');
    closeAllDetails();
  });
});
describe('the TV remote card (#125)', async () => {
  const { mediaWidget, parseApps, supportsPower } = await import('./media.js');

  // TURN_ON(128) | TURN_OFF(256) | the usual transport bits.
  const TV_FEATURES = 128 + 256 + 512 + 4096;
  const tv = (state, extra = {}) => ({
    state,
    attributes: { supported_features: TV_FEATURES, friendly_name: 'Office TV', ...extra },
  });
  const ctx = (state, over = {}) => ({
    config: { entity_id: 'media_player.office_tv', apps: 'Plex, YouTube', ...over.config },
    state,
    states: { 'media_player.office_tv': state },
    actions: {},
    callService: over.callService ?? (() => Promise.resolve()),
    notify: () => {},
  });

  it('authored apps parse from the comma form, with Name=Source', () => {
    expect(parseApps({ apps: 'Plex, YouTube' })).toEqual([
      { name: 'Plex', source: 'Plex' }, { name: 'YouTube', source: 'YouTube' },
    ]);
    expect(parseApps({ apps: 'Watch=com.plexapp.android' }))
      .toEqual([{ name: 'Watch', source: 'com.plexapp.android' }]);
    expect(parseApps({})).toEqual([]);
  });

  it('knows a TV from a speaker by its power features', () => {
    expect(supportsPower(tv('off'))).toBe(true);
    expect(supportsPower({ state: 'idle', attributes: { supported_features: 512 } })).toBe(false);
  });

  it('an off TV offers one big Turn on and its apps, no transport', () => {
    const root = mediaWidget.render(ctx(tv('off')));
    expect(root.classList.contains('is-off')).toBe(true);
    expect(root.querySelector('.hd-media__turnon').hidden).toBe(false);
    expect(root.querySelector('.hd-media__power').hidden).toBe(true);
    const chips = [...root.querySelectorAll('.hd-media__apps .hd-btn')];
    expect(chips.map((chip) => chip.textContent)).toEqual(['Plex', 'YouTube']);
  });

  it('a running TV swaps to a standby button and lights the current app', () => {
    const root = mediaWidget.render(ctx(tv('playing', { app_name: 'YouTube' })));
    expect(root.classList.contains('is-off')).toBe(false);
    expect(root.querySelector('.hd-media__turnon').hidden).toBe(true);
    expect(root.querySelector('.hd-media__power').hidden).toBe(false);
    const chips = [...root.querySelectorAll('.hd-media__apps .hd-btn')];
    expect(chips[1].classList.contains('hd-btn--primary')).toBe(true);
    expect(chips[0].classList.contains('hd-btn--primary')).toBe(false);
  });

  it('a TV with no hub falls back to the player: launching from off wakes it, then lands in the app', async () => {
    // The fallback, and only the fallback: a card that names no `power_entity`
    // powers the player directly. The office card is NOT this case — its
    // Harmony contract is pinned below and in the fixture boards.
    const calls = [];
    const root = mediaWidget.render(ctx(tv('off'), {
      callService: (domain, service, data) => {
        calls.push([service, data.serviceData]);
        return Promise.resolve();
      },
    }));
    root.querySelector('.hd-media__apps .hd-btn').click();
    await Promise.resolve();
    await Promise.resolve();
    expect(calls).toEqual([
      ['turn_on', {}],
      ['select_source', { source: 'Plex' }],
    ]);
  });

  it('launching while on selects the source without a redundant turn_on', async () => {
    const calls = [];
    const root = mediaWidget.render(ctx(tv('playing'), {
      callService: (domain, service, data) => {
        calls.push([service, data.serviceData]);
        return Promise.resolve();
      },
    }));
    root.querySelectorAll('.hd-media__apps .hd-btn')[1].click();
    await Promise.resolve();
    expect(calls).toEqual([['select_source', { source: 'YouTube' }]]);
  });

  it('a speaker with no power features is untouched by the remote face', () => {
    const sonos = { state: 'playing', attributes: { supported_features: 512, volume_level: 0.4 } };
    const root = mediaWidget.render({ ...ctx(sonos), config: { entity_id: 'media_player.office_tv' } });
    expect(root.classList.contains('is-off')).toBe(false);
    expect(root.querySelector('.hd-media__turnon').hidden).toBe(true);
    expect(root.querySelector('.hd-media__power').hidden).toBe(true);
    expect(root.querySelector('.hd-media__apps').hidden).toBe(true);
  });
});
describe('power through the Harmony, apps through the TV remote (#125)', async () => {
  const { mediaWidget } = await import('./media.js');
  const TV_FEATURES = 128 + 256 + 512;
  const tv = (state) => ({ state, attributes: { supported_features: TV_FEATURES } });
  const harnessed = (state, calls) => ({
    config: {
      entity_id: 'media_player.office_tv_2',
      apps: 'Plex=com.plexapp.android',
      power_entity: 'remote.office_harmony_hub',
      power_activity: 'Watch PC 2',
      app_entity: 'remote.office_tv',
    },
    state,
    states: { 'media_player.office_tv_2': state },
    actions: {},
    callService: (domain, service, data) => {
      calls.push([domain, service, data.target.entity_id, data.serviceData]);
      return Promise.resolve();
    },
    notify: () => {},
  });

  it('Turn on starts the Harmony activity, so the physical remote stays live', () => {
    const calls = [];
    const root = mediaWidget.render(harnessed(tv('off'), calls));
    root.querySelector('.hd-media__turnon').click();
    expect(calls).toEqual([
      ['remote', 'turn_on', 'remote.office_harmony_hub', { activity: 'Watch PC 2' }],
    ]);
  });

  it('standby powers the Harmony off, not the TV behind its back', () => {
    const calls = [];
    const root = mediaWidget.render(harnessed(tv('playing'), calls));
    root.querySelector('.hd-media__power').click();
    expect(calls).toEqual([['remote', 'turn_off', 'remote.office_harmony_hub', {}]]);
  });

  it('a Harmony activities select works the same through its options', () => {
    const calls = [];
    const ctx = harnessed(tv('off'), calls);
    ctx.config.power_entity = 'select.office_harmony_hub_activities';
    const root = mediaWidget.render(ctx);
    root.querySelector('.hd-media__turnon').click();
    expect(calls).toEqual([
      ['select', 'select_option', 'select.office_harmony_hub_activities',
        { option: 'Watch PC 2' }],
    ]);
  });

  it('an app chip from off wakes the room, then deep-links the app', async () => {
    const calls = [];
    const root = mediaWidget.render(harnessed(tv('off'), calls));
    root.querySelector('.hd-media__apps .hd-btn').click();
    await Promise.resolve();
    await Promise.resolve();
    expect(calls).toEqual([
      ['remote', 'turn_on', 'remote.office_harmony_hub', { activity: 'Watch PC 2' }],
      ['remote', 'turn_on', 'remote.office_tv', { activity: 'com.plexapp.android' }],
    ]);
  });

  it('the office card drives the hub — as the boards author it', async () => {
    /* The live desk and phone-home boards carried `media_player.office_tv_2`
     * with its apps and NO power entity, so "Turn on" powered the TV directly
     * and left the Harmony (and the physical remote) behind. The fixture
     * boards now carry the wiring the memory records; this reads the card's
     * config off them so the contract and the boards cannot drift apart. */
    const { readFileSync } = await import('node:fs');
    const { resolve } = await import('node:path');
    const boards = resolve(import.meta.dirname, '../../e2e/fixtures/boards');
    for (const [file, id] of [['desk.json', 'd_tv'], ['phone-home.json', 'o_tv']]) {
      const board = JSON.parse(readFileSync(resolve(boards, file), 'utf8'));
      const card = board.pages.flatMap((page) => page.widgets).find((widget) => widget.id === id);
      expect(card, `${file} carries ${id}`).toBeDefined();
      expect(card.config).toMatchObject({
        entity_id: 'media_player.office_tv_2',
        power_entity: 'remote.office_harmony_hub',
        power_activity: 'Watch PC 2',
        app_entity: 'remote.office_tv',
      });

      const calls = [];
      const off = { state: 'off', attributes: { supported_features: 384 } };
      const root = mediaWidget.render({
        config: card.config,
        state: off,
        states: { [card.config.entity_id]: off },
        actions: {},
        callService: (domain, service, data) => {
          calls.push([domain, service, data.target.entity_id, data.serviceData]);
          return Promise.resolve();
        },
        notify: () => {},
      });
      root.querySelector('.hd-media__turnon').click();
      expect(calls).toEqual([
        ['remote', 'turn_on', 'remote.office_harmony_hub', { activity: 'Watch PC 2' }],
      ]);
    }
  });
});
describe('naming the running app like a person would (#125)', async () => {
  const { mediaWidget } = await import('./media.js');
  const shape = (app_name) => ({
    config: { entity_id: 'media_player.tv', apps: 'Plex=com.plexapp.android' },
    state: { state: 'on', attributes: { supported_features: 384, app_name } },
    states: {},
    actions: {},
    callService: () => Promise.resolve(),
  });

  it('reads a package id back through the authored chips', () => {
    const root = mediaWidget.render(shape('com.plexapp.android'));
    expect(root.querySelector('.hd-media__artist').textContent).toBe('Plex');
  });

  it('shows nothing for an unmatched package id — keys are not subtitles', () => {
    const root = mediaWidget.render(shape('com.google.android.apps.tv.launcherx'));
    expect(root.querySelector('.hd-media__artist').textContent).toBe('');
  });

  it('keeps a human-readable app name as-is', () => {
    const root = mediaWidget.render(shape('Netflix'));
    expect(root.querySelector('.hd-media__artist').textContent).toBe('Netflix');
  });
});
describe('the media card speaks the now-playing idiom (#127)', async () => {
  const { mediaWidget } = await import('./media.js');
  const ctx = (state) => ({
    config: { entity_id: 'media_player.office_sonos' },
    state, states: {}, actions: {},
    callService: () => Promise.resolve(),
  });

  it('a playing track earns the thin progress line', () => {
    const root = mediaWidget.render(ctx({
      state: 'playing',
      attributes: { media_title: 'Song', media_duration: 200, media_position: 50 },
    }));
    const progress = root.querySelector('.hd-media__progress');
    expect(progress.hidden).toBe(false);
    // scaleX rather than width, so the stylesheet can glide it on the
    // compositor between updates (#113).
    expect(progress.querySelector('i').style.transform).toBe('scaleX(0.2500)');
    expect(root.querySelector('.hd-media__playpause')).not.toBeNull();
  });

  it('live audio with no duration shows no line at all', () => {
    const root = mediaWidget.render(ctx({
      state: 'playing', attributes: { media_title: 'Radio' },
    }));
    expect(root.querySelector('.hd-media__progress').hidden).toBe(true);
  });
});

/* Batch 1a, commit 1: the tile's face is a phase, not a string set. */
describe('the tile reads a phase, not a state string', () => {
  const ctx = (state, attributes = {}) => ({
    config: { entity_id: 'media_player.kitchen' },
    state: { entity_id: 'media_player.kitchen', state, attributes },
    states: { 'media_player.kitchen': { entity_id: 'media_player.kitchen', state, attributes } },
    actions: {},
    callService: () => Promise.resolve(),
  });

  it('a buffering tile keeps the now-playing face and wears the pause glyph', () => {
    // On HEAD this was a contradiction: `MEDIA_ACTIVE_STATES` held
    // 'buffering' so `is-idle` was off, while `state === 'playing'` did not
    // so `is-on` was off too — a card with the playing face and the play
    // glyph for the second a speaker spends fetching. Both are asserted.
    const root = media.render(ctx('buffering', { media_title: 'Song' }));
    expect(root.classList.contains('is-on')).toBe(true);
    expect(root.classList.contains('is-idle')).toBe(false);
  });

  it('a speaker in standby draws the off face, not the idle sentence', () => {
    const root = media.render(ctx('standby', { supported_features: 128 + 256 }));
    expect(root.querySelector('.hd-tile__value').textContent).not.toBe('Nothing playing');
    expect(root.classList.contains('is-off')).toBe(true);
  });

  it('a player that says only "on" still says On', () => {
    // D-f: `playerPhase` folds 'on' into `idle`, and the tile deliberately
    // keeps its strict `'idle'` string so this row does not change words.
    const root = media.render(ctx('on'));
    expect(root.querySelector('.hd-tile__value').textContent).not.toBe('Nothing playing');
  });
});

/* Batch 1a, commit 3: holding a tile opens a sheet that knows the board. */
describe('holding a tile: which rooms the sheet offers', () => {
  const GROUPING = 524288 | 1 | 16 | 32 | 4 | 16384;
  const speaker = (id, name, extra = {}) => [id, {
    entity_id: id, state: 'playing',
    attributes: {
      friendly_name: name, supported_features: GROUPING, volume_level: 0.4, ...extra,
    },
  }];
  const states = () => Object.fromEntries([
    speaker('media_player.kitchen', 'Kitchen'),
    speaker('media_player.living_room', 'Living room'),
    speaker('media_player.bedroom', 'Bedroom'),
    speaker('media_player.office', 'Office'),
    speaker('media_player.living_room_tv', 'Living room TV', { device_class: 'tv' }),
  ]);
  const ctxFor = (config, dashboard) => {
    const map = states();
    return {
      config, actions: {}, state: map['media_player.kitchen'], states: map,
      dashboard, callService: () => Promise.resolve(), notify: () => {},
    };
  };
  const rows = () => [...document.querySelectorAll('.hd-room')].map((n) => n.dataset.entity);

  afterEach(() => { closeAllDetails(); document.body.replaceChildren(); });

  it("offers the board's rooms, not the subscribed house", () => {
    const root = media.render(ctxFor(
      { entity_id: 'media_player.kitchen' },
      { media_players: ['media_player.kitchen', 'media_player.living_room'] },
    ));
    document.body.append(root);
    root._openMedia();
    // `speakersIn` handed this sheet all five subscribed players, television
    // included. The board named two; the rest of the house's music speakers
    // follow, and the television never appears.
    expect(rows()).toEqual([
      // the subject, then the board's rooms in authored order…
      'media_player.kitchen', 'media_player.living_room',
      // …then the rest of the house's music speakers, sorted by entity id.
      'media_player.bedroom', 'media_player.office',
    ]);
    expect(rows()).not.toContain('media_player.living_room_tv');
  });

  it('a tile with a named set still offers exactly those rooms', () => {
    // An authored `entity_ids` is named intent and wins over the derivation.
    const root = media.render(ctxFor(
      {
        entity_id: 'media_player.kitchen',
        entity_ids: ['media_player.kitchen', 'media_player.bedroom'],
      },
      { media_players: ['media_player.kitchen', 'media_player.living_room'] },
    ));
    document.body.append(root);
    root._openMedia();
    expect(rows()).toEqual(['media_player.kitchen', 'media_player.bedroom']);
  });
});
