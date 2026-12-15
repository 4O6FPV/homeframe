// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setFeaturesOff } from '../core/features.js';
import { fedWords } from './window-chores.js';
import { PET_UNDO_MS, installTiles, tileValue } from './window-tiles.js';

// The Pets fed tile (#157): what it says from the chores' answer, and what a press does.
const NOON = new Date(2026, 11, 14, 12, 0);
const iso = (h, m = 0) => new Date(2026, 11, 14, h, m).toISOString();
const pet = (more = {}) => ({ id: 'biscuit', name: 'Biscuit', species: 'dog', fed: [], ...more });
const said = (pets, now = NOON) => tileValue({ kind: 'pets', label: 'Pets fed' }, {}, { pets, now: now.getTime() });

describe('what the Pets fed tile says', () => {
  it('waits for the first read, and says when there are no pets', () => {
    expect(said(undefined)).toEqual({ value: '—' });
    expect(said(null)).toEqual({ value: '—' });
    expect(said([])).toEqual({ value: 'No pets yet' });
  });

  it('says when one pet was fed and by whom, lit', () => {
    expect(said([pet()])).toEqual({ value: 'Not fed yet' });
    const anon = said([pet({ fed: [{ at: iso(7, 12), by: null, by_name: null }] })]);
    expect(anon.value).toMatch(/^Fed 7:12/);
    expect(anon.on).toBe(true);
    expect(anon.unit).toBeUndefined();
    const named = said([pet({ fed: [{ at: iso(7, 12), by: 'person_sam', by_name: 'Sam' }] })]);
    expect(named.unit.replace(/[⁦-⁩]/g, '')).toBe(' · Sam');
  });

  it('starts again at each meal time the house set', () => {
    const meals = ['07:00', '18:00'];
    const breakfast = { at: iso(7, 12), by: null, by_name: null };
    expect(said([pet({ meals })], new Date(2026, 11, 14, 5, 0)).value).toMatch(/^Next meal 7:00/);
    expect(said([pet({ meals, fed: [breakfast] })]).on).toBe(true);
    // Six o'clock: breakfast no longer counts.
    expect(said([pet({ meals, fed: [breakfast] })], new Date(2026, 11, 14, 18, 30))).toEqual({ value: 'Not fed yet' });
  });

  it('counts several pets, lit only when all are fed', () => {
    const fed = { fed: [{ at: iso(8), by: null, by_name: null }] };
    expect(said([pet(fed), pet({ id: 'mochi', name: 'Mochi' })])).toEqual({ value: '1 of 2 fed', on: false });
    expect(said([pet(fed), pet({ id: 'mochi', name: 'Mochi', ...fed })])).toEqual({ value: '2 of 2 fed', on: true });
  });
});

describe('the chores sheet’s pet row with meal times', () => {
  it('says when the next meal is before the first one, and the meal it is on after', () => {
    const meals = ['07:00', '18:00'];
    expect(fedWords(pet({ meals }), new Date(2026, 11, 14, 5, 0))).toMatch(/^Next meal at 7:00/);
    expect(fedWords(pet({ meals }), new Date(2026, 11, 14, 9, 0))).toBe('Not fed yet today');
    const breakfast = { at: iso(7, 12), by: 'person_sam', by_name: 'Sam' };
    expect(fedWords(pet({ meals, fed: [breakfast] }), NOON)).toMatch(/^Fed at 7:12.* by Sam$/);
    expect(fedWords(pet({ meals, fed: [breakfast] }), new Date(2026, 11, 14, 19, 0))).toBe('Not fed yet today');
  });
});

/** A face's shared state, as far as the tiles need it. */
function face(tiles, petsIo) {
  const w = {
    config: { tiles },
    root: document.createElement('div'),
    tilesNode: document.createElement('div'),
    live: { states: {}, frigate: null },
    speakers: () => [],
    changed: () => true,
    snapTick: 0,
    showNote: vi.fn(),
    openPath: vi.fn(),
    activate: vi.fn(),
    petsIo,
  };
  installTiles(w);
  return w;
}
const flush = async () => { for (let i = 0; i < 6; i += 1) await Promise.resolve(); };

