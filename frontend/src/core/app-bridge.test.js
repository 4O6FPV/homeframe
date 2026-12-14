import { describe, expect, it, vi } from 'vitest';
import { canOpenAppSettings, openAppSettings } from './app-bridge.js';

describe('the personal app\'s settings, asked for from its board', () => {
  it('is offered only where the app put its bridge: someone\'s own app', () => {
    expect(canOpenAppSettings({ HomeframeApp: { openSettings: () => {} } })).toBe(true);
  });

  it('is never offered on a room\'s screen, a Pi, a TV or a browser: no bridge there', () => {
    expect(canOpenAppSettings({})).toBe(false);
    expect(canOpenAppSettings(undefined)).toBe(false);
    expect(canOpenAppSettings(null)).toBe(false);
    // Something else by that name, or a bridge without the message.
    expect(canOpenAppSettings({ HomeframeApp: {} })).toBe(false);
    expect(canOpenAppSettings({ HomeframeApp: { openSettings: 'yes' } })).toBe(false);
    expect(canOpenAppSettings({ HomeframeApp: 'app' })).toBe(false);
    // The test page itself is no app.
    expect(canOpenAppSettings()).toBe(false);
    expect(openAppSettings({})).toBe(false);
  });

  it('sends the one message, with no arguments, on the app\'s own object', () => {
    const app = { openSettings: vi.fn(function open() { return this; }) };
    expect(openAppSettings({ HomeframeApp: app })).toBe(true);
    expect(app.openSettings).toHaveBeenCalledTimes(1);
    expect(app.openSettings).toHaveBeenCalledWith();
    expect(app.openSettings.mock.results[0].value).toBe(app);
  });

  it('asks the app\'s origin-scoped listener (#269) with its one message', () => {
    const app = { postMessage: vi.fn(function post() { return this; }) };
    expect(canOpenAppSettings({ HomeframeApp: app })).toBe(true);
    expect(openAppSettings({ HomeframeApp: app })).toBe(true);
    expect(app.postMessage).toHaveBeenCalledTimes(1);
    expect(app.postMessage).toHaveBeenCalledWith('openSettings');
    expect(app.postMessage.mock.results[0].value).toBe(app);
    expect(canOpenAppSettings({ HomeframeApp: { postMessage: 'yes' } })).toBe(false);
  });

  it('a bridge that throws is not an error on the board', () => {
    const app = { openSettings: () => { throw new Error('gone'); } };
    expect(openAppSettings({ HomeframeApp: app })).toBe(false);
    expect(openAppSettings({ HomeframeApp: { postMessage: () => { throw new Error('gone'); } } })).toBe(false);
    const hostile = {};
    Object.defineProperty(hostile, 'HomeframeApp', { get() { throw new Error('no'); } });
    expect(canOpenAppSettings(hostile)).toBe(false);
  });
});
