import { beforeEach, describe, expect, it, vi } from 'vitest';

import { _resetMusicMode, getMusicMode, setMusicMode } from '../../core/music-mode.js';
import { createMusicModeController } from './controller.js';
import { createScreenSound, createScreenSoundStart, sourceName } from './screen-sound.js';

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
    // Nor outside a session: the start view has its own part (below).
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

describe('started from music mode with nothing playing yet', () => {
  const ROOMS = [{ id: 'office', name: 'Office', available: true }, { id: 'den', name: 'Den', available: true }];
  const idle = (screenSound, rooms = ROOMS) => ({ active: false, rooms, screen_sound: screenSound });
  let controller;
  let picked;
  let part;

  beforeEach(() => {
    controller = { playScreenSound: vi.fn(() => Promise.resolve({})) };
    picked = ['office'];
    part = createScreenSoundStart({ controller, rooms: () => picked });
  });

  it('is not there until the household turns the feature on, or with no screen that can', () => {
    part.paint(idle(null));
    expect(part.root.hidden).toBe(true);
    part.paint(idle(block({ sources: [] })));
    expect(part.root.hidden).toBe(true);
    // Nor before the session is known, nor in a house with no rooms to play in.
    part.paint(null);
    expect(part.root.hidden).toBe(true);
    part.paint(idle(block(), []));
    expect(part.root.hidden).toBe(true);
  });

  it('is the live view\'s part once a session is on', () => {
    part.paint({ ...idle(block()), active: true });
    expect(part.root.hidden).toBe(true);
  });

  it('offers each screen by name, and a press starts it in the rooms picked', () => {
    part.paint(idle(block()));
    expect(part.root.hidden).toBe(false);
    const buttons = [...part.root.querySelectorAll('.hd-mm__soundstart')];
    expect(buttons.map((b) => b.textContent)).toEqual(['Play Kitchen screen’s sound', 'Play Hall screen’s sound']);
    expect(buttons.every((b) => b.getAttribute('aria-disabled') === 'false')).toBe(true);
    expect(part.root.querySelector('.hd-mm__soundnote').textContent).toContain('whatever that screen plays');
    buttons[1].click();
    expect(controller.playScreenSound).toHaveBeenCalledWith(HALL, ['office']);
  });

  it('with no room picked it starts nothing and says what to do first', () => {
    picked = [];
    part.paint(idle(block()));
    const button = part.root.querySelector('.hd-mm__soundstart');
    expect(button.getAttribute('aria-disabled')).toBe('true');
    button.click();
    expect(controller.playScreenSound).not.toHaveBeenCalled();
    expect(part.root.querySelector('.hd-mm__soundnote').textContent).toContain('Pick rooms above first');
    // A room picked: the same press works.
    picked = ['den'];
    part.paint(idle(block()));
    part.root.querySelector('.hd-mm__soundstart').click();
    expect(controller.playScreenSound).toHaveBeenCalledWith(KITCHEN, ['den']);
  });

  it('says Starting while the screen answers, and takes one start at a time', async () => {
    let answer;
    controller.playScreenSound = vi.fn(() => new Promise((resolve) => { answer = resolve; }));
    part.paint(idle(block()));
    part.root.querySelector('.hd-mm__soundstart').click();
    expect(part.root.querySelector('.hd-mm__soundnote').textContent).toBe('Starting…');
    part.root.querySelector('.hd-mm__soundstart').click();
    expect(controller.playScreenSound).toHaveBeenCalledTimes(1);
    answer(null);
    await wait();
    // It did not start (the controller said why): the way in is back.
    expect(part.root.querySelector('.hd-mm__soundstart').getAttribute('aria-disabled')).toBe('false');
    expect(part.root.querySelector('.hd-mm__soundnote').textContent).not.toContain('Starting');
  });

  it('keeps the keyboard\'s place when it draws again', () => {
    document.body.append(part.root);
    part.paint(idle(block()));
    part.root.querySelectorAll('.hd-mm__soundstart')[1].focus();
    picked = [];
    part.paint(idle(block()));
    expect(document.activeElement).toBe(part.root.querySelectorAll('.hd-mm__soundstart')[1]);
    part.root.remove();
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

  it('with rooms it starts a session there, draws nothing ahead, and names a room left out', async () => {
    setMusicMode(state({ active: false, rooms: [{ id: 'office', name: 'Office', in: false, available: true, volume: 30, muted: false }] }));
    const notify = vi.fn();
    let answer;
    const api = { screenSoundStart: vi.fn(() => new Promise((resolve) => { answer = resolve; })) };
    const done = createMusicModeController({ api, notify }).playScreenSound(KITCHEN, ['office', 'den']);
    expect(api.screenSoundStart).toHaveBeenCalledWith(['office', 'den'], 'kitchen-screen');
    // Still the start view until the screen has answered.
    expect(getMusicMode().active).toBe(false);
    expect(getMusicMode().screen_sound.on).toBeNull();
    const on = { ...KITCHEN, silenced: false, left_out: [] };
    answer({
      ...state({ screen_sound: block({ on }) }),
      left_out: [{ room: 'den', name: 'Den', why: 'asleep' }],
    });
    await done;
    expect(getMusicMode().active).toBe(true);
    expect(getMusicMode().screen_sound.on).toMatchObject(KITCHEN);
    expect(notify).toHaveBeenCalledWith('Not playing in Den right now.', 'info');
  });

  it('a start from the start view that is refused leaves the start view and says why', async () => {
    setMusicMode(state({ active: false }));
    const notify = vi.fn();
    const api = { screenSoundStart: vi.fn(() => Promise.reject(new Error('The screen did not start sharing its sound'))) };
    await createMusicModeController({ api, notify }).playScreenSound(KITCHEN, ['office']);
    expect(notify).toHaveBeenCalledWith('The screen did not start sharing its sound', 'error');
    expect(getMusicMode().active).toBe(false);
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