describe('a press on the Pets fed tile', () => {
  beforeEach(() => {
    setFeaturesOff([]);
    vi.useFakeTimers();
    vi.setSystemTime(NOON);
  });
  afterEach(() => {
    vi.useRealTimers();
    setFeaturesOff(null);
  });

  it('asks nothing on a board without the tile', () => {
    const io = { today: vi.fn(), fed: vi.fn() };
    const w = face([{ kind: 'light', label: 'Lights', entity: 'light.a' }], io);
    expect(io.today).not.toHaveBeenCalled();
    expect(w.petsTimer).toBeUndefined();
    w.stopPower();
  });

  it('feeds the one pet and says so', async () => {
    const io = {
      today: vi.fn(async () => ({ pets: [pet()] })),
      fed: vi.fn(async () => ({ pets: [pet({ fed: [{ at: NOON.toISOString(), by: null, by_name: null }] })] })),
    };
    const w = face([{ kind: 'pets', label: 'Pets fed' }], io);
    await flush();
    expect(w.roomTiles[0].value.textContent).toBe('Not fed yet');
    await w.feedPets();
    expect(io.fed).toHaveBeenCalledWith('biscuit', false);
    expect(w.showNote).toHaveBeenCalledWith('Biscuit marked as fed. Tap again to undo', 'info');
    expect(w.roomTiles[0].value.textContent).toMatch(/^Fed 12:00/);
    expect(w.roomTiles[0].node.classList.contains('is-on')).toBe(true);
    w.stopPower();
  });

  it('takes the feeding back on a second tap within a few seconds (#136)', async () => {
    const fedNow = pet({ fed: [{ at: NOON.toISOString(), by: null, by_name: null }] });
    const io = {
      today: vi.fn(async () => ({ pets: [pet()] })),
      fed: vi.fn(async () => ({ pets: [fedNow] })),
      undo: vi.fn(async () => ({ pets: [pet()] })),
    };
    const w = face([{ kind: 'pets', label: 'Pets fed' }], io);
    await flush();
    await w.feedPets();
    await w.feedPets();
    expect(io.undo).toHaveBeenCalledWith('biscuit');
    expect(w.showNote).toHaveBeenLastCalledWith('Biscuit is not marked as fed', 'info');
    expect(w.roomTiles[0].value.textContent).toBe('Not fed yet');
    w.stopPower();
  });

  it('does not undo once the few seconds are past: it asks about feeding again', async () => {
    const fedNow = pet({ fed: [{ at: NOON.toISOString(), by: null, by_name: null }] });
    const io = { today: vi.fn(async () => ({ pets: [pet()] })), fed: vi.fn(async () => ({ pets: [fedNow] })), undo: vi.fn() };
    const w = face([{ kind: 'pets', label: 'Pets fed' }], io);
    await flush();
    await w.feedPets();
    vi.advanceTimersByTime(PET_UNDO_MS + 1);
    await w.feedPets();
    expect(io.undo).not.toHaveBeenCalled();
    expect(w.showNote.mock.calls.at(-1)[0]).toMatch(/Tap again to feed anyway$/);
    w.stopPower();
  });

  it('shows the pets’ photos in place of the bowl, and the bowl without any (#136)', async () => {
    const io = { today: vi.fn(async () => ({ pets: [pet({ photo_url: '/api/people/biscuit/photo?v=1', crop: { focal_x: 0.5, focal_y: 0.4, zoom: 1.2 } })] })), fed: vi.fn() };
    const w = face([{ kind: 'pets', label: 'Pets fed' }], io);
    await flush();
    const { label } = w.roomTiles[0];
    expect(label.classList.contains('has-faces')).toBe(true);
    const img = label.querySelector('.hd-win__tile-face img');
    expect(img.getAttribute('src')).toBe('/api/people/biscuit/photo?v=1');
    expect(img.style.transform).toBe('scale(1.2)');
    w.pets = [pet()];
    w.paintTiles({});
    expect(label.querySelector('.hd-win__tile-face')).toBeNull();
    expect(label.classList.contains('has-faces')).toBe(false);
    w.stopPower();
  });

  it('asks twice before a second feeding soon after the last', async () => {
    const recent = pet({ fed: [{ at: iso(11, 0), by: null, by_name: null }] });
    const io = { today: vi.fn(async () => ({ pets: [recent] })), fed: vi.fn(async () => ({ pets: [recent] })) };
    const w = face([{ kind: 'pets', label: 'Pets fed' }], io);
    await flush();
    await w.feedPets();
    expect(io.fed).not.toHaveBeenCalled();
    expect(w.showNote.mock.calls[0][0]).toMatch(/^Biscuit was fed at 11:00.*Tap again to feed anyway$/);
    await w.feedPets();
    expect(io.fed).toHaveBeenCalledWith('biscuit', true);
    w.stopPower();
  });

  it('opens the chores chart when there are several pets', async () => {
    const io = { today: vi.fn(async () => ({ pets: [pet(), pet({ id: 'mochi', name: 'Mochi' })] })), fed: vi.fn() };
    const w = face([{ kind: 'pets', label: 'Pets fed' }], io);
    await flush();
    await w.feedPets();
    expect(io.fed).not.toHaveBeenCalled();
    expect(w.openPath).toHaveBeenCalledWith('chores');
    w.stopPower();
  });

  it('says why when the server refuses, and keeps what it showed', async () => {
    const io = {
      today: vi.fn(async () => ({ pets: [pet()] })),
      fed: vi.fn(async () => { throw Object.assign(new Error('No pet by that name'), { status: 404 }); }),
    };
    const w = face([{ kind: 'pets', label: 'Pets fed' }], io);
    await flush();
    await w.feedPets();
    expect(w.showNote).toHaveBeenCalledWith('No pet by that name', 'info');
    expect(w.roomTiles[0].value.textContent).toBe('Not fed yet');
    w.stopPower();
  });

  it('is not drawn while the feature is off', () => {
    setFeaturesOff(['pets_fed']);
    const io = { today: vi.fn(async () => ({ pets: [pet()] })), fed: vi.fn() };
    const w = face([{ kind: 'pets', label: 'Pets fed' }], io);
    expect(w.roomTiles).toEqual([]);
    expect(io.today).not.toHaveBeenCalled();
    w.stopPower();
  });
});
