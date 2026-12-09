/**
 * A screen's touch on its Device tab (IgnoreTouch, #222): the switch for every
 * screen, and the explanation only when the Pi's agent found a fault.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { PanelInfo } from '../../api';
import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin';

const mocks = vi.hoisted(() => ({ updatePanel: vi.fn() }));

vi.mock('../../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api')>()),
  api: { updatePanel: mocks.updatePanel },
}));

import { IgnoreTouch } from './IgnoreTouch';

registerCatalog('en', adminWords);

const hall = (over: Partial<PanelInfo> = {}): PanelInfo => ({
  id: 'hall', name: 'Hallway', kind: 'agent', dashboard_id: null, has_token: true, last_seen: null,
  revision: 4, health: { touch_faults: [] }, ...over,
} as PanelInfo);

describe('IgnoreTouch', () => {
  beforeEach(() => {
    mocks.updatePanel.mockReset();
  });

  it('is a switch, off, with no warning for a touchscreen that is fine or not measured', () => {
    for (const panel of [hall(), hall({ health: {} })]) {
      const view = render(<IgnoreTouch panel={panel} onChanged={() => undefined} />);
      expect(screen.getByRole('switch', { name: 'Ignore touch on this screen' }).getAttribute('aria-checked')).toBe('false');
      expect(view.container.querySelector('[data-touch-fault]')).toBeNull();
      view.unmount();
    }
  });

  it('says what the panel is doing in plain words, what to check, and offers the switch', () => {
    const { container } = render(
      <IgnoreTouch
        panel={hall({ health: { touch_faults: ['off_screen', 'stream'], touch_downs_per_s: 20.4, touch_device: 'a touch panel' } })}
        onChanged={() => undefined}
      />,
    );
    const said = container.querySelector('[data-touch-fault]')!.textContent ?? '';
    expect(said).toContain('The touchscreen is sending touches nobody made');
    expect(said).toContain('about 20 touches a second');
    expect(said).toContain('outside the screen');
    expect(said).toContain('not from Homeframe');
    expect(said).toContain('config.txt');
    expect(said).toContain('turn on Ignore touch');
    expect(said).toContain('a touch panel');
  });

  it('says a backlight that did not answer is left alone, and to unplug the screen once', () => {
    const quiet = render(<IgnoreTouch panel={hall({ health: { backlight_unanswered: false } })} onChanged={() => undefined} />);
    expect(quiet.container.querySelector('[data-backlight-unanswered]')).toBeNull();
    quiet.unmount();
    const { container } = render(
      <IgnoreTouch panel={hall({ health: { backlight_unanswered: true } })} onChanged={() => undefined} />,
    );
    const said = container.querySelector('[data-backlight-unanswered]')!.textContent ?? '';
    expect(said).toContain('This screen\u2019s backlight is left alone');
    expect(said).toContain('did not answer');
    expect(said).toContain('rests on a black page');
    expect(said).toContain('one full power cycle');
    expect(said).toContain('unplug it from power');
    // The switch is still there: this is said above it, not in its place.
    expect(screen.getByRole('switch', { name: 'Ignore touch on this screen' })).toBeTruthy();
  });

  it('gives a mini PC its own cause and what to check, not a Pi\u2019s', () => {
    const { container } = render(
      <IgnoreTouch
        panel={hall({ platform: 'pc', health: { touch_faults: ['stream'], touch_downs_per_s: 20 } })}
        onChanged={() => undefined}
      />,
    );
    const said = container.querySelector('[data-touch-fault]')!.textContent ?? '';
    expect(said).toContain('about 20 touches a second');
    expect(said).toContain('not from Homeframe');
    expect(said).toContain('USB cable');
    expect(said).not.toContain('config.txt');
    expect(said).not.toContain('Raspberry Pi');
    expect(said).toContain('turn on Ignore touch');
  });

  it('names touches off the screen on their own', () => {
    const { container } = render(
      <IgnoreTouch panel={hall({ health: { touch_faults: ['off_screen'] } })} onChanged={() => undefined} />,
    );
    const said = container.querySelector('[data-touch-fault]')!.textContent ?? '';
    expect(said).toContain('Touches land off the screen');
    expect(said).not.toContain('nobody near it');
  });

  it('saves the switch as it flips, and says so', async () => {
    mocks.updatePanel.mockResolvedValue(hall({ ignore_touch: true }));
    const onChanged = vi.fn();
    render(<IgnoreTouch panel={hall({ health: { touch_faults: ['stream'] } })} onChanged={onChanged} />);
    fireEvent.click(screen.getByRole('switch', { name: 'Ignore touch on this screen' }));
    await waitFor(() => expect(mocks.updatePanel).toHaveBeenCalledWith('hall', { ignore_touch: true }, 4));
    await waitFor(() => expect(screen.getByRole('status').textContent).toContain('ignores touch now'));
    expect(onChanged).toHaveBeenCalled();
  });

  it('says the screen is ignoring touch once it is, with the switch on', () => {
    const { container } = render(
      <IgnoreTouch
        panel={hall({ ignore_touch: true, health: { touch_faults: ['stream'] } })}
        onChanged={() => undefined}
      />,
    );
    expect(screen.getByRole('switch').getAttribute('aria-checked')).toBe('true');
    expect(container.textContent).toContain('This screen ignores touch');
    expect(container.textContent).not.toContain('turn on Ignore touch');
  });

  it('says the Pi turned a faulty touchscreen off to keep the screen up, and what brings touch back (#189)', () => {
    const { container } = render(
      <IgnoreTouch
        panel={hall({ health: { touch_faults: [], touch_blocked: ['stream'], touch_blocked_device: 'a touch panel' } })}
        onChanged={() => undefined}
      />,
    );
    const said = container.querySelector('[data-touch-blocked]')!.textContent ?? '';
    expect(said).toContain('Touch is off on this screen');
    expect(said).toContain('sending touches with nobody near it');
    expect(said).toContain('a mouse and a keyboard still work');
    expect(said).toContain('each time the screen starts');
    expect(said).toContain('reseat the display\u2019s ribbon cable');
    expect(said).toContain('the other Raspberry Pi OS release');
    expect(said).toContain('use a mouse');
    expect(said).toContain('a touch panel');
    // Not the person's choice: nothing is said about the switch having reached the Pi.
    expect(container.querySelector('[data-touch-below]')).toBeNull();
  });

  it('says a screen that kept stopping runs without touch, and a mini PC gets its own advice', () => {
    const { container } = render(
      <IgnoreTouch
        panel={hall({ platform: 'pc', health: { touch_blocked: ['crash_loop'] } })}
        onChanged={() => undefined}
      />,
    );
    const said = container.querySelector('[data-touch-blocked]')!.textContent ?? '';
    expect(said).toContain('stopped three times in a row');
    expect(said).toContain('USB cable');
    expect(said).not.toContain('ribbon');
    expect(said).not.toContain('nobody near it');
  });

  it('names touches off the screen when that is why touch is off', () => {
    const { container } = render(
      <IgnoreTouch panel={hall({ health: { touch_blocked: ['off_screen'] } })} onChanged={() => undefined} />,
    );
    expect(container.querySelector('[data-touch-blocked]')!.textContent).toContain('positions outside the screen');
  });

  it('says whether Ignore touch has reached the screen\u2019s computer itself', () => {
    const below = (health: PanelInfo['health'], ignore = true) => {
      const view = render(<IgnoreTouch panel={hall({ ignore_touch: ignore, health })} onChanged={() => undefined} />);
      const said = view.container.querySelector('[data-touch-below]')?.textContent ?? null;
      // The person's own choice is never dressed as a fault.
      expect(view.container.querySelector('[data-touch-blocked]')).toBeNull();
      view.unmount();
      return said;
    };
    expect(below({ touch_blocked: ['asked'] })).toContain('also switched off on the screen\u2019s computer itself');
    expect(below({ touch_blocked: [] })).toContain('the next time the screen starts');
    // No guard on this screen (an older agent): nothing is promised.
    expect(below({})).toBeNull();
    expect(below({ touch_blocked: [] }, false)).toBeNull();
  });
});
