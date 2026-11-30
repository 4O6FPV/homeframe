/**
 * A media tile that is a set of speakers — FR-W-2's media widget, extended per
 * the direct ask: "how do we pick which speaker or group of speakers a media
 * widget drives... a media widget that accepts several players and treats them
 * as a group".
 *
 * The design has one idea: the *set* is configuration, the *member to drive* is
 * resolved live. Sonos moves "playing" between members as groups form and break,
 * so anything captured at render time controls the wrong room an hour later.
 */

import { describe, expect, it } from 'vitest';

import { activePlayerOf } from './media.js';
import { chooseActive } from '../runtime/nowplaying.js';

const player = (state, extra = {}) => ({ state, attributes: { ...extra } });

describe('which member of a set the tile drives', () => {
  const config = { entity_ids: ['media_player.office_l', 'media_player.office_r'] };

  it('drives the playing member', () => {
    const states = {
      'media_player.office_l': player('idle'),
      'media_player.office_r': player('playing'),
    };
    expect(activePlayerOf(config, states)).toBe('media_player.office_r');
  });

  it('falls back to the paused member, then the first', () => {
    expect(activePlayerOf(config, {
      'media_player.office_l': player('idle'),
      'media_player.office_r': player('paused'),
    })).toBe('media_player.office_r');
    // An idle pair still resolves: a tile you cannot start playing from is a
    // tile with no reason to exist.
    expect(activePlayerOf(config, {
      'media_player.office_l': player('idle'),
      'media_player.office_r': player('idle'),
    })).toBe('media_player.office_l');
  });

  it('treats a single entity_id exactly as before', () => {
    expect(activePlayerOf({ entity_id: 'media_player.kitchen' }, {
      'media_player.kitchen': player('idle'),
    })).toBe('media_player.kitchen');
  });

  it('prefers the set over the anchor when both are given', () => {
    // The builder requires entity_id; the set refines it. The set winning is
    // what makes adding speakers to an existing tile do something.
    expect(activePlayerOf(
      { entity_id: 'media_player.kitchen', entity_ids: ['media_player.office_l'] },
      { 'media_player.office_l': player('playing'), 'media_player.kitchen': player('playing') },
    )).toBe('media_player.office_l');
  });

  it('resolves to null with nothing configured, not to a crash', () => {
    expect(activePlayerOf({}, {})).toBeNull();
    expect(activePlayerOf(null, null)).toBeNull();
  });
});

describe('which player the dock prefers', () => {
  const states = {
    'media_player.kitchen': player('playing', {
      group_members: ['media_player.kitchen', 'media_player.living'],
    }),
    'media_player.living': player('playing', {
      group_members: ['media_player.kitchen', 'media_player.living'],
    }),
    'media_player.bedroom_shield': player('playing'),
  };

  it('derives without a preference, largest group first — the old behaviour', () => {
    expect(chooseActive(states)).toBe('media_player.kitchen');
  });

  it('lets the board outrank the derivation', () => {
    // The bedroom bar showing the kitchen's dinner music because that group is
    // larger is the rules working and wrong anyway.
    expect(chooseActive(states, { preferred: ['media_player.bedroom_shield'] }))
      .toBe('media_player.bedroom_shield');
  });

  it('falls back to the house rather than leaving no bar at all (#128)', () => {
    /* This test asserted the opposite until 2 Aug 2026, and the reversal is
     * deliberate rather than a regression.
     *
     * #128 made the board's players a hard *scope* by direct instruction: the
     * kitchen's dinner music does not belong on the bedroom's bar. That still
     * holds and is covered by the test above — when the scope has a candidate,
     * the scope wins.
     *
     * What it also did, unintentionally, was let the scope produce *no bar*.
     * Reported from the office: music playing, the status strip reading
     * "4 playing", and no transport anywhere — nothing to pause, no volume, no
     * title. The desk board is scoped to `media_player.office` and the music
     * had started on a different player, so this returned null and the dock
     * set `hidden`.
     *
     * Suppressing the wrong room's music is a matter of taste. Leaving someone
     * unable to stop audible music is a broken panel, so the scope now decides
     * *which* player the bar is about and never whether there is one. */
    const kitchenOnly = {
      'media_player.kitchen': player('playing'),
      'media_player.bedroom_shield': player('idle'),
    };
    expect(chooseActive(kitchenOnly, { preferred: ['media_player.bedroom_shield'] }))
      .toBe('media_player.kitchen');
    expect(chooseActive(kitchenOnly)).toBe('media_player.kitchen');
  });

  it('counts a member of a preferred group as preferred', () => {
    // Joining the office pair to the kitchen is still the office playing: the
    // group leader carries the stream, and disowning it because the *leader* is
    // not in the list would hide exactly the music the preference names.
    expect(chooseActive(states, { preferred: ['media_player.living'] }))
      .toBe('media_player.kitchen');
  });
});
