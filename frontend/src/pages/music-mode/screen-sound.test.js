import { beforeEach, describe, expect, it, vi } from 'vitest';

import { _resetMusicMode, getMusicMode, setMusicMode } from '../../core/music-mode.js';
import { createMusicModeController } from './controller.js';
import { createScreenSound, sourceName } from './screen-sound.js';

const wait = (ms = 15) => new Promise((resolve) => setTimeout(resolve, ms));
const KITCHEN = { screen: 'kitchen-screen', name: 'Kitchen' };
const HALL = { screen: 'hall-screen', name: 'Hall screen' };

/** The session's `screen_sound` block as the server sends it. */
const block = (over = {}) => ({ sources: [KITCHEN, HALL], on: null, ...over });
const session = (screenSound, active = true) => ({ active, rooms: [], screen_sound: screenSound });

describe('the source is named for its screen', () => {
  it('says "screen" once, whatever the screen is called', () => {
    expect(sourceName('Kitchen')).toBe('Kitchen screen’s sound');
    expect(sourceName('Hall screen')).toBe('Hall screen’s sound');
  });
});

describe('a screen\'s sound in music mode', () => {
  let controller;
  let part;

  beforeEach(() => {
    controller = { playScreenSound: vi.fn(), stopScreenSound: vi.fn() };
    part = createScreenSound({ controller });
  });

  it('is not there until the household turns the feature on', () => {
    part.paint(session(null));
    expect(part.root.hidden).toBe(true);
    // Nor outside a session: the player on the screen is the way to start one.
    part.paint(session(block(), false));
    expect(part.root.hidden).toBe(true);
  });

  it('offers each screen that can share its sound, by name', () => {
    part.paint(session(block()));
    expect(part.root.hidden).toBe(false);
    const buttons = [...part.root.querySelectorAll('.hd-mm__soundstart')];
    expect(buttons.map((b) => b.textContent)).toEqual(['Play Kitchen screen’s sound', 'Play Hall screen’s sound']);
    expect(part.root.querySelector('.hd-mm__soundnote').textContent).toContain('replaces the music');
    buttons[0].click();
    expect(controller.playScreenSound).toHaveBeenCalledWith(KITCHEN);
  });

  it('while it plays: which screen, one tap to stop, and the honest line about the picture', () => {
    part.paint(session(block({ on: { ...KITCHEN, silenced: true, left_out: [] } })));
    expect(part.root.querySelector('.hd-mm__soundstate').textContent).toBe('Playing Kitchen screen’s sound');
    const note = part.root.querySelector('.hd-mm__soundnote').textContent;
    expect(note).toContain('a second or two behind the picture');
    expect(note).toContain('own speakers are muted');
    expect(part.root.querySelectorAll('.hd-mm__soundstart')).toHaveLength(0);
    part.root.querySelector('.hd-mm__soundstop').click();
    expect(controller.stopScreenSound).toHaveBeenCalledTimes(1);
  });

  it('every button says what it does in its own words', () => {
    part.paint(session(block()));
    for (const button of part.root.querySelectorAll('button')) {
      expect(button.textContent.trim()).not.toBe('');
      expect(button.getAttribute('type')).toBe('button');
    }
  });
});

describe('the controller\'s verbs', () => {
  const state = (over = {}) => ({
    active: true, rooms: [{ id: 'office', name: 'Office', in: true, available: true, volume: 30, muted: false }],
    volume: 30, now_playing: null, queue: { index: -1, items: [] }, screen_sound: block(), ...over,
  });

  beforeEach(() => {
    _resetMusicMode();
    setMusicMode(state());
  });

  it('plays a screen\'s sound in the rooms the session has, and draws it at once', async () => {
    const api = { screenSoundStart: vi.fn(() => new Promise(() => {})) };
    createMusicModeController({ api }).playScreenSound(KITCHEN);
    expect(api.screenSoundStart).toHaveBeenCalledWith(null, 'kitchen-screen');
    expect(getMusicMode().screen_sound.on).toMatchObject(KITCHEN);
  });

  it('a refusal is said and the drawing goes back', async () => {
    const notify = vi.fn();
    const api = { screenSoundStart: vi.fn(() => Promise.reject(new Error('The screen did not start sharing its sound'))) };
    createMusicModeController({ api, notify }).playScreenSound(KITCHEN);
    await wait();
    expect(notify).toHaveBeenCalledWith('The screen did not start sharing its sound', 'error');
    expect(getMusicMode().screen_sound.on).toBeNull();
  });

  it('stop asks the server to stop it', async () => {
    setMusicMode(state({ screen_sound: block({ on: { ...KITCHEN, silenced: false, left_out: [] } }) }));
    const api = { screenSoundStop: vi.fn(() => Promise.resolve({ ...state(), active: false, rooms: [] })) };
    await createMusicModeController({ api }).stopScreenSound();
    expect(api.screenSoundStop).toHaveBeenCalledTimes(1);
    expect(getMusicMode().active).toBe(false);
  });
});
