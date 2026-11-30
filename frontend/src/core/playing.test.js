/**
 * `core/playing.js`, against the code it supersedes.
 *
 * The point of this file is not that `playerPhase` returns the strings its
 * docstring says. It is that every predicate this module replaces is
 * *derivable* from the phase — so batch 1a can delete the incumbent and the
 * glass does not move — and that the two places where it deliberately is not
 * derivable are named, asserted and attributed to a batch.
 *
 * The incumbents were imported here rather than transcribed while they still
 * existed. Batch 1a deleted `MEDIA_ACTIVE_STATES`, the dock's `PLAYING` and
 * `HOLDING` and the dock's own `isMusic`, so the parity `it`s that named them
 * went with them: a parity test whose incumbent is gone is a copy of this
 * module comparing itself. Each was replaced by a behavioural test at the
 * consumer, in the same commit. `chooseActive` stays imported — it is still
 * live code, and the phase it now derives from is worth pinning.
 */

import { readdirSync, readFileSync } from 'node:fs';
import { join, relative } from 'node:path';

import { describe, expect, it } from 'vitest';

import {
  entityFor,
  entityIndex,
  groupOf,
  isMusic,
  LEGACY_PHASES,
  matchMusicPlayer,
  PHASES,
  playerPhase,
  playingIn,
  scopeOf,
  speakersFor,
} from './playing.js';
import { chooseActive } from '../runtime/nowplaying.js';
import { LADDER } from '../../e2e/fixtures/media-states.mjs';

/** Every string Home Assistant emits for a media_player, plus the nulls. */
const STATE_STRINGS = [
  'playing', 'paused', 'buffering', 'idle', 'off', 'standby', 'on', 'unavailable', 'unknown',
];
const NON_STATES = [undefined, null, {}, { state: null }];

/** A ladder rung as a state object, the shape a surface actually reads. */
const rung = (make, entityId = 'media_player.kitchen', overrides = {}) => {
  const [state, attributes] = make(entityId, overrides);
  return { entity_id: entityId, state, attributes };
};
const LADDER_STATES = Object.entries(LADDER).map(([name, make]) => [name, rung(make)]);

