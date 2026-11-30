/**
 * D2, over the boards the house actually runs.
 *
 * `playing.test.js` proves the functions behave. This one proves the three
 * numbers that disagreed on the glass cannot disagree any more: the sheet's
 * rooms list, the strip's "N playing" count and the set "pause all" acts on
 * are all derived here from `playing.js` and nothing else, over the six live
 * board fixtures and one state map seeded from the media ladder.
 *
 * The bugs it pins the fix for: "Playing in 1 of 9" with the leader listed
 * twice (the sheet read `speakersIn`, which was the whole subscribed house
 * until batch 1a commit 3 deleted it);
 * "5 playing" printed beside a two-room dock; and "pause all" silencing the
 * living room television because nothing filtered it.
 *
 * The board JSON is read rather than imported so a fixture rename is a
 * failure here, and the census at the foot floors what was examined so a
 * rename cannot instead make this suite pass by matching nothing.
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

import { groupOf, playingIn, scopeOf, speakersFor } from './playing.js';
import {
  grouped2, idle, paused, playingShort, tvAudio,
} from '../../e2e/fixtures/media-states.mjs';

const BOARD_NAMES = ['bedroom', 'desk', 'kitchen', 'livingroom', 'phone', 'phone-home'];
const board = (name) => JSON.parse(readFileSync(
  join(import.meta.dirname, '../../e2e/fixtures/boards', `${name}.json`), 'utf8',
));
const BOARDS = Object.fromEntries(BOARD_NAMES.map((name) => [name, board(name)]));

/**
 * Which ladder rungs this file actually seeded, recorded by `seed` rather
 * than typed beside it. A hand-written list is a census that cannot fall: it
 * reports five whatever the fixtures below become, which is precisely the
 * "green probe examining nothing" the census exists to catch.
 */
const RUNGS_USED = new Set();

/** A ladder rung is `[state, attributes]`; a surface reads a state object. */
const seed = (entityId, make, overrides = {}) => {
  RUNGS_USED.add(make.name);
  const [state, attributes] = make(entityId, overrides);
  return [entityId, { entity_id: entityId, state, attributes }];
};

const P = (name) => `media_player.${name}`;

/**
 * The house: nine players, which is the "1 of 9" the sheet used to print.
 * Two of them are televisions by two different mechanisms — a `device_class`
 * and a Sonos switched to its TV input — because one filter that catches only
 * the easy one is how the living room got silenced.
 */
const states = Object.fromEntries([
  seed(P('kitchen'), grouped2),
  seed(P('living_room'), grouped2),
  seed(P('bedroom'), paused),
  seed(P('office_sonos'), idle),
  // The desk board names this one and no tile anywhere drives it.
  seed(P('office'), idle),
  seed(P('office_tv_2'), playingShort, { device_class: 'tv' }),
  seed(P('lg_living_room_oled_tv'), tvAudio),
  seed(P('tablet'), idle),
  seed(P('study_speaker'), idle),
]);

/** The three derivations, from playing.js and nothing else. */
const dockRooms = (b) => scopeOf(b).filter((id) => states[id]);
const stripPlaying = (b) => playingIn(states, { scope: scopeOf(b) });
const pauseAll = stripPlaying;

const TVS = [P('office_tv_2'), P('lg_living_room_oled_tv')];

describe('D2 — the sheet is no longer "1 of 9 with a duplicate"', () => {
  const check = (name, subject) => {
    const b = BOARDS[name];
    const scope = scopeOf(b);
    const list = speakersFor(subject, b, states);

    expect(list[0], `${name}: the subject is first`).toBe(subject);
    expect(new Set(list).size, `${name}: no duplicate`).toBe(list.length);
    expect(list.slice(0, scope.length), `${name}: the board's rooms, as authored`)
      .toEqual(scope);
    for (const tv of TVS) expect(list, `${name}: no television`).not.toContain(tv);
    return list;
  };

  it('the kitchen: leader first, its partner second, no television', () => {
    const list = check('kitchen', P('kitchen'));
    expect(speakersFor(P('kitchen'), BOARDS.kitchen, states, { house: false }))
      .toEqual([P('kitchen'), P('living_room')]);
    // The numerator the sheet prints is honest: the members it claims are
    // playing are members it is actually listing.
    const members = groupOf(states[P('kitchen')], P('kitchen'));
    expect(members.filter((m) => list.includes(m)).length).toBe(2);
  });

  it('the bedroom: a scope of one, the subject plus a TV-free house tail', () => {
    const list = check('bedroom', P('bedroom'));
    expect(list.length).toBeGreaterThan(1);
  });

  it('phone-home: a scope of four, all four present in authored order', () => {
    const list = check('phone-home', P('living_room'));
    expect(list.slice(0, 4)).toEqual([
      P('living_room'), P('kitchen'), P('office_sonos'), P('bedroom'),
    ]);
  });
});

