import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import ar from '../i18n/ar/screens.json';
import en from '../i18n/en/screens.json';
import { KINDS, hasVolume, resetVolumeMemory, volumeSheet } from './window-volume.js';

const flush = () => new Promise((r) => setTimeout(r, 0));
const LEVELS = { replies: 30, announcements: 60, calls: 80, alarms: 70 };

function open(api, opts = { levels: LEVELS }) {
  const sheet = volumeSheet({ live: { api, panelId: 'bedside' } }, opts);
  sheet.start();
  const root = sheet.sections[0];
  const kind = (key) => root.querySelector(`[data-kind="${key}"]`);
  const shown = (key) => kind(key).querySelector('.hd-sleep__level').textContent;
  const slider = (key) => kind(key).querySelector('[role="slider"]');
  return { root, shown, slider, kind };
}

/** A finger on a slider: down at `from`%, across to `to`%, up. */
function drag(node, from, to) {
  node.getBoundingClientRect = () => ({ left: 0, top: 0, width: 100, height: 40, right: 100, bottom: 40 });
  node.setPointerCapture = () => {};
  node.releasePointerCapture = () => {};
  const at = (type, x) => node.dispatchEvent(new PointerEvent(type, { clientX: x, clientY: 10, pointerId: 1, bubbles: true }));
  at('pointerdown', from);
  at('pointermove', to);
  at('pointerup', to);
}

describe('the volume sheet', () => {
  beforeEach(() => resetVolumeMemory());
  afterEach(() => vi.useRealTimers());

  it('has a labelled slider for each kind of sound, each at its level', () => {
    const { root, shown, slider, kind } = open({ setVolume: vi.fn() });
    expect(KINDS.map((k) => kind(k.key).querySelector('.hd-win__label').textContent)).toEqual([
      'Voice replies', 'Announcements & messages', 'Intercom calls', 'Alarms',
    ]);
    expect(KINDS.map((k) => shown(k.key))).toEqual(['30%', '60%', '80%', '70%']);
    expect(slider('calls').getAttribute('aria-valuenow')).toBe('80');
    expect(slider('calls').getAttribute('aria-label')).toBe('Intercom calls');
    expect(root.textContent).toContain('Sleep sounds have their own level in Sleep sounds.');
  });

  it('takes its words from the catalogs, in English and in Arabic', () => {
    for (const key of [...KINDS.map((k) => k.words), 'volume.sleepNote', 'sound.title', 'window.note.failed']) {
      expect(en[key], key).toBeTruthy();
      expect(ar[key], key).toBeTruthy();
      expect(ar[key], key).not.toBe(en[key]);
    }
  });

  it('sends a level when the finger lifts, that kind only', async () => {
    const api = { setVolume: vi.fn(async () => ({})) };
    const changed = vi.fn();
    const { slider, shown } = open(api, { levels: LEVELS, onChange: changed });
    if (typeof PointerEvent === 'undefined') globalThis.PointerEvent = MouseEvent;
    drag(slider('announcements'), 60, 25);
    await flush();
    expect(api.setVolume).toHaveBeenCalledTimes(1);
    expect(api.setVolume).toHaveBeenLastCalledWith('bedside', { announcements: 25 });
    expect(shown('announcements')).toBe('25%');
    expect(changed).toHaveBeenLastCalledWith({ ...LEVELS, announcements: 25 });
  });

  it('opens at the levels saved now, not the ones the page loaded with', async () => {
    const saved = { replies: 93, announcements: 40, calls: null, alarms: 55 };
    const api = { setVolume: vi.fn(), volume: vi.fn(async () => ({ percent: 93, levels: saved })) };
    const changed = vi.fn();
    const { shown } = open(api, { levels: { replies: 53 }, onChange: changed });
    expect(shown('calls')).toBe('–');
    await flush();
    expect(KINDS.map((k) => shown(k.key))).toEqual(['93%', '40%', '–', '55%']);
    expect(changed).toHaveBeenLastCalledWith({ replies: 93, announcements: 40, alarms: 55 });
    // Unknown is not 0%: that row waits (an older app reports no call volume).
    const { root } = open(api, { levels: saved });
    await flush();
    const rowOf = (text) => [...root.querySelectorAll('.hd-volume__kind')].find((r) => r.textContent.includes(text));
    expect(rowOf('Intercom calls').hidden).toBe(true);
    expect(rowOf('Alarms').hidden).toBe(false);
  });

  it('just after a change, opens at the level sent (an answer may predate it)', async () => {
    if (typeof PointerEvent === 'undefined') globalThis.PointerEvent = MouseEvent;
    const api = { setVolume: vi.fn(async () => ({})), volume: vi.fn(async () => ({ levels: LEVELS })) };
    drag(open(api).slider('replies'), 30, 80);
    const again = open(api);
    await flush();
    expect(again.shown('replies')).toBe('80%');
    expect(again.shown('alarms')).toBe('70%');
  });

  it('does not let a late answer undo a change', async () => {
    if (typeof PointerEvent === 'undefined') globalThis.PointerEvent = MouseEvent;
    let answer;
    const api = { setVolume: vi.fn(async () => ({})), volume: vi.fn(() => new Promise((r) => { answer = r; })) };
    const { slider, shown } = open(api);
    drag(slider('calls'), 80, 20);
    answer({ levels: { ...LEVELS, calls: 95, replies: 10 } });
    await flush();
    expect(shown('calls')).toBe('20%');
    expect(shown('replies')).toBe('10%');
  });

  it('knows a tablet\'s answer from a screen with none', () => {
    expect(hasVolume({ percent: null, levels: LEVELS })).toBe(true);
    expect(hasVolume({ percent: 40 })).toBe(true);
    expect(hasVolume(null)).toBe(false);
    expect(hasVolume({ percent: null })).toBe(false);
  });
});
