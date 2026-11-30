/**
 * Media detail.
 *
 * The rooms column is the reason this screen exists — a house with four
 * speakers is not asking "is this playing" but "is it playing in the bedroom,
 * and can it stop". So most of what is pinned here is the grouping: who is in
 * it, who may leave, and what happens for a player that cannot group at all.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { FEATURE, formatTime, groupOf, openMediaDetail, progressOf, supports } from './media.js';
import { ICONS } from '../core/icons.js';
import { closeAllDetails, closeDetail, updateOpenDetails } from './screen.js';

const KITCHEN = 'media_player.kitchen';
const LIVING = 'media_player.living';
const BEDROOM = 'media_player.bedroom';

/** Pause | previous | next | volume | play | grouping. */
const ALL = FEATURE.PAUSE | FEATURE.PREVIOUS | FEATURE.NEXT |
  FEATURE.VOLUME_SET | FEATURE.PLAY | FEATURE.GROUPING;

function player(overrides = {}) {
  return {
    state: 'playing',
    attributes: {
      friendly_name: 'Kitchen',
      supported_features: ALL,
      media_title: 'Birdland',
      media_artist: 'Weather Report',
      media_duration: 357,
      media_position: 134,
      volume_level: 0.55,
      ...overrides,
    },
  };
}

function ctxWith(states) {
  return {
    states,
    callService: vi.fn(() => Promise.resolve()),
    notify: vi.fn(),
  };
}

beforeEach(() => {
  document.body.replaceChildren();
});

afterEach(() => {
  closeAllDetails();
});

describe('reading the player', () => {
  it('reads supported features as bits', () => {
    expect(supports({ attributes: { supported_features: ALL } }, FEATURE.GROUPING)).toBe(true);
    expect(supports({ attributes: { supported_features: FEATURE.PLAY } }, FEATURE.GROUPING)).toBe(false);
  });

  it('says no rather than guessing when features are missing', () => {
    expect(supports({ attributes: {} }, FEATURE.NEXT)).toBe(false);
    expect(supports(null, FEATURE.NEXT)).toBe(false);
  });

  it('takes the group from the player, falling back to just itself', () => {
    expect(groupOf({ attributes: { group_members: [KITCHEN, LIVING] } }, KITCHEN))
      .toEqual([KITCHEN, LIVING]);
    // A player that groups without reporting it would otherwise show a rooms
    // list claiming nothing is playing while music comes out of the kitchen.
    expect(groupOf({ attributes: {} }, KITCHEN)).toEqual([KITCHEN]);
  });

  it('has no progress without a duration', () => {
    expect(progressOf({ attributes: { media_position: 10 } })).toBeNull();
    expect(progressOf({ attributes: { media_duration: 0, media_position: 0 } })).toBeNull();
  });

  it('clamps progress that has run past the end', () => {
    // A paused stream keeps reporting a position while the duration stands
    // still, which paints a bar wider than its track.
    expect(progressOf({ attributes: { media_duration: 100, media_position: 140 } })).toBe(1);
  });

  it('formats a time as minutes and seconds', () => {
    expect(formatTime(134)).toBe('2:14');
    expect(formatTime(5)).toBe('0:05');
    expect(formatTime(undefined)).toBe('');
  });
});

describe('the screen', () => {
  function open(states, options) {
    const ctx = ctxWith(states);
    openMediaDetail(KITCHEN, ctx, options);
    return ctx;
  }

  it('names the track and who made it', () => {
    open({ [KITCHEN]: player() });
    expect(document.querySelector('.hd-now__text b').textContent).toBe('Birdland');
    expect(document.querySelector('.hd-now__text span').textContent).toContain('Weather Report');
  });

  it('offers pause while playing and play when stopped', () => {
    open({ [KITCHEN]: player() });
    expect(document.querySelector('.hd-transport__btn.is-primary').getAttribute('aria-label'))
      .toBe('Pause');

    closeDetail();
    open({ [KITCHEN]: { ...player(), state: 'paused' } });
    expect(document.querySelector('.hd-transport__btn.is-primary').getAttribute('aria-label'))
      .toBe('Play');
  });

  it('disables rather than hides a control the player lacks', () => {
    // A row of controls that shuffles between tracks is worse than one with a
    // dead button in a fixed place.
    open({ [KITCHEN]: player({ supported_features: FEATURE.PLAY | FEATURE.PAUSE }) });
    const next = [...document.querySelectorAll('.hd-transport__btn')]
      .find((n) => n.getAttribute('aria-label') === 'Next');
    expect(next).not.toBeNull();
    expect(next.hasAttribute('disabled')).toBe(true);
  });

  it('shows a placeholder rather than a broken image with no artwork', () => {
    open({ [KITCHEN]: player({ entity_picture: undefined }) });
    expect(document.querySelector('.hd-art--blank')).not.toBeNull();
  });

  it('hides the progress bar for a stream that has no length', () => {
    open({ [KITCHEN]: player({ media_duration: undefined }) });
    // Present but hidden, not absent: the screen is live now, and a live
    // station that starts reporting a duration mid-track has to be able to
    // show its line without the screen being rebuilt.
    expect(document.querySelector('.hd-scrub').hidden).toBe(true);
    expect(document.querySelector('.hd-times').hidden).toBe(true);
  });
});

