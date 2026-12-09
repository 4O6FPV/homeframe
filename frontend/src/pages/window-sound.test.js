// @vitest-environment jsdom
// A wall screen's own Volume sheet (pages/window-sound.js) and its entry in
// the house menu (pages/window-menu.js): a Pi or PC screen with a speaker or
// a microphone of its own sets its levels and its voice assistant's mute from
// the glass, over the settings its admin page edits.
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';

import { _resetLayers } from '../core/layer.js';
import { _resetSurfaceManager } from '../core/surface-manager.js';
import { wallSoundPart } from './window-menu.js';
import { FOLLOW_MS, hasWallSound, WALL_SOUND_EVENT, wallSoundSheet } from './window-sound.js';

const flush = () => new Promise((r) => setTimeout(r, 0));
const SOUND = { speaker: { volume: 40 }, microphone: { volume: 70 }, voice: { muted: false } };

function open(api, opts = { sound: SOUND }, showNote = vi.fn()) {
  const sheet = wallSoundSheet({ live: { api, panelId: 'kitchen' }, showNote }, opts);
  sheet.start();
  // Closed with the test: an open sheet keeps asking for the levels.
  onTestFinished(() => sheet.destroy());
  const root = sheet.sections[0];
  const kind = (key) => root.querySelector(`[data-kind="${key}"]`);
  return {
    sheet, root, kind, showNote,
    shown: (key) => kind(key).querySelector('.hd-sleep__level').textContent,
    slider: (key) => kind(key).querySelector('[role="slider"]'),
    mute: () => kind('voice').querySelector('[role="switch"]'),
  };
}

/** A finger on a slider: down at `from`%, across to `to`%, up. */
function drag(node, from, to) {
  if (typeof PointerEvent === 'undefined') globalThis.PointerEvent = MouseEvent;
  node.getBoundingClientRect = () => ({ left: 0, top: 0, width: 100, height: 40, right: 100, bottom: 40 });
  node.setPointerCapture = () => {};
  node.releasePointerCapture = () => {};
  const at = (type, x) => node.dispatchEvent(new PointerEvent(type, { clientX: x, clientY: 10, pointerId: 1, bubbles: true }));
  at('pointerdown', from);
  at('pointermove', to);
  at('pointerup', to);
}