/** Source with block and line comments removed, so a citation is not a hit. */
const stripComments = (source) => source
  .replace(/\/\*[\s\S]*?\*\//g, '')
  .replace(/(^|[^:])\/\/.*$/gm, '$1');

const BOARDS = ['bedroom', 'desk', 'kitchen', 'livingroom', 'phone', 'phone-home'];
const boardJson = (name) => JSON.parse(readFileSync(
  join(import.meta.dirname, '../../e2e/fixtures/boards', `${name}.json`), 'utf8',
));

describe('playerPhase — the one phase', () => {
  it('folds buffering into playing', () => {
    expect(playerPhase({ state: 'playing' })).toBe('playing');
    expect(playerPhase({ state: 'buffering' })).toBe('playing');
  });

  it('keeps paused its own phase', () => {
    expect(playerPhase({ state: 'paused' })).toBe('paused');
  });

  it('folds standby into off', () => {
    expect(playerPhase({ state: 'off' })).toBe('off');
    expect(playerPhase({ state: 'standby' })).toBe('off');
  });

  it('calls a missing, null or unavailable state unavailable', () => {
    expect(playerPhase({ state: 'unavailable' })).toBe('unavailable');
    for (const value of NON_STATES) expect(playerPhase(value)).toBe('unavailable');
  });

  it('calls everything else idle', () => {
    for (const value of ['idle', 'on', 'unknown']) {
      expect(playerPhase({ state: value })).toBe('idle');
    }
  });

  it('only ever answers with a declared phase', () => {
    for (const value of [...STATE_STRINGS.map((s) => ({ state: s })), ...NON_STATES]) {
      expect(PHASES).toContain(playerPhase(value));
    }
    expect(Object.isFrozen(PHASES)).toBe(true);
    expect(Object.isFrozen(LEGACY_PHASES)).toBe(true);
  });
});

describe('supersession — every legacy predicate derives from the phase', () => {
  const everyState = [
    ...STATE_STRINGS.map((s) => [s, { state: s }]),
    ...LADDER_STATES,
  ];

  it('chooseActive picks exactly the music players whose phase is playing', () => {
    for (const [name, state] of everyState) {
      const id = 'media_player.kitchen';
      const picked = chooseActive({ [id]: state }, { includePaused: false }) === id;
      expect(picked, `${name} (${state.state})`)
        .toBe(playerPhase(state) === 'playing' && isMusic(state));
    }
  });
});

describe('isMusic — the same television test the dock already makes', () => {
  const SYNTHETIC = [
    ['a bare state', {}],
    ['device_class tv', { device_class: 'tv' }],
    ['device_class speaker', { device_class: 'speaker' }],
    ['source TV', { source: 'TV' }],
    ['source tv lowercase', { source: 'tv' }],
    ['source Home Theater', { source: 'Home Theater' }],
    ['source home theater SAT', { source: 'home theater sat' }],
    ['source HDMI 2', { source: 'HDMI 2' }],
    ['source hdmi', { source: 'hdmi' }],
    ['source Spotify', { source: 'Spotify' }],
    ['app_id tv', { app_id: 'tv' }],
    ['app_id TV uppercase', { app_id: 'TV' }],
    ['app_id spotify', { app_id: 'spotify' }],
    ['hometheater content id', { media_content_id: 'x-sonos-htastream:RINCON:hometheater' }],
    ['spotify content id', { media_content_id: 'x-sonos-spotify:track' }],
    ['content type video', { media_content_type: 'video' }],
    ['content type movie', { media_content_type: 'movie' }],
    ['content type tvshow', { media_content_type: 'tvshow' }],
    ['content type episode', { media_content_type: 'episode' }],
    ['content type channel', { media_content_type: 'channel' }],
    ['content type music', { media_content_type: 'music' }],
  ];

  it('answers every synthetic shape the dock used to answer for itself', () => {
    // The dock's own copy of this function is gone (batch 1a); these are the
    // shapes its parity test used to walk, asserted directly.
    const EXPECTED = {
      'a bare state': true, 'device_class tv': false, 'device_class speaker': true,
      'source TV': false, 'source tv lowercase': false, 'source Home Theater': false,
      'source home theater SAT': false, 'source HDMI 2': false, 'source hdmi': false,
      'source Spotify': true, 'app_id tv': false, 'app_id TV uppercase': false,
      'app_id spotify': true, 'hometheater content id': false,
      'spotify content id': true, 'content type video': false, 'content type movie': false,
      'content type tvshow': false, 'content type episode': false,
      'content type channel': false, 'content type music': true,
    };
    for (const [name, attributes] of SYNTHETIC) {
      expect(isMusic({ state: 'playing', attributes }), name).toBe(EXPECTED[name]);
    }
    expect(isMusic(undefined)).toBe(true);
  });

  it('rejects the tvAudio rung — a Sonos on its TV input is not music', () => {
    expect(isMusic(rung(LADDER.tvAudio, 'media_player.living_room'))).toBe(false);
  });

  it('reads device_class off the registry when the state carries none', () => {
    const state = { state: 'playing', attributes: { media_title: 'Something' } };
    const id = 'media_player.shield_android_tv';
    expect(isMusic(state)).toBe(true);
    expect(isMusic(state, { registry: { [id]: { device_class: 'tv' } }, entityId: id }))
      .toBe(false);
    expect(isMusic(state, {
      registry: { [id]: { original_device_class: 'tv' } }, entityId: id,
    })).toBe(false);
  });

  it("today's registry payload — {area_id} only — changes nothing", () => {
    const id = 'media_player.kitchen';
    const registry = { [id]: { area_id: 'kitchen', area_name: 'Kitchen' } };
    for (const [name, state] of LADDER_STATES) {
      expect(isMusic(state, { registry, entityId: id }), name).toBe(isMusic(state));
    }
  });

  it('a state that declares its own device_class beats the registry', () => {
    const id = 'media_player.living_room';
    const state = { state: 'playing', attributes: { device_class: 'speaker' } };
    expect(isMusic(state, { registry: { [id]: { device_class: 'tv' } }, entityId: id }))
      .toBe(true);
  });
});

describe('the record of what batch 1a changed, written against literals', () => {
  /* Not a parity check any more: the incumbents these compare against no
   * longer exist, so each legacy set is spelled out as the literal it was.
   * That is a record of a widening this batch made deliberately, and it is
   * not vacuous — the literal disagrees with the phase on the line below it. */
  it('widened the strict `state === "playing"` sites to include buffering', () => {
    // widgets/status.js:94, detail/media.js, detail/controls.js:472 and
    // pages/music.js all tested the string strictly before batch 1a.
    expect(playerPhase({ state: 'buffering' })).toBe('playing');
    expect('buffering' === 'playing').toBe(false);
    expect(LEGACY_PHASES.strictPlaying).toEqual(['playing']);
  });

  it('calls standby off, where every legacy set only called it "not active"', () => {
    expect(playerPhase({ state: 'standby' })).toBe('off');
    // widgets/favorites.js MEDIA_ACTIVE_STATES, as it read until batch 1a.
    expect(['playing', 'paused', 'buffering'].includes('standby')).toBe(false);
    // runtime/nowplaying.js HOLDING, as it read until batch 1a.
    expect(['playing', 'buffering', 'paused'].includes('standby')).toBe(false);
  });
});

describe('scopeOf is the board\u2019s scope', () => {
  /* `pages/music.js`'s `boardPlayers` was the incumbent and batch 1a commit 2
   * deleted it, so these are direct assertions over the same shapes rather
   * than a comparison against a function that no longer exists. */
  it('agrees with the field on all six live boards', () => {
    for (const name of BOARDS) {
      const board = boardJson(name);
      expect(scopeOf(board), name).toEqual(board.media_players);
    }
  });

  it('answers the eight edge shapes', () => {
    // The name the field was born with. No stored board changes meaning.
    expect(scopeOf({ dock_players: ['media_player.a'] })).toEqual(['media_player.a']);
    // Both present: the new name wins.
    expect(scopeOf({ media_players: ['media_player.a'], dock_players: ['media_player.b'] }))
      .toEqual(['media_player.a']);
    // A non-array is not a scope.
    expect(scopeOf({ media_players: 'media_player.a' })).toEqual([]);
    // A non-string member, and a member outside the media_player domain: a
    // scope entry is an HA entity id, and silently accepting a Music
    // Assistant player id would produce chips that match nothing.
    expect(scopeOf({ media_players: ['media_player.a', 'light.x', 42, null] }))
      .toEqual(['media_player.a']);
    expect(scopeOf({ media_players: ['ma-kitchen', 42, null, 'light.kitchen'] })).toEqual([]);
    // An empty list, and no board at all.
    expect(scopeOf({ media_players: [] })).toEqual([]);
    expect(scopeOf(null)).toEqual([]);
    expect(scopeOf(undefined)).toEqual([]);
    expect(scopeOf({})).toEqual([]);
    // Authored order is preserved: the first entry is the room the panel
    // hangs in, and it is the music face's default selection.
    expect(scopeOf({ media_players: ['media_player.b', 'media_player.a'] }))
      .toEqual(['media_player.b', 'media_player.a']);
  });

  it("the board's scope has one reader", () => {
    /* If this names a file, that file is a consumer nobody listed — and a
     * second reader of `media_players` is how the dock's scope and the music
     * face's scope came to be two questions in the first place. */
    const root = join(import.meta.dirname, '..');
    const offenders = [];
    const walk = (dir) => {
      for (const entry of readdirSync(dir, { withFileTypes: true })) {
        const full = join(dir, entry.name);
        // The crawl gate's fixture house writes a board's config, as a test does.
        if (entry.isDirectory()) { if (entry.name !== 'harness') walk(full); continue; }
        if (!entry.name.endsWith('.js') || entry.name.includes('.test.')) continue;
        const source = stripComments(readFileSync(full, 'utf8'));
        if (/media_players|dock_players/.test(source)) offenders.push(relative(root, full));
      }
    };
    walk(root);
    expect(offenders).toEqual(['core/playing.js']);
  });
});

describe('groupOf — moved, unchanged', () => {
  const KITCHEN = 'media_player.kitchen';
  const LIVING = 'media_player.living_room';

  it('reports the group the player reports', () => {
    expect(groupOf({ attributes: { group_members: [KITCHEN, LIVING] } }, KITCHEN))
      .toEqual([KITCHEN, LIVING]);
  });

  it('falls back to just this one', () => {
    expect(groupOf({ attributes: {} }, KITCHEN)).toEqual([KITCHEN]);
    expect(groupOf(undefined, KITCHEN)).toEqual([KITCHEN]);
    expect(groupOf({ attributes: { group_members: [] } }, KITCHEN)).toEqual([KITCHEN]);
  });
});

describe('matchMusicPlayer — moved, unchanged (favorites.test.js:98-127, copied)', () => {
  const PLAYERS = [
    { id: 'ma_kitchen', name: 'Kitchen' },
    { id: 'ma_office', name: 'Office' },
    { id: 'ma_office2', name: 'Office 2' },
  ];

  it('matches exactly, then punctuation-blind', () => {
    expect(matchMusicPlayer(PLAYERS, 'kitchen')?.id).toBe('ma_kitchen');
    expect(matchMusicPlayer(PLAYERS, 'Office-2')?.id).toBe('ma_office2');
    expect(matchMusicPlayer(PLAYERS, 'Office')?.id).toBe('ma_office');
    expect(matchMusicPlayer(PLAYERS, 'Offi')).toBeNull();
  });

  it('answers nothing for nothing', () => {
    expect(matchMusicPlayer(PLAYERS, '')).toBeNull();
    expect(matchMusicPlayer(undefined, 'Kitchen')).toBeNull();
  });

  it('drops exactly one trailing device word', () => {
    expect(matchMusicPlayer(PLAYERS, 'Office Sonos')?.id).toBe('ma_office');
    expect(matchMusicPlayer(PLAYERS, 'Kitchen Speaker')?.id).toBe('ma_kitchen');
  });

  it('refuses when the trimmed name lands on more than one player', () => {
    const twins = [...PLAYERS, { id: 'ma_office_b', name: 'Office' }];
    expect(matchMusicPlayer(twins, 'Office Sonos')).toBeNull();
    expect(matchMusicPlayer(PLAYERS, 'Office North')).toBeNull();
  });
});

describe('speakersFor — the rooms list, in the only order that explains itself', () => {
  const KITCHEN = 'media_player.kitchen';
  const LIVING = 'media_player.living_room';
  const BEDROOM = 'media_player.bedroom';
  const TV = 'media_player.office_tv_2';

  const speaker = (state, extra = {}) => ({ state, attributes: { device_class: 'speaker', ...extra } });
  const states = {
    [KITCHEN]: speaker('playing', { group_members: [KITCHEN, LIVING] }),
    [LIVING]: speaker('playing', { group_members: [LIVING, KITCHEN] }),
    [BEDROOM]: speaker('idle'),
    [TV]: { state: 'playing', attributes: { device_class: 'tv' } },
  };
  const board = { media_players: [KITCHEN, LIVING, BEDROOM] };

  it('puts the subject first and never repeats it', () => {
    const list = speakersFor(KITCHEN, board, states);
    expect(list[0]).toBe(KITCHEN);
    expect(new Set(list).size).toBe(list.length);
  });

  it('puts the group before the rest of the scope, in group_members order', () => {
    expect(speakersFor(KITCHEN, board, states, { house: false }))
      .toEqual([KITCHEN, LIVING, BEDROOM]);
    expect(speakersFor(LIVING, board, states, { house: false }))
      .toEqual([LIVING, KITCHEN, BEDROOM]);
  });

  it('keeps the subject first even when it is not in the scope', () => {
    const list = speakersFor(BEDROOM, { media_players: [KITCHEN] }, states, { house: false });
    expect(list).toEqual([BEDROOM, KITCHEN]);
  });

  it('keeps a television when it IS the subject and drops it everywhere else', () => {
    expect(speakersFor(TV, board, states)[0]).toBe(TV);
    expect(speakersFor(KITCHEN, { media_players: [KITCHEN, TV] }, states)).not.toContain(TV);
  });

  it('drops a scope id with no state — there is nothing to draw', () => {
    const list = speakersFor(BEDROOM, { media_players: [BEDROOM, 'media_player.ghost'] },
      states, { house: false });
    expect(list).toEqual([BEDROOM]);
  });

  it('{house:false} truncates at the scope; the default appends the house by id', () => {
    const scoped = speakersFor(KITCHEN, { media_players: [KITCHEN] }, states, { house: false });
    expect(scoped).toEqual([KITCHEN, LIVING]);
    const full = speakersFor(KITCHEN, { media_players: [KITCHEN] }, states);
    expect(full).toEqual([KITCHEN, LIVING, BEDROOM]);
    expect(full.slice(2)).toEqual([...full.slice(2)].sort());
  });

  it('is deterministic whatever order the states keys arrive in', () => {
    const forward = speakersFor(KITCHEN, board, states);
    const reversed = Object.fromEntries(Object.entries(states).reverse());
    expect(speakersFor(KITCHEN, board, states)).toEqual(forward);
    expect(speakersFor(KITCHEN, board, reversed)).toEqual(forward);
  });

  it('answers with nothing for an empty board and no subject', () => {
    expect(speakersFor(null, {}, {})).toEqual([]);
    expect(speakersFor(null, null, states, { house: false })).toEqual([]);
  });
});

describe('playingIn — what the chip counts and what "pause all" acts on', () => {
  const states = {
    'media_player.kitchen': { state: 'buffering', attributes: { device_class: 'speaker' } },
    'media_player.bedroom': { state: 'paused', attributes: { device_class: 'speaker' } },
    'media_player.office_tv_2': { state: 'playing', attributes: { device_class: 'tv' } },
    'media_player.living_room': { state: 'playing', attributes: { device_class: 'speaker' } },
    'light.kitchen': { state: 'on', attributes: {} },
  };

  it('includes a buffering speaker and excludes a playing television', () => {
    expect(playingIn(states)).toEqual(['media_player.kitchen', 'media_player.living_room']);
  });

  it('includes the television when asked not to filter', () => {
    expect(playingIn(states, { musicOnly: false })).toContain('media_player.office_tv_2');
  });

  it('restricts to a scope and stays sorted', () => {
    expect(playingIn(states, { scope: ['media_player.living_room'] }))
      .toEqual(['media_player.living_room']);
    expect(playingIn(states, { scope: [] })).toEqual([]);
  });

  it('counts a grouped pair twice — one stream, two rooms, two answers', () => {
    /* Recorded rather than fixed. `playingIn` filters on domain, scope,
     * phase and `isMusic`; it never reads `group_members`, so two speakers
     * playing one stream print "2 playing" and offer "Pause all 2". That is
     * exactly what the whole-house `match` did before batch 1a, so nothing
     * moved — but the set shape is what makes the question ASKABLE (a
     * per-entity predicate cannot see the other member), and the strip's
     * comment must not claim an answer the module does not give. */
    const grouped = {
      'media_player.a': {
        state: 'playing',
        attributes: {
          device_class: 'speaker',
          group_members: ['media_player.a', 'media_player.b'],
        },
      },
      'media_player.b': {
        state: 'playing',
        attributes: {
          device_class: 'speaker',
          group_members: ['media_player.a', 'media_player.b'],
        },
      },
    };
    expect(playingIn(grouped)).toEqual(['media_player.a', 'media_player.b']);
  });

  it('answers with nothing for nothing', () => {
    expect(playingIn(null)).toEqual([]);
    expect(playingIn({})).toEqual([]);
  });
});

describe('entityIndex / entityFor — the bridge is a name', () => {
  // Unit-only, with literal player arrays: there is no Music Assistant mock
  // under e2e/fixtures/ and this lane may not add one. C1 owes `mock_ma.py`;
  // until it lands the bridge is proved here and nowhere on the glass.
  const PLAYERS = [
    { id: 'RINCON_1', name: 'Kitchen' },
    { id: 'RINCON_2', name: 'Office' },
    { id: 'RINCON_3', name: 'Office 2' },
  ];
  const named = (entityId, friendly) => [entityId, { state: 'idle', attributes: { friendly_name: friendly } }];
  const states = Object.fromEntries([
    named('media_player.kitchen', 'Kitchen'),
    named('media_player.office_sonos', 'Office Sonos'),
    named('media_player.garage', 'Garage'),
  ]);
  const scope = ['media_player.kitchen', 'media_player.office_sonos'];

  it('tries the reachable players first, then every player the server has', () => {
    /* `prefer` is the ordering preference; the full list is the fall-through.
     * Two players share a normalised name and only one is reachable. */
    const quiet = { id: 'RINCON_OLD', name: 'Kitchen', available: false };
    const live = { id: 'RINCON_NEW', name: 'Kitchen', available: true };
    const all = [quiet, live];
    const one = ['media_player.kitchen'];
    expect(entityIndex(all, one, states, { prefer: [live] }).index.get('RINCON_NEW'))
      .toBe('media_player.kitchen');
    // With no preference the list's own order decides, as it always did.
    expect([...entityIndex(all, one, states).index.keys()]).toEqual(['RINCON_OLD']);
  });

  it('a speaker Music Assistant reports unavailable is still the board\u2019s room, not missing', () => {
    /* The live regression: a Sonos that has gone quiet reports
     * `available: false`, so the music face's reachable list drops it — and
     * the desk accused its own board of naming a speaker MA "does not have"
     * while the same speaker sat in the server's list. */
    const quiet = { id: 'RINCON_1', name: 'Kitchen', available: false };
    const reachable = [{ id: 'RINCON_2', name: 'Office' }];
    const result = entityIndex([quiet, ...reachable], ['media_player.kitchen'], states, {
      prefer: reachable,
    });
    expect(result.missing).toEqual([]);
    expect(result.index.get('RINCON_1')).toBe('media_player.kitchen');
  });

  it('bridges the exact name and the device-suffix rung', () => {
    const { index, missing } = entityIndex(PLAYERS, scope, states);
    expect(index.get('RINCON_1')).toBe('media_player.kitchen');
    expect(index.get('RINCON_2')).toBe('media_player.office_sonos');
    expect(missing).toEqual([]);
  });

  it('leaves a player nothing claimed unresolved rather than guessing', () => {
    const { index } = entityIndex(PLAYERS, scope, states);
    expect(entityFor('RINCON_3', index)).toBeNull();
    expect(entityFor('RINCON_2', index)).toBe('media_player.office_sonos');
  });

  it('reports a scope entry that matches nothing instead of dropping it', () => {
    const { index, missing } = entityIndex(PLAYERS, [...scope, 'media_player.garage'], states);
    expect(missing).toEqual(['media_player.garage']);
    expect(index.size).toBe(2);
  });

  it('resolves neither when two entities both strip to the same player name', () => {
    // Two MA players called "Office", so the device-suffix rung lands on two
    // and answers for neither entity. Wrong-room music is worse than an error.
    const twins = [...PLAYERS, { id: 'RINCON_4', name: 'Office' }];
    const twinStates = Object.fromEntries([
      named('media_player.office_sonos', 'Office Sonos'),
      named('media_player.office_speaker', 'Office Speaker'),
    ]);
    const { index, missing } = entityIndex(
      twins, ['media_player.office_sonos', 'media_player.office_speaker'], twinStates,
    );
    expect(index.size).toBe(0);
    expect(missing).toEqual(['media_player.office_sonos', 'media_player.office_speaker']);
  });

  it('gives the first claim to the first board entry, and says where the second went', () => {
    const one = [{ id: 'RINCON_2', name: 'Office' }];
    const twinStates = Object.fromEntries([
      named('media_player.office_sonos', 'Office Sonos'),
      named('media_player.office_speaker', 'Office Speaker'),
    ]);
    const { index, missing, collided } = entityIndex(
      one, ['media_player.office_sonos', 'media_player.office_speaker'], twinStates,
    );
    expect(index.get('RINCON_2')).toBe('media_player.office_sonos');
    expect(index.size).toBe(1);
    // Nothing a board authored may vanish. The loser of a name collision is
    // not "matched nothing" — it matched a player somebody else had — so it
    // has its own bucket rather than muddying `missing`, which batch 1d
    // re-expresses partitionPlayers' own `missing` over.
    expect(collided).toEqual(['media_player.office_speaker']);
    expect(missing).toEqual([]);
    expect(index.size + missing.length + collided.length, 'every scope entry accounted for')
      .toBe(2);
  });

  it('leaves the whole-house default to the caller: an empty scope is empty', () => {
    // pages/music.js:146-149 `partitionPlayers` opens with "no configured
    // players means every player", which is right for a one-zone house and
    // is a decision about what to OFFER, not a fact about the bridge. Batch
    // 1d keeps that branch in the music face; this function must not grow a
    // second, quieter copy of it.
    expect(entityIndex(PLAYERS, [], states)).toEqual({
      index: new Map(), missing: [], collided: [],
    });
  });

  it('keeps board order', () => {
    const { index } = entityIndex(PLAYERS, [...scope].reverse(), states);
    expect([...index.keys()]).toEqual(['RINCON_2', 'RINCON_1']);
  });

  it('agrees between the two-argument and three-argument forms', () => {
    const { index } = entityIndex(PLAYERS, scope, states);
    for (const maId of ['RINCON_1', 'RINCON_2', 'RINCON_3']) {
      expect(entityFor(maId, PLAYERS, { scope, states })).toBe(entityFor(maId, index));
    }
  });

  it('answers with nothing for nothing', () => {
    expect(entityIndex(null, null, null))
      .toEqual({ index: new Map(), missing: [], collided: [] });
    expect(entityFor('RINCON_1', null)).toBeNull();
  });
});

describe('the closing guard', () => {
  it('there is one definition of "is playing"', () => {
    /* What stops a seventh definition appearing in 1b, 1c or 1d. Comments are
     * stripped first, so this module's own record of the predicates it
     * retired does not read as a second definition; a `playerPhase(...)`
     * comparison is stripped too, because that IS this definition being used.
     * What must not come back is a raw STATE compared to 'playing' — the
     * needle is `state === 'playing'`, which catches `state.state ===`,
     * `state?.state ===` and a destructured `state` alike, and does not
     * catch a `phase` that `playerPhase` produced — or a second membership
     * set spelling 'buffering' out. */
    const root = join(import.meta.dirname, '..');
    const PHASE_CALL = /playerPhase\((?:[^()]|\([^()]*\))*\)\s*[!=]==?\s*'[a-z]+'/g;
    // A raw state compared to something that is not a string literal.
    const INDIRECT = /\.state\s*[!=]==?\s*(?!['"`])[A-Za-z_$]/;
    const EXEMPT = new Map([
      // `activePlayerOf` (widgets/media.js:43) answers "which member of an
      // AUTHORED set is the live one" with `byState('playing') ??
      // byState('paused')`. It is board authoring rather than a house
      // question, the spec fences it to batch 1b with the tile, and it is
      // the seventh definition this guard knows about and cannot yet stop.
      ['widgets/media.js', 'activePlayerOf — batch 1b, with the tile'],
    ]);
    const offenders = [];
    const bitten = [];
    const walk = (dir) => {
      for (const entry of readdirSync(dir, { withFileTypes: true })) {
        const full = join(dir, entry.name);
        // The crawl gate's fixture house writes a board's config, as a test does.
        if (entry.isDirectory()) { if (entry.name !== 'harness') walk(full); continue; }
        if (!entry.name.endsWith('.js') || entry.name.includes('.test.')) continue;
        const path = relative(root, full);
        if (path === 'core/playing.js') continue;
        const source = stripComments(readFileSync(full, 'utf8')).replace(PHASE_CALL, 'PHASE');
        const needles = ["'buffering'", "state === 'playing'", 'MEDIA_ACTIVE_STATES', 'speakersIn'];
        for (const needle of needles) {
          if (source.includes(needle)) offenders.push(`${path}: ${needle}`);
        }
        /* The same definition written with the phase held in a variable —
         * `states?.[id]?.state === wanted` — which the literal needles walk
         * straight past. Only in a file that talks about media_player at
         * all, because a lock comparing `state.state === UNLOCKED` is not a
         * playing predicate and exempting four such files would eat the
         * check. One offender is left alive on purpose, named below. */
        if (INDIRECT.test(source) && source.includes('media_player') && !EXEMPT.has(path)) {
          offenders.push(`${path}: a state compared to a variable`);
        }
        if (INDIRECT.test(source) && EXEMPT.has(path)) bitten.push(path);
      }
    };
    walk(root);
    expect(offenders).toEqual([]);
    /* The exemption is counted, not just granted: when 1b rewrites
     * `activePlayerOf` the shape goes, and this line then fails until the
     * exemption goes with it. An exemption nobody can retire is how a green
     * guard comes to examine nothing. */
    expect(bitten).toEqual([...EXEMPT.keys()]);
  });
});