describe('which rooms', () => {
  const STATES = {
    [KITCHEN]: player({ group_members: [KITCHEN, LIVING] }),
    [LIVING]: player({ friendly_name: 'Living room' }),
    [BEDROOM]: player({ friendly_name: 'Bedroom', state: 'idle' }),
  };

  function open() {
    const ctx = ctxWith(STATES);
    openMediaDetail(KITCHEN, ctx, { speakers: [KITCHEN, LIVING, BEDROOM] });
    return ctx;
  }

  it('lists every speaker, with the one you opened first', () => {
    open();
    const rows = [...document.querySelectorAll('.hd-room')].map((n) => n.dataset.entity);
    expect(rows).toEqual([KITCHEN, LIVING, BEDROOM]);
  });

  it('marks the rooms that are actually playing', () => {
    open();
    const on = [...document.querySelectorAll('.hd-room.is-on')].map((n) => n.dataset.entity);
    expect(on).toEqual([KITCHEN, LIVING]);
  });

  it('says how many rooms are in it', () => {
    open();
    expect(document.querySelector('.hd-detail__label').textContent).toBe('Playing in 2 of 3');
  });

  it('joins a room that is not playing', () => {
    const ctx = open();
    document.querySelector(`[data-entity="${BEDROOM}"] .hd-room__name`).click();
    expect(ctx.callService).toHaveBeenCalledWith('media_player', 'join', {
      target: { entity_id: KITCHEN },
      serviceData: { group_members: [BEDROOM] },
    });
  });

  it('drops a room that is, by asking that room to leave', () => {
    const ctx = open();
    document.querySelector(`[data-entity="${LIVING}"] .hd-room__name`).click();
    expect(ctx.callService).toHaveBeenCalledWith('media_player', 'unjoin', {
      target: { entity_id: LIVING },
      serviceData: {},
    });
  });

  it('will not let the source leave its own group', () => {
    // Unjoining the leader stops the music everywhere, which is never what the
    // tap meant.
    open();
    const leader = document.querySelector(`[data-entity="${KITCHEN}"] .hd-room__name`);
    expect(leader.hasAttribute('disabled')).toBe(true);
    expect(leader.textContent).toContain('Playing from here');
  });

  it('sets one room’s volume without touching the others', () => {
    const ctx = open();
    document
      .querySelector(`[data-entity="${LIVING}"] .hd-room__volume`)
      .dispatchEvent(new KeyboardEvent('keydown', { key: 'End', bubbles: true }));

    expect(ctx.callService).toHaveBeenCalledWith('media_player', 'volume_set', {
      target: { entity_id: LIVING },
      serviceData: { volume_level: 1 },
    });
  });

  it('says so plainly for a player that cannot be grouped', () => {
    const ctx = ctxWith({ [KITCHEN]: player({ supported_features: FEATURE.PLAY }) });
    openMediaDetail(KITCHEN, ctx, { speakers: [KITCHEN, LIVING] });
    expect(document.querySelectorAll('.hd-room')).toHaveLength(0);
    expect(document.querySelector('.hd-detail__note').textContent).toContain('cannot be grouped');
  });

  it('disables the volume for a room that cannot be reached', () => {
    const ctx = ctxWith({
      [KITCHEN]: player({ group_members: [KITCHEN] }),
      [LIVING]: { state: 'unavailable', attributes: {} },
    });
    openMediaDetail(KITCHEN, ctx, { speakers: [KITCHEN, LIVING] });
    const row = document.querySelector(`[data-entity="${LIVING}"]`);
    expect(row.classList.contains('is-unavailable')).toBe(true);
    expect(row.querySelector('.hd-room__volume').getAttribute('aria-disabled')).toBe('true');
  });
});

describe('the rooms column is labelled (the sheet audit)', () => {
  it('each room says its volume as a figure beside the bar', () => {
    const ctx = ctxWith({ [KITCHEN]: player() });
    openMediaDetail(KITCHEN, ctx, { speakers: [KITCHEN] });
    const room = document.querySelector('.hd-room');
    expect(room.querySelector('.hd-room__level').textContent).toBe('55%');
    // Live: a state batch moves the figure with the bar.
    updateOpenDetails({ [KITCHEN]: player({ volume_level: 0.3 }) }, [KITCHEN]);
    expect(room.querySelector('.hd-room__level').textContent).toBe('30%');
  });

  it('a player that cannot set volume shows no figure rather than a lie', () => {
    const ctx = ctxWith({
      [KITCHEN]: player({ supported_features: ALL & ~FEATURE.VOLUME_SET }),
    });
    openMediaDetail(KITCHEN, ctx, { speakers: [KITCHEN] });
    expect(document.querySelector('.hd-room__level').textContent).toBe('');
  });
});