describe('a wall screen\'s volume sheet', () => {
  it('has a labelled slider for the speaker and the microphone, and the mute as a switch', () => {
    const { sheet, shown, slider, mute, kind } = open({ setWallSound: vi.fn() });
    expect(sheet.title).toBe('Volume');
    expect(kind('speaker').querySelector('.hd-win__label').textContent).toBe('Speaker');
    expect(kind('microphone').querySelector('.hd-win__label').textContent).toBe('Microphone');
    expect([shown('speaker'), shown('microphone')]).toEqual(['40%', '70%']);
    expect(slider('speaker').getAttribute('aria-label')).toBe('Speaker');
    expect(slider('speaker').getAttribute('aria-valuenow')).toBe('40');
    expect(slider('microphone').getAttribute('aria-valuenow')).toBe('70');
    expect(mute().getAttribute('aria-label')).toBe('Mute the microphone');
    expect(mute().getAttribute('aria-checked')).toBe('false');
    expect(kind('voice').textContent).toContain('The voice assistant stops listening');
  });

  it('shows only what the screen has', () => {
    const speakerOnly = open({ setWallSound: vi.fn() }, { sound: { speaker: { volume: 55 }, microphone: null, voice: null } });
    expect(speakerOnly.kind('speaker').hidden).toBe(false);
    expect(speakerOnly.kind('microphone').hidden).toBe(true);
    expect(speakerOnly.kind('voice').hidden).toBe(true);
    // A microphone with the voice assistant off: its level, no mute.
    const noVoice = open({ setWallSound: vi.fn() }, { sound: { ...SOUND, voice: null } });
    expect(noVoice.kind('microphone').hidden).toBe(false);
    expect(noVoice.kind('voice').hidden).toBe(true);
  });

  it('says a level it does not know as a dash, never a number', () => {
    const { shown } = open({ setWallSound: vi.fn() }, { sound: { ...SOUND, speaker: { volume: null } } });
    expect(shown('speaker')).toBe('–');
  });

  it('sends a level when the finger lifts, that one only, in the admin\'s own setting', async () => {
    const api = { setWallSound: vi.fn(async (_id, change) => ({
      ...SOUND,
      ...('speaker_volume' in change ? { speaker: { volume: change.speaker_volume } } : {}),
      ...('microphone_volume' in change ? { microphone: { volume: change.microphone_volume } } : {}),
    })) };
    const changed = vi.fn();
    const { slider, shown } = open(api, { sound: SOUND, onChange: changed });
    const said = [];
    const heard = (event) => said.push(event.detail);
    window.addEventListener(WALL_SOUND_EVENT, heard);
    onTestFinished(() => window.removeEventListener(WALL_SOUND_EVENT, heard));
    drag(slider('speaker'), 40, 25);
    await flush();
    // Said on the window: a video playing on this screen follows its speaker.
    expect(said).toEqual([{ ...SOUND, speaker: { volume: 25 } }]);
    expect(api.setWallSound).toHaveBeenCalledTimes(1);
    expect(api.setWallSound).toHaveBeenLastCalledWith('kitchen', { speaker_volume: 25 });
    expect(shown('speaker')).toBe('25%');
    expect(changed).toHaveBeenLastCalledWith({ ...SOUND, speaker: { volume: 25 } });
    drag(slider('microphone'), 70, 0);
    await flush();
    expect(api.setWallSound).toHaveBeenLastCalledWith('kitchen', { microphone_volume: 0 });
    expect(shown('microphone')).toBe('0%');
  });

  it('mutes and unmutes the microphone with a tap, shown at once', async () => {
    const api = { setWallSound: vi.fn(async (_id, change) => ({ ...SOUND, voice: { muted: change.voice_muted } })) };
    const { mute } = open(api);
    mute().click();
    expect(mute().getAttribute('aria-checked')).toBe('true');
    expect(mute().classList.contains('is-on')).toBe(true);
    await flush();
    expect(api.setWallSound).toHaveBeenLastCalledWith('kitchen', { voice_muted: true });
    mute().click();
    await flush();
    expect(api.setWallSound).toHaveBeenLastCalledWith('kitchen', { voice_muted: false });
    expect(mute().getAttribute('aria-checked')).toBe('false');
  });

  it('says so when a change did not go through, and shows what still holds', async () => {
    const api = { setWallSound: vi.fn(async () => { throw new Error(''); }) };
    const { mute, showNote } = open(api);
    mute().click();
    await flush();
    expect(showNote).toHaveBeenCalledWith('That did not go through', 'warning');
    expect(mute().getAttribute('aria-checked')).toBe('false');
  });

  it('opens at the levels saved now (the admin may have changed them)', async () => {
    const saved = { speaker: { volume: 90 }, microphone: { volume: 10 }, voice: { muted: true } };
    const api = { setWallSound: vi.fn(), wallSound: vi.fn(async () => saved) };
    const changed = vi.fn();
    const { shown, slider, mute } = open(api, { sound: SOUND, onChange: changed });
    expect(shown('speaker')).toBe('40%');
    await flush();
    expect(api.wallSound).toHaveBeenCalledWith('kitchen');
    expect([shown('speaker'), shown('microphone')]).toEqual(['90%', '10%']);
    expect(slider('speaker').getAttribute('aria-valuenow')).toBe('90');
    expect(mute().getAttribute('aria-checked')).toBe('true');
    expect(changed).toHaveBeenLastCalledWith(saved);
  });

  it('keeps what a finger set over an answer asked before it', async () => {
    let answer;
    const api = {
      wallSound: vi.fn(() => new Promise((resolve) => { answer = resolve; })),
      setWallSound: vi.fn(async () => ({ ...SOUND, speaker: { volume: 15 } })),
    };
    const { slider, shown } = open(api);
    drag(slider('speaker'), 40, 15);
    await flush();
    answer({ ...SOUND, speaker: { volume: 40 }, microphone: { volume: 5 } });
    await flush();
    expect(shown('speaker')).toBe('15%');
    expect(shown('microphone')).toBe('5%');
  });

  it('follows a level changed in the admin while it is open, and stops asking when closed', async () => {
    vi.useFakeTimers();
    onTestFinished(() => vi.useRealTimers());
    let saved = SOUND;
    const api = { setWallSound: vi.fn(), wallSound: vi.fn(async () => saved) };
    const changed = vi.fn();
    const { sheet, shown, slider, mute } = open(api, { sound: SOUND, onChange: changed });
    await vi.advanceTimersByTimeAsync(0);
    expect(api.wallSound).toHaveBeenCalledTimes(1);
    // The admin moves the speaker and mutes the microphone: here within one round.
    saved = { speaker: { volume: 65 }, microphone: { volume: 70 }, voice: { muted: true } };
    await vi.advanceTimersByTimeAsync(FOLLOW_MS);
    expect(api.wallSound).toHaveBeenCalledTimes(2);
    expect(shown('speaker')).toBe('65%');
    expect(slider('speaker').getAttribute('aria-valuenow')).toBe('65');
    expect(mute().getAttribute('aria-checked')).toBe('true');
    expect(changed).toHaveBeenLastCalledWith(saved);
    // A part that goes away (the voice assistant turned off) leaves the sheet.
    saved = { ...saved, voice: null };
    await vi.advanceTimersByTimeAsync(FOLLOW_MS);
    expect(mute().closest('[data-kind="voice"]').hidden).toBe(true);
    sheet.destroy();
    await vi.advanceTimersByTimeAsync(FOLLOW_MS * 3);
    expect(api.wallSound).toHaveBeenCalledTimes(3);
  });

  it('does not let a round asked before a change here, or during its saving, take it back', async () => {
    vi.useFakeTimers();
    onTestFinished(() => vi.useRealTimers());
    let answer;
    let save;
    const api = {
      wallSound: vi.fn(async () => SOUND),
      setWallSound: vi.fn(() => new Promise((resolve) => { save = resolve; })),
    };
    const { slider, shown } = open(api);
    await vi.advanceTimersByTimeAsync(0);
    // A round is on its way when the finger changes the speaker.
    api.wallSound.mockImplementationOnce(() => new Promise((resolve) => { answer = resolve; }));
    await vi.advanceTimersByTimeAsync(FOLLOW_MS);
    drag(slider('speaker'), 40, 15);
    answer({ ...SOUND, microphone: { volume: 5 } });
    await vi.advanceTimersByTimeAsync(0);
    expect([shown('speaker'), shown('microphone')]).toEqual(['15%', '5%']);
    // The next round answers while the change is still being saved: kept too.
    await vi.advanceTimersByTimeAsync(FOLLOW_MS);
    expect(shown('speaker')).toBe('15%');
    save({ ...SOUND, speaker: { volume: 15 } });
    await vi.advanceTimersByTimeAsync(0);
    expect(shown('speaker')).toBe('15%');
  });

  it('knows a wall with something to set from one with nothing', () => {
    expect(hasWallSound(SOUND)).toBe(true);
    expect(hasWallSound({ speaker: { volume: null }, microphone: null, voice: null })).toBe(true);
    expect(hasWallSound({ speaker: null, microphone: null, voice: null })).toBe(false);
    expect(hasWallSound(null)).toBe(false);
  });
});