describe("D2 — the strip's count can no longer outrun the dock's rooms", () => {
  const TABLE = {
    kitchen: { scope: ['kitchen', 'living_room'], playing: ['kitchen', 'living_room'] },
    livingroom: { scope: ['living_room', 'kitchen'], playing: ['kitchen', 'living_room'] },
    bedroom: { scope: ['bedroom'], playing: [] },
    desk: { scope: ['office'], playing: [] },
    phone: {
      scope: ['living_room', 'kitchen', 'office_sonos', 'bedroom'],
      playing: ['kitchen', 'living_room'],
    },
    'phone-home': {
      scope: ['living_room', 'kitchen', 'office_sonos', 'bedroom'],
      playing: ['kitchen', 'living_room'],
    },
  };

  it('every board matches the table, literally', () => {
    for (const [name, row] of Object.entries(TABLE)) {
      const b = BOARDS[name];
      expect(scopeOf(b), `${name}: scope`).toEqual(row.scope.map(P));
      expect(dockRooms(b), `${name}: the dock's rooms`).toEqual(row.scope.map(P));
      expect(stripPlaying(b), `${name}: the strip's count`).toEqual(row.playing.map(P));
    }
  });

  it("scopeOf is the board's own media_players, on all six", () => {
    for (const name of BOARD_NAMES) {
      expect(scopeOf(BOARDS[name]), name).toEqual(BOARDS[name].media_players);
    }
  });

  it('what the strip counts is always a subset of what the dock shows', () => {
    for (const name of BOARD_NAMES) {
      const rooms = dockRooms(BOARDS[name]);
      for (const id of stripPlaying(BOARDS[name])) {
        expect(rooms, `${name}: ${id} counted but not a dock room`).toContain(id);
      }
    }
  });
});

describe('D2 — no television in "pause all"', () => {
  it('neither television survives the filter on any board', () => {
    for (const name of BOARD_NAMES) {
      for (const tv of TVS) expect(pauseAll(BOARDS[name]), `${name}`).not.toContain(tv);
    }
  });

  it('and the filter is doing the work, not matching nothing', () => {
    const unfiltered = playingIn(states, { musicOnly: false });
    for (const tv of TVS) expect(unfiltered).toContain(tv);
    const filtered = playingIn(states);
    for (const tv of TVS) expect(filtered).not.toContain(tv);
    expect(filtered).toEqual([P('kitchen'), P('living_room')]);
  });
});

describe("D2 — the desk's odd shape, pinned rather than fixed", () => {
  // desk.json's scope is ['media_player.office'] while its only media tile
  // drives media_player.office_tv_2, and media_player.office has no tile
  // anywhere. Both facts stay; what is asserted is that the rule survives them.
  it('the television is first when it is the subject', () => {
    expect(scopeOf(BOARDS.desk)).toEqual([P('office')]);
    expect(speakersFor(P('office_tv_2'), BOARDS.desk, states)[0]).toBe(P('office_tv_2'));
  });

  it('and appears nowhere when it is not', () => {
    expect(speakersFor(P('office'), BOARDS.desk, states)).not.toContain(P('office_tv_2'));
  });
});

describe('D2 — the census, so a fixture rename cannot pass by matching nothing', () => {
  it('reports and floors what it examined', () => {
    const scopeEntries = BOARD_NAMES.reduce((n, name) => n + scopeOf(BOARDS[name]).length, 0);
    const players = Object.keys(states).filter((id) => id.startsWith('media_player.'));
    const census = {
      boards: BOARD_NAMES.length,
      scopeEntries,
      players: players.length,
      rungs: RUNGS_USED.size,
      rungNames: [...RUNGS_USED].sort().join(','),
    };
    expect(census.boards, JSON.stringify(census)).toBe(6);
    expect(census.scopeEntries, JSON.stringify(census)).toBeGreaterThanOrEqual(11);
    expect(census.players, JSON.stringify(census)).toBe(9);
    expect(census.rungs, JSON.stringify(census)).toBeGreaterThanOrEqual(5);
  });
});
