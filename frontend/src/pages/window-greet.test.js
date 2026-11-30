// @vitest-environment jsdom
import { beforeEach, afterEach, describe, expect, it, vi } from 'vitest';

import { createActivity } from '../core/activity.js';
import { GREET_WAIT_MS, whenFreeToGreet } from '../core/greet.js';
import { _resetSurfaceManager } from '../core/surface-manager.js';

// One arbiter per test (core/surface-manager.js): a board a test leaves open must not stand in front of the next.
beforeEach(() => _resetSurfaceManager());

const GREET = {
  type: 'greet',
  person_id: 'person_alex',
  name: 'Alex',
  lines: ['Dentist at 4:30 pm', 'take the bins out', 'a third line is never shown'],
  seconds: 8,
};

async function mount(config = {}, states = {}) {
  const { default: widget } = await import('./window.js');
  const root = widget.render({ states, config: { tiles: [], ...config }, callService: () => {} });
  document.body.append(root);
  return root;
}

const card = (root) => root.querySelector('.hd-win__greet:not(.is-leaving)');

afterEach(() => {
  vi.useRealTimers();
  document.body.replaceChildren();
});

describe('the greeting card', () => {
  it('says hello with up to two lines, gently, and goes by itself', async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-10-28T12:00:00'));
    const root = await mount();
    const { offerAttention } = await import('../core/attention.js');
    expect(offerAttention(GREET)).toBe(true);
    const shown = card(root);
    expect(shown.querySelector('b').textContent).toBe('Hello Alex');
    expect([...shown.querySelectorAll('.hd-win__greet-text span')].map((s) => s.textContent))
      .toEqual(['Dentist at 4:30 pm', 'take the bins out']);
    expect(shown.querySelector('.hd-win__greet-photo').textContent).toBe('A');
    // Not the attention card: no amber overlay, nothing between a finger and the glass.
    expect(root.querySelector('.hd-win__overlay')).toBeNull();
    vi.advanceTimersByTime(7_900);
    expect(card(root)).not.toBeNull();
    vi.advanceTimersByTime(200);
    expect(card(root)).toBeNull();
    vi.advanceTimersByTime(500);
    expect(root.querySelector('.hd-win__greet')).toBeNull();
    root._destroy();
  });

  it('goes at a tap, and shows their photo when there is one', async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-10-28T12:00:00'));
    const root = await mount();
    const { offerAttention } = await import('../core/attention.js');
    offerAttention({ ...GREET, photo_url: '/api/people/person_alex/photo?v=2' });
    expect(card(root).querySelector('img').getAttribute('src')).toBe('/api/people/person_alex/photo?v=2');
    card(root).click();
    expect(card(root)).toBeNull();
    root._destroy();
  });

  it('their photo is decoded before the card rises; one that fails or is slow is the initial (GLITCH IMG-POP)', async () => {
    // The card rose with a bare <img> still loading: an empty circle, then the
    // face popped in (crawl harness, a picture 300 ms late, 2026-11-28).
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-10-28T12:00:00'));
    const decodes = [];
    const proto = globalThis.HTMLImageElement.prototype;
    const had = Object.getOwnPropertyDescriptor(proto, 'decode');
    proto.decode = function decode() {
      return new Promise((resolve, reject) => decodes.push({ img: this, resolve, reject }));
    };
    try {
      const root = await mount();
      const { offerAttention } = await import('../core/attention.js');
      offerAttention({ ...GREET, photo_url: '/api/people/person_alex/photo?v=3' });
      expect(root.querySelector('.hd-win__greet')).toBeNull();
      expect(decodes).toHaveLength(1);
      decodes[0].resolve();
      await Promise.resolve();
      await Promise.resolve();
      const shown = card(root);
      // The face is the very picture that was decoded, in the card from its first frame.
      expect(shown.querySelector('img')).toBe(decodes[0].img);
      card(root).click();

      // Failing: the initial, at once.
      offerAttention({ ...GREET, photo_url: '/api/people/person_alex/photo?v=4' });
      decodes[1].reject(new Error('broken'));
      await Promise.resolve();
      await Promise.resolve();
      expect(card(root).querySelector('img')).toBeNull();
      expect(card(root).querySelector('.hd-win__greet-photo').textContent).toBe('A');
      card(root).click();

      // Ended while it decoded: never shown.
      offerAttention({ ...GREET, photo_url: '/api/people/person_alex/photo?v=5' });
      root._destroy();
      decodes[2].resolve();
      await Promise.resolve();
      await Promise.resolve();
      expect(card(root)).toBeNull();
    } finally {
      if (had) Object.defineProperty(proto, 'decode', had);
      else delete proto.decode;
    }
  });

  it('waits behind an open sheet, then shows', async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-10-28T12:00:00'));
    const root = await mount();
    const { offerAttention } = await import('../core/attention.js');
    offerAttention({ type: 'popup_widget', label: 'Front porch', duration: 60,
      widget: { type: 'camera', config: { camera: 'front_porch' } } });
    expect(root.querySelector('.hd-win__attn')).not.toBeNull();
    offerAttention(GREET);
    vi.advanceTimersByTime(3_000);
    expect(card(root)).toBeNull();
    offerAttention({ type: 'dismiss_overlay' });
    vi.advanceTimersByTime(1_000);
    expect(card(root).querySelector('b').textContent).toBe('Hello Alex');
    root._destroy();
  });

  it('does nothing at night', async () => {
    const night = { entity: 'input_select.sleep_state', states: ['asleep'] };
    const root = await mount({ night }, { 'input_select.sleep_state': { state: 'asleep', attributes: {} } });
    const { offerAttention } = await import('../core/attention.js');
    // Taken (so no other surface shows it), and nothing on the dark face.
    expect(offerAttention(GREET)).toBe(true);
    expect(root.querySelector('.hd-win__greet')).toBeNull();
    root._destroy();
  });

  it('is not shown by a face that has gone', async () => {
    const root = await mount();
    root._destroy();
    const { offerAttention } = await import('../core/attention.js');
    expect(offerAttention(GREET)).toBe(false);
  });
});

describe('the runtime gate before a greeting', () => {
  it('holds while a sheet is open and drops a greeting that waited a minute', () => {
    vi.useFakeTimers();
    const activity = createActivity(document);
    const shown = [];
    const sheet = Object.assign(document.createElement('div'), { className: 'hd-win__overlay' });
    document.body.append(sheet);
    whenFreeToGreet(activity, GREET, (d) => shown.push(d));
    vi.advanceTimersByTime(5_000);
    expect(shown).toEqual([]);
    sheet.remove();
    vi.advanceTimersByTime(1_000);
    expect(shown).toEqual([GREET]);

    document.body.append(sheet);
    whenFreeToGreet(activity, GREET, (d) => shown.push(d));
    vi.advanceTimersByTime(GREET_WAIT_MS + 1_000);
    expect(shown).toHaveLength(1);
  });

  it('shows straight away when nobody is using the screen', () => {
    vi.useFakeTimers();
    const shown = [];
    whenFreeToGreet(createActivity(document), GREET, (d) => shown.push(d));
    vi.advanceTimersByTime(10);
    expect(shown).toEqual([GREET]);
  });
});
