/**
 * Live detail screens — the third surface stops being a snapshot.
 *
 * Every detail screen used to freeze at the moment it opened. The full-page
 * player's progress stood still for a whole song, its play glyph never flipped
 * when somebody pressed pause in the next room, a group's member rows went
 * stale, and a track change left the previous album's art on a 400px square.
 * The fix is one contract: an opener hands `openDetail` an
 * `update(states, changed)`, and the runtime's states handler calls
 * `updateOpenDetails` on every batch.
 *
 * The rules this pins are the ones that are easy to get wrong in the other
 * direction: a CLOSED screen must receive nothing (a repaint into a detached
 * screen is a leak, and a search screen repainted from a state batch would
 * lose the query being typed), and a finger down outranks the house.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { el } from '../core/dom.js';
import { openGroupDetail } from './group.js';
import { openLightDetail } from './light.js';
import { openMediaDetail } from './media.js';
import { openMusicSearch } from './music.js';
import {
  closeAllDetails,
  closeDetail,
  openDetail,
  updateOpenDetails,
} from './screen.js';

const KITCHEN = 'media_player.kitchen';
const LIVING = 'media_player.living';

/** Pause | previous | next | volume | play | grouping. */
const ALL = 1 | 16 | 32 | 4 | 16384 | 524288;

