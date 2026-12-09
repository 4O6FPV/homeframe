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
});