describe('Volume in a wall screen\'s house menu', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-12-04T12:00:00'));
    _resetSurfaceManager();
    _resetLayers();
    document.body.replaceChildren();
  });
  afterEach(() => {
    vi.useRealTimers();
    document.body.replaceChildren();
  });

  async function mount(api) {
    const { default: widget } = await import('./window.js');
    const root = widget.render({ states: {}, config: { tiles: [] }, callService: () => {}, panelId: 'kitchen', api });
    document.body.append(root);
    // The tablet's question is refused (a wall has no tablet volume), then the wall's is asked.
    await vi.advanceTimersByTimeAsync(10);
    root.querySelector('.hd-win__more').click();
    await vi.advanceTimersByTimeAsync(1000);
    return root;
  }
  const entry = () => document.querySelector('[data-entry="volume"]');
  const notATablet = vi.fn(async () => { throw new Error('409'); });

  it('is there on a wall with a speaker, and opens the wall\'s sheet', async () => {
    const api = { volume: notATablet, wallSound: vi.fn(async () => SOUND), setWallSound: vi.fn() };
    const root = await mount(api);
    expect(api.wallSound).toHaveBeenCalledWith('kitchen');
    expect(entry()).not.toBeNull();
    expect(entry().textContent).toContain('Volume');
    // In memory by the time anybody reaches for it (fetched ahead at idle).
    await wallSoundPart.load();
    entry().click();
    await vi.advanceTimersByTimeAsync(1000);
    expect(document.querySelector('.hd-sound [data-kind="speaker"] [role="slider"]')).not.toBeNull();
    root._destroy?.();
  });

  it('is not there on a wall with no speaker and no microphone', async () => {
    const api = { volume: notATablet, wallSound: vi.fn(async () => ({ speaker: null, microphone: null, voice: null })) };
    const root = await mount(api);
    expect(document.querySelector('[data-entry="watch"]')).not.toBeNull();
    expect(entry()).toBeNull();
    root._destroy?.();
  });

  it('a tablet keeps its own sheet, and the wall\'s question is never asked', async () => {
    const api = { volume: vi.fn(async () => ({ percent: 40, levels: { replies: 40 } })), wallSound: vi.fn() };
    const root = await mount(api);
    expect(entry()).not.toBeNull();
    expect(api.wallSound).not.toHaveBeenCalled();
    root._destroy?.();
  });
});

describe('Volume on a wall screen\'s bedside face', () => {
  afterEach(() => document.body.replaceChildren());

  it('shows the round button on a wall with a speaker, and opens the wall\'s sheet', async () => {
    const { default: widget } = await import('./window.js');
    const api = { volume: vi.fn(async () => { throw new Error('409'); }), wallSound: vi.fn(async () => SOUND), setWallSound: vi.fn() };
    const root = widget.render({ states: {}, config: { tiles: [], face: 'bedside' }, callService: () => {}, panelId: 'kitchen', api });
    document.body.append(root);
    const button = root.querySelector('.hd-win__alarm-row [aria-label="Volume"]');
    expect(button.hidden).toBe(true);
    await vi.waitFor(() => expect(button.hidden).toBe(false));
    button.click();
    await vi.waitFor(() => expect(document.querySelector('.hd-sound [data-kind="microphone"] [role="slider"]')).not.toBeNull());
    root._destroy?.();
  });
});