function player(overrides = {}) {
  return {
    state: 'playing',
    attributes: {
      friendly_name: 'Kitchen',
      supported_features: ALL,
      media_title: 'Birdland',
      media_artist: 'Weather Report',
      media_content_id: 'spotify:track:birdland',
      entity_picture: '/art/birdland.jpg',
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
    actions: {},
    callService: vi.fn(() => Promise.resolve()),
    notify: vi.fn(),
  };
}

const q = (selector) => document.querySelector(selector);

beforeEach(() => {
  document.body.replaceChildren();
  Element.prototype.setPointerCapture = vi.fn();
  Element.prototype.releasePointerCapture = vi.fn();
});

afterEach(() => {
  closeAllDetails();
  vi.useRealTimers();
});

// --- the contract itself ----------------------------------------------------

describe('the update contract', () => {
  it('a fed state push repaints the open screen', () => {
    const update = vi.fn();
    openDetail({ title: 'Thing', body: el('div'), update });
    updateOpenDetails({ 'light.a': { state: 'on' } }, ['light.a']);
    expect(update).toHaveBeenCalledTimes(1);
    expect(update.mock.calls[0][0]).toEqual({ 'light.a': { state: 'on' } });
    expect(update.mock.calls[0][1]).toEqual(['light.a']);
  });

  it('a closed screen receives nothing', () => {
    // A repaint into a screen that has left the document is a leak at best,
    // and at worst it is a timer holding a whole DOM tree alive.
    const update = vi.fn();
    openDetail({ title: 'Thing', body: el('div'), update });
    closeDetail();
    updateOpenDetails({ 'light.a': { state: 'on' } }, ['light.a']);
    expect(update).not.toHaveBeenCalled();
  });

  it('a suspended parent keeps updating under the screen above it', () => {
    // Back must not land on a screen describing ten minutes ago.
    const parent = vi.fn();
    const child = vi.fn();
    openDetail({ title: 'Group', body: el('div'), update: parent });
    openDetail({ title: 'Member', body: el('div'), update: child });
    updateOpenDetails({}, []);
    expect(parent).toHaveBeenCalledTimes(1);
    expect(child).toHaveBeenCalledTimes(1);
  });

  it('a screen with no updater is simply left alone', () => {
    openDetail({ title: 'Thing', body: el('div') });
    expect(() => updateOpenDetails({}, [])).not.toThrow();
  });
});

// --- the media screen -------------------------------------------------------

describe('the full-page player glides', () => {
  it('flips the play glyph and its label when the house pauses it', () => {
    const states = { [KITCHEN]: player() };
    openMediaDetail(KITCHEN, ctxWith(states), { speakers: [KITCHEN] });
    expect(q('.hd-transport__btn.is-primary').getAttribute('aria-label')).toBe('Pause');

    updateOpenDetails({ [KITCHEN]: player({}) && { ...player(), state: 'paused' } }, [KITCHEN]);
    expect(q('.hd-transport__btn.is-primary').getAttribute('aria-label')).toBe('Play');
  });

  it('a track change swaps the art and the words', () => {
    openMediaDetail(KITCHEN, ctxWith({ [KITCHEN]: player() }), { speakers: [KITCHEN] });
    // Through the backend's picture proxy — HA's host-relative art URL is a
    // silent 404 against the panel's own origin.
    expect(q('.hd-art').getAttribute('src')).toBe(
      `/api/ha/picture?entity_id=${KITCHEN}&v=${encodeURIComponent('/art/birdland.jpg')}`,
    );
    expect(q('.hd-now__text b').textContent).toBe('Birdland');

    updateOpenDetails(
      {
        [KITCHEN]: player({
          media_content_id: 'spotify:track:teentown',
          media_title: 'Teen Town',
          entity_picture: '/art/teentown.jpg',
        }),
      },
      [KITCHEN],
    );
    expect(q('.hd-art').getAttribute('src')).toBe(
      `/api/ha/picture?entity_id=${KITCHEN}&v=${encodeURIComponent('/art/teentown.jpg')}`,
    );
    expect(q('.hd-now__text b').textContent).toBe('Teen Town');
  });

  it('re-marks the room rows as speakers join and leave', () => {
    const states = {
      [KITCHEN]: player(),
      [LIVING]: player({ friendly_name: 'Living room' }),
    };
    openMediaDetail(KITCHEN, ctxWith(states), { speakers: [KITCHEN, LIVING] });
    const living = () => q(`.hd-room[data-entity="${LIVING}"]`);
    expect(living().classList.contains('is-on')).toBe(false);

    updateOpenDetails(
      {
        [KITCHEN]: player({ group_members: [KITCHEN, LIVING] }),
        [LIVING]: player({ friendly_name: 'Living room' }),
      },
      [KITCHEN],
    );
    expect(living().classList.contains('is-on')).toBe(true);
    expect(living().querySelector('.hd-room__name').getAttribute('aria-pressed')).toBe('true');
    // The section's own count says so too.
    expect(q('.hd-detail__label').textContent).toBe('Playing in 2 of 2');
  });

  it('the progress line moves between state batches, not only on them', () => {
    // The dock's rule, on the big screen: `media_position` is reported once
    // and `media_position_updated_at` carries the clock from there, so a
    // playing track's line has to advance on its own or it reads as stuck.
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-07-31T12:00:00Z'));
    const states = {
      [KITCHEN]: player({
        media_position: 100,
        media_position_updated_at: '2026-07-31T12:00:00Z',
      }),
    };
    openMediaDetail(KITCHEN, ctxWith(states), { speakers: [KITCHEN] });
    const width = () => q('.hd-scrub i').style.width;
    const before = width();

    vi.advanceTimersByTime(30_000);
    expect(width()).not.toBe(before);
  });

  it('stops ticking when the screen goes', () => {
    // A second-by-second repaint into a detached tree is a timer holding a
    // whole DOM tree alive, on a panel that runs for months.
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-07-31T12:00:00Z'));
    const states = {
      [KITCHEN]: player({
        media_position: 100,
        media_position_updated_at: '2026-07-31T12:00:00Z',
      }),
    };
    const screen = openMediaDetail(KITCHEN, ctxWith(states), { speakers: [KITCHEN] });
    const fill = screen.root.querySelector('.hd-scrub i');
    closeDetail();
    const parked = fill.style.width;
    vi.advanceTimersByTime(60_000);
    expect(fill.style.width).toBe(parked);
  });
});

// --- the group and light screens -------------------------------------------

describe('the group screen repaints its members', () => {
  const IDS = ['light.a', 'light.b'];
  const open = (states) =>
    openGroupDetail({ name: 'Kitchen', entityIds: IDS, domain: 'light' }, ctxWith(states));

  it('a member turning on lights its row and its dot', () => {
    open({
      'light.a': { state: 'on', attributes: { brightness: 255 } },
      'light.b': { state: 'off', attributes: {} },
    });
    const rowB = () => q('.hd-member[data-entity="light.b"]');
    expect(rowB().classList.contains('is-on')).toBe(false);

    updateOpenDetails(
      {
        'light.a': { state: 'on', attributes: { brightness: 255 } },
        'light.b': { state: 'on', attributes: { brightness: 128 } },
      },
      ['light.b'],
    );
    expect(rowB().classList.contains('is-on')).toBe(true);
    expect(rowB().querySelector('.hd-member__state').textContent).toBe('On · 50%');
  });

  it('the master dial and its caption follow the room', () => {
    open({
      'light.a': { state: 'on', attributes: { brightness: 255 } },
      'light.b': { state: 'off', attributes: {} },
    });
    expect(q('.hd-ring__caption').textContent).toBe('1 of 2 on');

    updateOpenDetails(
      {
        'light.a': { state: 'on', attributes: { brightness: 255 } },
        'light.b': { state: 'on', attributes: { brightness: 255 } },
      },
      ['light.b'],
    );
    expect(q('.hd-ring__caption').textContent).toBe('All 2 · tap to turn off');
  });

  it('a finger on the ring outranks the house', () => {
    // The ring already gives the finger priority (ring.js's setValue refuses
    // while dragging); the live repaint must go through that door, not round
    // it. Otherwise a state batch mid-drag yanks the dial out from under the
    // thumb — the room jumping while you are setting it.
    open({
      'light.a': { state: 'on', attributes: { brightness: 255 } },
      'light.b': { state: 'on', attributes: { brightness: 255 } },
    });
    const ring = q('.hd-ring');
    ring.getBoundingClientRect = () => ({ left: 0, top: 0, width: 200, height: 200 });
    // A press at nine o'clock: on the dial, well away from the dead zone.
    // jsdom has no PointerEvent, so the properties the handler reads are
    // defined onto a MouseEvent — the same shape ring.test.js uses.
    const press = new MouseEvent('pointerdown', { bubbles: true, cancelable: true });
    Object.defineProperty(press, 'clientX', { value: 0 });
    Object.defineProperty(press, 'clientY', { value: 100 });
    Object.defineProperty(press, 'pointerId', { value: 1 });
    ring.dispatchEvent(press);
    const held = ring.style.getPropertyValue('--ring-fraction');

    updateOpenDetails(
      {
        'light.a': { state: 'on', attributes: { brightness: 26 } },
        'light.b': { state: 'on', attributes: { brightness: 26 } },
      },
      ['light.a', 'light.b'],
    );
    expect(ring.style.getPropertyValue('--ring-fraction')).toBe(held);
  });
});

describe('the light screen repaints its dial and chips', () => {
  const CTX = () =>
    ctxWith({
      'light.desk': {
        entity_id: 'light.desk',
        state: 'on',
        attributes: {
          supported_color_modes: ['hs'],
          brightness: 128,
          effect_list: ['Bermuda', 'Sunrise'],
          effect: 'Bermuda',
        },
      },
    });

  it('an effect started elsewhere lights its chip', () => {
    openLightDetail('light.desk', CTX());
    // Effects live behind their own tab; the chips have to be on screen to
    // be asserted about.
    [...document.querySelectorAll('.hd-tabs2__tab')]
      .find((tab) => tab.textContent === 'Effects')
      .click();
    const chip = (name) =>
      [...document.querySelectorAll('.hd-fx')].find((node) => node.textContent === name);
    expect(chip('Bermuda').classList.contains('is-on')).toBe(true);

    updateOpenDetails(
      {
        'light.desk': {
          entity_id: 'light.desk',
          state: 'on',
          attributes: {
            supported_color_modes: ['hs'],
            brightness: 128,
            effect_list: ['Bermuda', 'Sunrise'],
            effect: 'Sunrise',
          },
        },
      },
      ['light.desk'],
    );
    expect(chip('Sunrise').classList.contains('is-on')).toBe(true);
    expect(chip('Bermuda').classList.contains('is-on')).toBe(false);
  });

  it('a light switched off says so under the dial', () => {
    openLightDetail('light.desk', CTX());
    expect(q('.hd-ring__caption').textContent).toBe('On');

    updateOpenDetails(
      { 'light.desk': { entity_id: 'light.desk', state: 'off', attributes: {} } },
      ['light.desk'],
    );
    expect(q('.hd-ring__caption').textContent).toBe('Off');
  });
});

// --- the music screen -------------------------------------------------------

describe('the music screen keeps the search it is in the middle of', () => {
  it('refreshes availability without touching the query or the selection', async () => {
    const screen = openMusicSearch({
      api: {
        musicSearch: vi.fn(() => Promise.resolve({ results: {} })),
        musicPlayers: vi.fn(() =>
          Promise.resolve({
            players: [
              { id: LIVING, name: 'Living room', playing: false, available: true },
              { id: KITCHEN, name: 'Kitchen', playing: false, available: true },
            ],
          }),
        ),
        musicPlay: vi.fn(),
      },
      notify: vi.fn(),
      states: {},
    });
    await Promise.resolve();
    await Promise.resolve();

    screen._field.value = 'weather report';
    const chosen = [...document.querySelectorAll('.hd-roomchip')].map((chip) =>
      chip.getAttribute('aria-pressed'),
    );

    updateOpenDetails({ [KITCHEN]: player() }, [KITCHEN]);

    // The typed query survives a state batch, and so does which rooms are
    // pressed — this screen is a piece of work in progress, not a readout.
    expect(screen._field.value).toBe('weather report');
    expect(
      [...document.querySelectorAll('.hd-roomchip')].map((chip) =>
        chip.getAttribute('aria-pressed'),
      ),
    ).toEqual(chosen);
    // But the kitchen now says it is playing.
    expect(q(`.hd-roomchip[data-player="${KITCHEN}"]`).textContent).toContain('Playing');
  });
});
