import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';

import { runtimeCssFiles } from '../../tools/runtime-css.mjs';

import { choresFor, eventLine, isPhoneFace, PHONE_SECTIONS, phoneCameras, phoneLayout, quickTiles, roomSummary, whoIsHome } from './window-phone.js';
import { miniSource, PAUSED_KEEP_MS } from './window-phone-player.js';


function docWith(held) {
  const doc = document.implementation.createHTMLDocument('x');
  const canvas = doc.createElement('div');
  canvas.className = 'hd-canvas';
  if (held) canvas.dataset.held = held;
  doc.body.append(canvas);
  return doc;
}

describe('the phone face', () => {
  it('is the face on a phone, never on a tablet or a wall, and a board can opt out', () => {
    expect(isPhoneFace({}, docWith('phone'))).toBe(true);
    expect(isPhoneFace({}, docWith('tablet'))).toBe(false);
    expect(isPhoneFace({}, docWith(null))).toBe(false);
    expect(isPhoneFace({ phone: false }, docWith('phone'))).toBe(false);
    expect(isPhoneFace({ face: 'bedside' }, docWith('phone'))).toBe(false);
    expect(isPhoneFace({ face: 'phone' }, docWith(null))).toBe(true);
  });

  it('lays a home board and an away board out differently', () => {
    expect(phoneLayout({}).sections).toEqual(PHONE_SECTIONS.home);
    expect(phoneLayout({ phone: { context: 'away' } })).toEqual({ context: 'away', sections: PHONE_SECTIONS.away });
    expect(PHONE_SECTIONS.away).toContain('security');
    expect(PHONE_SECTIONS.home).toContain('rooms');
    expect(PHONE_SECTIONS.away.indexOf('cameras')).toBeLessThan(PHONE_SECTIONS.away.indexOf('climate'));
    expect(phoneLayout({ phone: { sections: ['cameras', 7, 'status'] } }).sections).toEqual(['cameras', 'status']);
  });

  it('has a person’s own day and chores near the top (#90)', () => {
    expect(PHONE_SECTIONS.home.slice(0, 3)).toEqual(['status', 'today', 'chores']);
    expect(PHONE_SECTIONS.away).toContain('today');
    expect(PHONE_SECTIONS.away).not.toContain('chores');
    const at = new Date(2026, 11, 3, 9, 30);
    const now = new Date(2026, 11, 3, 8, 0);
    expect(eventLine({ all_day: true })).toBe('All day');
    expect(eventLine({ start_ms: at.getTime(), location: 'Clinic' }, now)).toMatch(/^9:30\s?AM · .*Clinic/);
    expect(eventLine({ start_ms: at.getTime() }, new Date(2026, 11, 3, 10, 0))).toBe('Now');
    expect(eventLine({})).toBe('');
    const view = { people: [
      { id: 'person_sam', chores: [{ id: 'a', state: 'due' }, { id: 'b', state: 'done' }, { id: 'c', state: 'late' }] },
      { id: 'person_alex', chores: [{ id: 'd', state: 'due' }] },
    ] };
    expect(choresFor(view, 'person_sam').map((c) => c.id)).toEqual(['a', 'c']);
    expect(choresFor(view, null)).toEqual([]);
    expect(choresFor(null, 'person_sam')).toEqual([]);
  });

  it('orders the cameras as the phone says, with the board’s labels', () => {
    const config = { cameras: [{ camera: 'a', label: 'Patio' }, { camera: 'b', label: 'Front' }], phone: { cameras: ['b', { camera: 'a', label: 'Garden' }, 'c'] } };
    expect(phoneCameras(config)).toEqual([
      { camera: 'b', label: 'Front' }, { camera: 'a', label: 'Garden' }, { camera: 'c', label: 'c' },
    ]);
    expect(phoneCameras({ tiles: [{ kind: 'camera', camera: 'x', label: 'X' }] })).toEqual([{ camera: 'x', label: 'X' }]);
  });

  it('puts in Quick only what has no section of its own', () => {
    const tiles = [
      { kind: 'light', entity: 'light.a' }, { kind: 'climate', entity: 'climate.a' }, { kind: 'camera', camera: 'a' },
      { kind: 'timer', entity: 'timer.k' }, { kind: 'media', entity: 'media_player.k' },
      { kind: 'entity', entity: 'sensor.car_battery' }, { kind: 'cover', entities: ['cover.blind'] },
    ];
    const kinds = quickTiles({ tiles, car: { battery: 'sensor.car_battery' } }).map((t) => t.kind);
    expect(kinds).toEqual(['timer', 'media', 'cover']);
    expect(quickTiles({ tiles, phone: { quick: [] } })).toEqual([]);
  });

  it('says who is home in words', () => {
    const name = (p) => p.id;
    expect(whoIsHome([{ id: 'A', state: 'home' }, { id: 'B', state: 'home' }], name)).toBe('A and B are home');
    expect(whoIsHome([{ id: 'A', state: 'home' }, { id: 'B', state: 'home' }, { id: 'C', state: 'home' }], name))
      .toBe('A, B and C are home');
    expect(whoIsHome([{ id: 'A', state: 'home' }, { id: 'B', state: 'not_home' }], name)).toBe('A is home · B is out');
    expect(whoIsHome([{ id: 'A', state: 'not_home' }, { id: 'B', state: 'Work' }], name)).toBe('Nobody’s home');
    expect(whoIsHome([{ id: 'A', state: 'unknown' }], name)).toBe('');
  });

  it('isolates a right-to-left name and zone in who is home', () => {
    const name = (p) => p.id;
    expect(whoIsHome([{ id: 'שירה', state: 'home' }, { id: 'B', state: 'בית ספר' }], name))
      .toBe('\u2068שירה\u2069 is home · B is at \u2068בית ספר\u2069');
  });

  it('sums a room up in one line', () => {
    const states = {
      'light.a': { state: 'on' }, 'light.b': { state: 'off' },
      'sensor.t': { state: '70.6', attributes: { unit_of_measurement: '°F' } },
      'cover.c': { state: 'open', attributes: { current_position: 40 } },
    };
    expect(roomSummary({ lights: ['light.a', 'light.b'], sensors: ['sensor.t'], covers: ['cover.c'] }, states))
      .toEqual({ text: '1 of 2 on · 71° · 1 blind open', on: true });
    expect(roomSummary({ lights: ['light.b'] }, states)).toEqual({ text: 'Lights off', on: false });
  });

  it('keeps the page scrolling and its sheets fixed (the scroll root cause)', () => {
    const css = readFileSync(runtimeCssFiles().find((file) => file.endsWith('/phone.css')), 'utf8');
    expect(css).toMatch(/:root\.hd-phone \.hd-wincard \{[^}]*position: relative !important/);
    expect(css).toMatch(/container-type: normal !important/);
    expect(css).toMatch(/overscroll-behavior-y: auto/);
    expect(css).toMatch(/\.hd-win--phone \.hd-win__overlay \{[^}]*position: fixed/);
    expect(css).toMatch(/env\(safe-area-inset-bottom/);
  });
});

describe('the mini player', () => {
  const speaker = (state, extra = {}) => ({ state, attributes: { media_title: 'Song', media_artist: 'Band', friendly_name: 'Kitchen', ...extra } });

  it('follows the music mode session first', () => {
    const session = {
      active: true,
      rooms: [{ id: 'k', name: 'Kitchen', in: true }, { id: 'b', name: 'Bedroom', in: false }],
      now_playing: { title: 'T', artist: 'A', state: 'playing', image: null },
    };
    const s = miniSource(session, { 'media_player.k': speaker('playing') });
    expect(s).toMatchObject({ kind: 'session', title: 'T', where: 'Kitchen', playing: true, rooms: ['Kitchen'] });
  });

  it('shows a speaker playing, and nothing when nothing plays', () => {
    expect(miniSource(null, { 'media_player.k': speaker('playing') })).toMatchObject({ kind: 'speaker', entity: 'media_player.k', playing: true });
    expect(miniSource(null, { 'media_player.k': speaker('idle') })).toBeNull();
  });

  it('keeps a paused speaker it was showing, for a while', () => {
    const states = { 'media_player.k': speaker('paused') };
    expect(miniSource(null, states)).toBeNull();
    const now = 1_000_000;
    expect(miniSource(null, states, { kept: { id: 'media_player.k', since: now - 1000 }, now })).toMatchObject({ playing: false });
    expect(miniSource(null, states, { kept: { id: 'media_player.k', since: now - PAUSED_KEEP_MS - 1 }, now })).toBeNull();
  });

  describe('a video on a wall screen', () => {
    const wall = (state, extra = {}) => ({ state, attributes: { media_title: 'A film', friendly_name: 'Den Player', homeframe_screen: 'den', device_class: 'tv', media_content_type: 'video', ...extra } });

    it('takes the bar when no music plays, with stop in place of next', () => {
      const s = miniSource(null, { 'media_player.den': wall('playing') });
      expect(s).toMatchObject({ kind: 'wall', entity: 'media_player.den', title: 'A film', where: 'Den', playing: true });
    });

    it('lets music that plays win, and shows a paused video only with nothing else', () => {
      const states = { 'media_player.k': speaker('playing'), 'media_player.den': wall('playing') };
      expect(miniSource(null, states)).toMatchObject({ kind: 'speaker' });
      expect(miniSource(null, { 'media_player.den': wall('paused') })).toMatchObject({ kind: 'wall', playing: false });
      expect(miniSource(null, { 'media_player.den': wall('idle', { media_title: undefined }) })).toBeNull();
    });

    it('does not take a television that is not a Homeframe screen', () => {
      const tv = { state: 'playing', attributes: { media_title: 'Show', device_class: 'tv', media_content_type: 'video', friendly_name: 'Shield' } };
      expect(miniSource(null, { 'media_player.shield': tv })).toBeNull();
    });
  });
});
