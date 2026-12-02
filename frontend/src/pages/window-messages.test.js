// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { _resetLayers } from '../core/layer.js';
import { _resetSurfaceManager } from '../core/surface-manager.js';

/* A message for a person or a room on the window's attention card
 * (window-messages.js): the calm card, Got it, and a private one's Show. */

async function mount(api) {
  const { default: widget } = await import('./window.js');
  const alertsMod = await import('../core/alerts.js');
  const messagesMod = await import('../core/messages.js');
  alertsMod.resetAlerts();
  messagesMod.setMessages([]);
  const ctx = {
    states: {},
    config: { tiles: [] },
    api,
    frigate: { snapshotUrl: (c) => `/snap/${c}` },
    callService: () => {},
  };
  const root = widget.render(ctx);
  document.body.append(root);
  return { root, messagesMod, alertsMod };
}

const forSam = { id: 'aaaaaaaaaaaa', to_kind: 'person', for: 'Sam', from: 'Alex', text: 'The package is here', masked: false, urgent: false };
const secret = { id: 'bbbbbbbbbbbb', to_kind: 'person', for: 'Sam', from: '', text: null, masked: true, urgent: false };

const card = (root) => root.querySelector('.hd-win__overlay.is-attention .hd-win__attn');
const button = (root, name) => [...root.querySelectorAll('.hd-win__attn button')].find((b) => b.textContent === name);

describe('messages on the attention card', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-11-27T12:00:00'));
    globalThis.requestAnimationFrame = (fn) => setTimeout(fn, 16);
    _resetSurfaceManager();
    _resetLayers();
  });
  afterEach(async () => {
    (await import('../core/messages.js')).setMessages([]);
    vi.useRealTimers();
  });

  it('opens the card once with who it is for, who it is from and the words, and Got it clears it', async () => {
    const api = { messageSeen: vi.fn(async () => ({ ok: true })) };
    const { root, messagesMod } = await mount(api);
    messagesMod.setMessages([forSam]);
    vi.advanceTimersByTime(400);
    const shown = card(root);
    expect(shown).not.toBeNull();
    expect(shown.getAttribute('role')).toBe('alertdialog');
    expect(shown.getAttribute('aria-label')).toBe('For Sam, from Alex');
    expect(shown.textContent).toContain('The package is here');
    // The quiet row's pill says it too.
    expect(root.querySelector('.hd-win__pill.is-attention')?.textContent).toContain('For Sam, from Alex');
    button(root, 'Got it').click();
    vi.advanceTimersByTime(400);
    expect(api.messageSeen).toHaveBeenCalledWith(forSam.id);
    expect(card(root)).toBeNull();
    root._destroy();
  });

  it('a private one says who it is for, and Show asks for its words', async () => {
    const api = { showMessage: vi.fn(async () => ({ text: 'Your results came' })), messageSeen: vi.fn(async () => ({})) };
    const { root, messagesMod } = await mount(api);
    messagesMod.setMessages([secret]);
    vi.advanceTimersByTime(400);
    expect(card(root).textContent).toContain('Message for Sam');
    expect(card(root).textContent).not.toContain('Your results came');
    expect(button(root, 'Got it')).toBeUndefined();
    const show = button(root, 'Show');
    expect(show.getAttribute('aria-label')).toBe('Show the message for Sam');
    show.click();
    await vi.advanceTimersByTimeAsync(400);
    expect(api.showMessage).toHaveBeenCalledWith(secret.id);
    expect(card(root).textContent).toContain('Your results came');
    expect(button(root, 'Got it')).toBeDefined();
    root._destroy();
  });

  it('sits beside the house’s alerts without either pushing the other off', async () => {
    const { root, messagesMod, alertsMod } = await mount({});
    messagesMod.setMessages([forSam]);
    alertsMod.setAlerts([{ rule_id: 'house:door', key: 'door', name: 'Back door open', text: 'Back door open', severity: 'warning', seconds: 0 }]);
    vi.advanceTimersByTime(400);
    const text = card(root).textContent;
    expect(text).toContain('The package is here');
    expect(text).toContain('Back door open');
    messagesMod.setMessages([]);
    vi.advanceTimersByTime(400);
    expect(card(root).textContent).toContain('Back door open');
    root._destroy();
  });

  it('a message for a room is for everyone in it', async () => {
    const { root, messagesMod } = await mount({});
    messagesMod.setMessages([{ ...forSam, to_kind: 'room', for: 'Kitchen' }]);
    vi.advanceTimersByTime(400);
    expect(card(root).getAttribute('aria-label')).toBe('For everyone in Kitchen');
    root._destroy();
  });
});