/* Batch 1a, commit 1: the transport reads a phase. */
describe('the transport reads a phase, not a state string', () => {
  const primary = () => document.querySelector('.hd-transport button[data-primary]')
    ?? [...document.querySelectorAll('.hd-transport button')][1];

  it('offers Pause while the player is buffering', () => {
    const ctx = ctxWith({ [KITCHEN]: player({}) });
    ctx.states[KITCHEN].state = 'buffering';
    openMediaDetail(KITCHEN, ctx, { speakers: [KITCHEN] });
    const button = primary();
    expect(button.getAttribute('aria-label')).toBe('Pause');
    expect(button.querySelector('svg path').getAttribute('d')).toBe(ICONS.pause.d);
    button.click();
    expect(ctx.callService).toHaveBeenCalledWith('media_player', 'media_pause', {
      target: { entity_id: KITCHEN },
      serviceData: {},
    });
  });

  it('repaints through a batch: playing, buffering, paused', () => {
    const ctx = ctxWith({ [KITCHEN]: player({}) });
    openMediaDetail(KITCHEN, ctx, { speakers: [KITCHEN] });
    const labels = [];
    const read = () => labels.push(primary().getAttribute('aria-label'));
    read();
    for (const next of ['buffering', 'paused']) {
      const state = player({});
      state.state = next;
      updateOpenDetails({ [KITCHEN]: state }, [KITCHEN]);
      read();
    }
    expect(labels).toEqual(['Pause', 'Pause', 'Play']);
  });
});

/* Batch 1a, commit 3: the sheet derives its own rooms. */
describe('which rooms, when the caller names none', () => {
  const HOUSE = () => {
    const speaker = (id, name, extra = {}) => [id, {
      entity_id: id, state: 'playing',
      attributes: {
        friendly_name: name, supported_features: ALL, volume_level: 0.4, ...extra,
      },
    }];
    return Object.fromEntries([
      speaker(KITCHEN, 'Kitchen', { group_members: [KITCHEN] }),
      speaker('media_player.living_room', 'Living room'),
      speaker('media_player.bedroom', 'Bedroom'),
      speaker('media_player.office', 'Office'),
      speaker('media_player.bathroom', 'Bathroom'),
      speaker('media_player.garage', 'Garage'),
      speaker('media_player.patio', 'Patio'),
      // A television, which the sheet must never list unless it is the
      // subject, and a Sonos playing the television's audio through itself.
      speaker('media_player.living_room_tv', 'Living room TV', { device_class: 'tv' }),
      speaker('media_player.soundbar', 'Soundbar', { source: 'TV' }),
    ]);
  };
  const board = { media_players: [KITCHEN, 'media_player.living_room'] };
  const rows = () => [...document.querySelectorAll('.hd-room')].map((n) => n.dataset.entity);

  it('derives its own rooms when the caller names none', () => {
    const ctx = ctxWith(HOUSE());
    ctx.dashboard = board;
    openMediaDetail(KITCHEN, ctx);
    const listed = rows();
    // The subject first, then the board's rooms in the order it authored
    // them, then the rest of the house's music speakers sorted by id.
    expect(listed.slice(0, 2)).toEqual([KITCHEN, 'media_player.living_room']);
    // The nine-player house minus the two televisions, with the subject
    // listed once although it reports itself in its own group_members.
    expect(listed).not.toContain('media_player.living_room_tv');
    expect(listed).not.toContain('media_player.soundbar');
    expect(new Set(listed).size).toBe(listed.length);
    expect(listed).toHaveLength(7);
  });

  it('the numerator and the denominator count the same list', () => {
    // A group member with no state in `states` is not drawn, so it must not
    // be counted either — a header that counts rooms the sheet does not draw
    // is the "1 of 9" pointing the other way.
    const states = {
      [KITCHEN]: player({ group_members: [KITCHEN, 'media_player.ghost'] }),
      [LIVING]: player({ friendly_name: 'Living room' }),
    };
    const ctx = ctxWith(states);
    ctx.dashboard = { media_players: [KITCHEN, LIVING] };
    openMediaDetail(KITCHEN, ctx);
    expect(rows()).toEqual([KITCHEN, LIVING]);
    expect(document.querySelector('.hd-detail__label').textContent).toBe('Playing in 1 of 2');
  });
});
