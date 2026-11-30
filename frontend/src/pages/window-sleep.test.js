import { describe, expect, it, vi } from 'vitest';

import { setSleepSound } from '../core/sleep-sound.js';
import { playingLine, sleepSheet } from './window-sleep.js';

const RAIN = { id: 'rain-light', name: 'Light rain', kind: 'sleep' };

function face(overrides = {}) {
  const api = {
    sounds: vi.fn(async () => ({ sounds: [RAIN, { id: 'birdsong', name: 'Birdsong', kind: 'alarm' }] })),
    sleepSound: vi.fn(async () => ({ playing: false })),
    sleepPlay: vi.fn(async (_p, body) => ({ playing: true, ...body, until: null })),
    sleepStop: vi.fn(async () => ({ playing: false })),
    ...overrides,
  };
  return { live: { api, panelId: 'bedside' }, showNote: vi.fn(), api };
}

const flush = () => new Promise((r) => setTimeout(r, 0));

describe('the sleep sounds sheet', () => {
  it('says what plays and until when', () => {
    expect(playingLine({ playing: false })).toBe('');
    expect(playingLine({ playing: true, sound: 'fan', until: null }, { fan: 'Fan' })).toBe('Fan all night');
    expect(playingLine({ playing: true, sound: 'fan', until: Date.UTC(2026, 10, 3, 7, 40) }, {})).toMatch(/^fan until /);
  });

  it('offers only sleep sounds, and plays the chosen one for the chosen time', async () => {
    setSleepSound({ playing: false });
    const w = face();
    const sheet = sleepSheet(w);
    sheet.start();
    await flush();
    const root = sheet.sections[0];
    const names = [...root.querySelectorAll('.hd-sleep__sounds button')].map((b) => b.textContent);
    expect(names).toEqual(['Light rain']);
    // Play stands beside what is playing, at the top: at the foot of the
    // second column a short tablet cut it in half (2026-11-27).
    expect(root.querySelector('.hd-sleep__head .hd-sleep__end button').textContent).toBe('Play');
    [...root.querySelectorAll('button')].find((b) => b.textContent === '30 min').click();
    [...root.querySelectorAll('button')].find((b) => b.textContent === 'Play').click();
    await flush();
    expect(w.api.sleepPlay).toHaveBeenCalledWith('bedside', { sound: 'rain-light', volume: 40, minutes: 30 });
    // The reply is the state: the sheet now says it plays, and offers Stop.
    expect(root.querySelector('.hd-sleep__now').textContent).toBe('Playing: Light rain all night');
    [...root.querySelectorAll('button')].find((b) => b.textContent === 'Stop').click();
    await flush();
    expect(w.api.sleepStop).toHaveBeenCalledWith('bedside');
    sheet.destroy();
  });

  it('has a volume slider, and while a sound plays its + changes that sound at once', async () => {
    setSleepSound({ playing: true, sound: 'rain-light', volume: 40, until: null });
    const w = face({
      sleepSound: vi.fn(async () => ({ playing: true, sound: 'rain-light', volume: 40, until: null })),
      sleepVolume: vi.fn(async (_p, volume) => ({ playing: true, sound: 'rain-light', volume, until: null })),
    });
    const sheet = sleepSheet(w);
    sheet.start();
    await flush();
    const root = sheet.sections[0];
    expect(root.querySelector('[role="slider"]').getAttribute('aria-valuenow')).toBe('40');
    [...root.querySelectorAll('button')].find((b) => b.textContent === '+').click();
    await flush();
    expect(w.api.sleepVolume).toHaveBeenCalledWith('bedside', 50);
    expect(root.querySelector('.hd-sleep__level').textContent).toBe('50%');
    expect(root.querySelector('[role="slider"]').getAttribute('aria-valuenow')).toBe('50');
    sheet.destroy();
    setSleepSound({ playing: false });
  });
});
