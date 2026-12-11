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

  it('offers the backlight as automatic, left alone or controlled, and says what each does (#189)', () => {
    const view = render(<IgnoreTouch panel={hall()} onChanged={() => undefined} />);
    const group = screen.getByRole('group', { name: 'Who controls this screen\u2019s backlight' });
    const pressed = () => [...group.querySelectorAll('button')].map((b) => `${b.textContent}:${b.getAttribute('aria-pressed')}`);
    expect(pressed()).toEqual(['Automatic:true', 'Leave it alone:false', 'Control it:false']);
    const row = () => view.container.querySelector('[data-backlight-control]')!;
    expect(row().textContent).toContain('stops by itself if the backlight does not answer');
    expect(row().textContent).toContain('within a minute');
    expect(row().textContent).toContain('unplug it from power once');
    // Automatic on an agent that says nothing (an older one) is nothing to wait for.
    expect(view.container.querySelector('[data-backlight-pending]')).toBeNull();
    view.rerender(<IgnoreTouch panel={hall({ backlight_control: 'leave', health: { backlight_mode: 'leave' } })} onChanged={() => undefined} />);
    expect(row().getAttribute('data-backlight-control')).toBe('leave');
    expect(row().textContent).toContain('never switches or dims');
    expect(row().textContent).toContain('rests on a black page');
    expect(view.container.querySelector('[data-backlight-pending]')).toBeNull();
    view.rerender(<IgnoreTouch panel={hall({ backlight_control: 'control', health: { backlight_mode: 'control' } })} onChanged={() => undefined} />);
    expect(row().textContent).toContain('even if its backlight once did not answer');
  });

  it('offers Monitor standby where a monitor answers, and names each monitor (#246)', () => {
    const view = render(<IgnoreTouch panel={hall({ health: { ddc: 'unsupported' } })} onChanged={() => undefined} />);
    expect(view.container.querySelector('[data-ddc-standby]')).toBeNull();
    view.rerender(<IgnoreTouch panel={hall({ health: { ddc: 'ok' } })} onChanged={() => undefined} />);
    expect(view.container.querySelector('[data-ddc-standby="off"]')!.textContent).toContain('own power button');
    // One monitor with standby off: nothing more to say than the line above.
    expect(view.container.querySelector('[data-ddc-monitors]')).toBeNull();
    view.rerender(<IgnoreTouch
      panel={hall({
        ddc_power: true,
        health: {
          ddc: 'unanswered',
          ddc_monitors: [
            { bus: 3, connector: 'HDMI-A-1', name: 'ACM Wall', status: 'ok', power: 'ok' },
            { bus: 5, connector: 'DP-1', name: 'ACM Side', status: 'unanswered', power: 'wake_failed' },
          ],
        },
      })}
      onChanged={() => undefined}
    />);
    expect(view.container.querySelector('[data-ddc-standby="on"]')).not.toBeNull();
    const rows = [...view.container.querySelectorAll('[data-ddc-monitor]')] as [Element, Element];
    expect(rows).toHaveLength(2);
    expect(rows[0].textContent).toContain('HDMI-A-1 ACM Wall');
    expect(rows[1].getAttribute('data-ddc-monitor')).toBe('unanswered');
    expect(rows[1].textContent).toContain('DP-1 ACM Side');
    expect(rows[1].textContent).toContain('press its power button');
  });

  it('says whether a monitor takes its brightness over the cable (#59)', () => {
    const view = render(<IgnoreTouch panel={hall()} onChanged={() => undefined} />);
    expect(view.container.querySelector('[data-monitor-ddc]')).toBeNull();
    view.rerender(<IgnoreTouch panel={hall({ health: { ddc: 'ok' } })} onChanged={() => undefined} />);
    expect(view.container.querySelector('[data-monitor-ddc="ok"]')!.textContent).toContain('night dim really dims it');
    view.rerender(<IgnoreTouch panel={hall({ health: { ddc: 'unsupported' } })} onChanged={() => undefined} />);
    expect(view.container.querySelector('[data-monitor-ddc]')!.textContent).toContain('can\u2019t dim it');
    view.rerender(<IgnoreTouch panel={hall({ health: { ddc: 'unavailable' } })} onChanged={() => undefined} />);
    expect(view.container.querySelector('[data-monitor-ddc]')!.textContent).toContain('added by itself');
    view.rerender(<IgnoreTouch panel={hall({ health: { ddc: 'unanswered' } })} onChanged={() => undefined} />);
    expect(view.container.querySelector('[data-monitor-ddc]')!.textContent).toContain('stopped answering');
    // Left alone: nothing is asked of the monitor, so nothing is said of it.
    view.rerender(<IgnoreTouch panel={hall({ backlight_control: 'leave', health: { ddc: 'ok' } })} onChanged={() => undefined} />);
    expect(view.container.querySelector('[data-monitor-ddc]')).toBeNull();
  });

  it('saves the backlight choice, and says while the screen has not confirmed it', async () => {
    mocks.updatePanel.mockResolvedValue(hall({ backlight_control: 'leave' }));
    const onChanged = vi.fn();
    const view = render(<IgnoreTouch panel={hall()} onChanged={onChanged} />);
    fireEvent.click(screen.getByRole('button', { name: 'Leave it alone' }));
    await waitFor(() => expect(mocks.updatePanel).toHaveBeenCalledWith('hall', { backlight_control: 'leave' }, 4));
    await waitFor(() => expect(view.container.textContent).toContain('Backlight setting saved for'));
    expect(onChanged).toHaveBeenCalled();
    // Picking what is already chosen saves nothing.
    fireEvent.click(screen.getByRole('button', { name: 'Automatic' }));
    expect(mocks.updatePanel).toHaveBeenCalledTimes(1);
    // An agent before 0.7.15 never says which setting it works from.
    view.rerender(<IgnoreTouch panel={hall({ backlight_control: 'leave', health: {} })} onChanged={onChanged} />);
    expect(view.container.querySelector('[data-backlight-pending]')!.textContent).toContain('0.7.15');
    view.rerender(<IgnoreTouch panel={hall({ backlight_control: 'leave', health: { backlight_mode: 'leave' } })} onChanged={onChanged} />);
    expect(view.container.querySelector('[data-backlight-pending]')).toBeNull();
  });

  it('has no backlight row for a tablet or a screen with no agent of Homeframe\u2019s', () => {
    for (const panel of [hall({ platform: 'android' }), hall({ kind: 'kiosk' })]) {
      const view = render(<IgnoreTouch panel={panel} onChanged={() => undefined} />);
      expect(view.container.querySelector('[data-backlight-control]')).toBeNull();
      view.unmount();
    }
  });

  it('points a backlight that was left alone at "Control it"', () => {
    const { container } = render(
      <IgnoreTouch panel={hall({ health: { backlight_unanswered: true } })} onChanged={() => undefined} />,
    );
    expect(container.querySelector('[data-backlight-unanswered]')!.textContent).toContain('choose \u201cControl it\u201d');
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
    expect(said).toContain('switches touch back on by itself as soon as the touchscreen is quiet');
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

  it('lists each touchscreen: how it is connected, whether it wakes the screen, and what the guard did', () => {
    const { container } = render(
      <IgnoreTouch
        panel={hall({ health: { touchscreens: [
          { name: '10-0038 generic ft5x06', link: 'i2c', watched: true, blocked: null },
          { name: 'Some USB Touch', link: 'usb', watched: false, blocked: 'stream' },
        ], touch_blocked: ['stream'] } })}
        onChanged={() => undefined}
      />,
    );
    const rows = container.querySelectorAll('[data-touchscreen]');
    expect(rows).toHaveLength(2);
    expect(rows[0]!.textContent).toContain('display’s own cable (I2C)');
    expect(rows[0]!.textContent).toContain('a tap wakes the screen');
    expect(rows[0]!.textContent).toContain('Touch reaches the screen');
    expect(rows[1]!.textContent).toContain('Connected over USB');
    expect(rows[1]!.textContent).toContain('does not wake the screen');
    expect(rows[1]!.textContent).toContain('touches nobody made');
    expect(container.querySelector('[data-touch-blocked]')?.textContent).toContain('To get touch back');
  });

  it('says plainly that a screen has no touchscreen, and says nothing when not reported', () => {
    const none = render(<IgnoreTouch panel={hall({ health: { touchscreens: [] } })} onChanged={() => undefined} />);
    expect(none.container.querySelector('[data-touchscreens]')?.textContent).toContain('no touchscreen that Homeframe can see');
    none.unmount();
    const unsaid = render(<IgnoreTouch panel={hall({ health: {} })} onChanged={() => undefined} />);
    expect(unsaid.container.querySelector('[data-touchscreens]')).toBeNull();
  });
});
