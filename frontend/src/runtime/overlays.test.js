/**
 * Overlay safety — FR-R-5.
 *
 * "An overlay/context switch MUST NEVER trap the panel; dismissal and
 *  screensaver/backlight always win. Adversarial: fire 100 overlapping
 *  overlays; the panel remains interactive and the screensaver still engages."
 *
 * §6½ traces this requirement to a real incident: the bedroom wallpanel
 * blackout was *disabled* because an overlay could appear over it and could not
 * be dismissed. So these tests are about a failure that already happened once.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { OverlayHost, clampDuration } from './overlays.js';

let mount;
let host;

function makeHost() {
  return new OverlayHost(mount, {
    renderWidget: (instance) => {
      const node = document.createElement('div');
      node.className = 'stub-widget';
      node.textContent = instance.type ?? 'widget';
      return node;
    },
    context: () => ({}),
  });
}

beforeEach(() => {
  vi.useFakeTimers();
  mount = document.createElement('div');
  document.body.appendChild(mount);
  host = makeHost();
});

afterEach(() => {
  host.destroy();
  mount.remove();
  vi.useRealTimers();
});

const popup = (overrides = {}) => ({
  type: 'popup_widget',
  widget: { type: 'camera', config: { camera: 'frontdoor' } },
  duration: 30,
  dismiss_on: 'tap',
  rule_id: 'motion',
  ...overrides,
});

describe('showing overlays', () => {
  it('renders the directive widget', () => {
    host.showPopup(popup());
    expect(mount.querySelector('.hd-reactive')).not.toBeNull();
    expect(mount.querySelector('.stub-widget').textContent).toBe('camera');
  });

  it('a widget that throws is contained, not fatal', () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    const throwing = new OverlayHost(mount, {
      renderWidget: () => {
        throw new Error('boom');
      },
      context: () => ({}),
    });
    throwing.showPopup(popup());
    expect(mount.textContent).toContain('failed to render');
    throwing.destroy();
  });

  it('button mode shows an offer rather than an interruption', () => {
    host.showButton({ label: 'View camera', widget: { type: 'camera' }, duration: 30 });
    const button = mount.querySelector('.hd-reactive-button');
    expect(button.textContent).toBe('View camera');
    // Not a modal: no backdrop.
    expect(mount.querySelector('.hd-overlay')).toBeNull();
  });

  it('activating the button opens the popup', () => {
    const onActivate = vi.fn();
    host.showButton({ label: 'View', widget: { type: 'camera' } }, onActivate);
    mount.querySelector('.hd-reactive-button').click();
    expect(onActivate).toHaveBeenCalledOnce();
  });
});

describe('FR-R-5: the panel can never be trapped', () => {
  it('100 overlapping overlays leave exactly one element', () => {
    // The literal adversarial case. Stacking would leave 100 backdrops to
    // dismiss one at a time — which is how a panel becomes unusable.
    for (let index = 0; index < 100; index += 1) {
      host.showPopup(popup({ rule_id: `rule-${index}` }));
    }

    expect(host.activeCount).toBe(1);
    expect(mount.querySelectorAll('.hd-overlay').length).toBe(1);
    expect(mount.querySelectorAll('.hd-reactive').length).toBe(1);
  });

  it('one dismissal clears the panel after a storm', () => {
    for (let index = 0; index < 100; index += 1) host.showPopup(popup());
    host.dismiss();

    expect(host.isShowing).toBe(false);
    expect(mount.querySelectorAll('.hd-overlay').length).toBe(0);
  });

  it('tapping the backdrop dismisses', () => {
    const overlay = host.showPopup(popup());
    overlay.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    expect(host.isShowing).toBe(false);
  });

  it('the close button dismisses', () => {
    host.showPopup(popup());
    mount.querySelector('.hd-overlay__close').click();
    expect(host.isShowing).toBe(false);
  });

  it('a tap inside the panel does not dismiss it', () => {
    // Otherwise interacting with the camera would close it.
    host.showPopup(popup());
    mount.querySelector('.stub-widget').dispatchEvent(
      new MouseEvent('click', { bubbles: true }),
    );
    expect(host.isShowing).toBe(true);
  });

  it('the timeout always fires, whatever the directive asked for', () => {
    host.showPopup(popup({ duration: 30 }));
    expect(host.isShowing).toBe(true);
    vi.advanceTimersByTime(30_000);
    expect(host.isShowing).toBe(false);
  });

  it.each([
    ['missing', undefined],
    ['zero', 0],
    ['negative', -5],
    ['not a number', 'forever'],
    ['infinite', Infinity],
    ['absurdly long', 999_999],
  ])('a %s duration still expires', (_label, duration) => {
    // A directive cannot ask for an overlay that never goes away.
    host.showPopup(popup({ duration }));
    expect(host.isShowing).toBe(true);

    vi.advanceTimersByTime(5 * 60 * 1000);
    expect(host.isShowing).toBe(false);
  });

  it('dismiss_on: timeout still permits a tap', () => {
    // Honoured as "also expires", never as "tapping is forbidden".
    const overlay = host.showPopup(popup({ dismiss_on: 'timeout' }));
    overlay.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    expect(host.isShowing).toBe(false);
  });

  it('replacing an overlay clears the previous timer', () => {
    // Otherwise the first popup's timer would dismiss the second one early.
    host.showPopup(popup({ duration: 2 }));
    vi.advanceTimersByTime(1500);
    host.showPopup(popup({ duration: 30 }));

    vi.advanceTimersByTime(1000); // past the first timer's deadline
    expect(host.isShowing).toBe(true);

    vi.advanceTimersByTime(30_000);
    expect(host.isShowing).toBe(false);
  });

  it('the overlay does not cover the viewport edge to edge', () => {
    // The backdrop must stay tappable — it is one of the two guaranteed exits.
    host.showPopup(popup());
    const panel = mount.querySelector('.hd-reactive');
    expect(panel.className).not.toContain('fullscreen');
    expect(mount.querySelector('.hd-overlay')).not.toBeNull();
  });

  it('dismissing when nothing is showing is safe', () => {
    expect(() => host.dismiss()).not.toThrow();
    expect(host.dismiss()).toBeNull();
  });

  it('dismiss returns the rule id so the backend can release the panel', () => {
    // Without this the engine keeps holding the panel and no lower-priority
    // rule can ever reach it again.
    host.showPopup(popup({ rule_id: 'doorbell' }));
    expect(host.dismiss()).toBe('doorbell');
  });

  it('a button is also replaced rather than stacked', () => {
    for (let index = 0; index < 50; index += 1) {
      host.showButton({ label: `Offer ${index}`, widget: { type: 'camera' } });
    }
    expect(mount.querySelectorAll('.hd-reactive-button').length).toBe(1);
  });

  it('a popup replaces a button and vice versa', () => {
    host.showButton({ label: 'View', widget: { type: 'camera' } });
    host.showPopup(popup());
    expect(mount.querySelectorAll('.hd-reactive-button').length).toBe(0);
    expect(mount.querySelectorAll('.hd-reactive').length).toBe(1);

    host.showButton({ label: 'View', widget: { type: 'camera' } });
    expect(mount.querySelectorAll('.hd-reactive').length).toBe(0);
  });
});

describe('clampDuration', () => {
  it('bounds anything into an escapable window', () => {
    expect(clampDuration(30)).toBe(30_000);
    expect(clampDuration(0)).toBe(30_000); // default
    expect(clampDuration(-1)).toBe(30_000);
    expect(clampDuration(undefined)).toBe(30_000);
    expect(clampDuration('nonsense')).toBe(30_000);
    expect(clampDuration(0.1)).toBe(1000); // floor
    expect(clampDuration(99_999)).toBe(5 * 60 * 1000); // ceiling
  });
});
