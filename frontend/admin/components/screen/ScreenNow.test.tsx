/**
 * The screen right now (#104): Turn on / Turn off, and a person's "on" held
 * through the night shown as "On until 1:30 AM · End now".
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { PanelInfo } from '../../api';
import adminWords from '../../../src/i18n/en/admin.json';
import { registerCatalog } from '../../../src/core/i18n.js';
import { formatTime } from '../../../src/core/format.js';

registerCatalog('en', adminWords);

const mocks = vi.hoisted(() => ({
  screenNow: vi.fn(),
  setScreen: vi.fn(),
  endScreenHold: vi.fn(),
}));
vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});

import { entityWords, nightWakeLine, ScreenNowRow, screenWord } from './ScreenNow';

const FRAME = { id: 'photo-frame', name: 'Photo frame' } as unknown as PanelInfo;
const HELD = '2026-07-27T01:30:00';

beforeEach(() => {
  vi.clearAllMocks();
  mocks.screenNow.mockResolvedValue({ target: 'off', night: true, held_until: null });
});

describe('the screen right now', () => {
  it('turns a sleeping screen on and shows the hold with End now', async () => {
    mocks.setScreen.mockResolvedValue({ target: 'awake', night: true, held_until: HELD });
    render(<ScreenNowRow panel={FRAME} />);
    await screen.findByText('Off');

    fireEvent.click(screen.getByRole('button', { name: 'Turn on' }));
    await waitFor(() => expect(mocks.setScreen).toHaveBeenCalledWith('photo-frame', true));
    expect(await screen.findByText(`On until ${formatTime(HELD)}`, { exact: false })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Turn on' })).toBeNull();
  });

  it('ends the hold now and goes back to the buttons', async () => {
    mocks.screenNow.mockResolvedValue({ target: 'awake', night: true, held_until: HELD });
    mocks.endScreenHold.mockResolvedValue({ target: 'off', night: true, held_until: null });
    render(<ScreenNowRow panel={FRAME} />);

    fireEvent.click(await screen.findByRole('button', { name: 'End now' }));
    await waitFor(() => expect(mocks.endScreenHold).toHaveBeenCalledWith('photo-frame'));
    expect(await screen.findByRole('button', { name: 'Turn on' })).toBeTruthy();
    expect(screen.getByText('Off')).toBeTruthy();
  });

  it('says a failure', async () => {
    mocks.setScreen.mockRejectedValue(new Error('The screen is not connected'));
    render(<ScreenNowRow panel={FRAME} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Turn off' }));
    expect(await screen.findByText('The screen is not connected')).toBeTruthy();
  });

  it('says why the screen woke at night (#105)', async () => {
    const at = '2026-07-27T03:00:00';
    mocks.screenNow.mockResolvedValue({
      target: 'awake', night: false, held_until: null,
      night_wake: { at, entity: 'input_select.sleep_state', state: 'awake' },
    });
    render(<ScreenNowRow panel={FRAME} />);
    expect(await screen.findByText(`Woke at ${formatTime(at)}: sleep state went awake`)).toBeTruthy();
    expect(entityWords('sensor.bedroom_sleep')).toBe('bedroom sleep');
    expect(nightWakeLine({ target: null, night: true, held_until: null, night_wake: null })).toBeNull();
  });

  it('names the target in a word', () => {
    expect(screenWord(null)).toBe('Not decided yet');
    expect(screenWord({ target: 'dim', night: true, held_until: null })).toBe('On');
    expect(screenWord({ target: 'clock', night: false, held_until: null })).toBe('Resting');
  });
});
