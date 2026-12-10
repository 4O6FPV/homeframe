/**
 * "Waiting to be set up" (Waiting.tsx): a Pi whose code is not on its screen
 * says why, with what to do about it (#217).
 */

import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import type { ScreenWaiting } from '../../api';
import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin';

import { WaitingToBeSetUp, notShownLine } from './Waiting';

registerCatalog('en', adminWords);

const pi = (over: Partial<ScreenWaiting> = {}): ScreenWaiting => ({
  kind: 'agent', kind_label: 'Raspberry Pi', label: 'hall-pi', address: '192.0.2.7',
  expires_in: 600, waiting_s: 40, shown: true, ...over,
} as ScreenWaiting);

describe('Waiting to be set up', () => {
  it('says a code is showing, or on its way, when the Pi gives no reason', () => {
    const view = render(<WaitingToBeSetUp waiting={[pi()]} onAdopt={() => undefined} />);
    expect(screen.getByText('Showing a code on its screen.')).toBeTruthy();
    expect(view.container.querySelector('[data-not-shown]')).toBeNull();
    view.unmount();
    render(<WaitingToBeSetUp waiting={[pi({ shown: false })]} onAdopt={() => undefined} />);
    expect(screen.getByText('Its screen is starting. The code appears in a moment.')).toBeTruthy();
  });

  it('says why the code is not on the screen, and the fix', () => {
    const view = render(
      <WaitingToBeSetUp waiting={[pi({ shown: false, why_not: 'desktop-session:user' })]} onAdopt={() => undefined} />,
    );
    const said = view.container.querySelector('[data-not-shown]')?.textContent ?? '';
    expect(said).toContain('Code not on its screen.');
    expect(said).toContain('A desktop (or its login screen) has this screen’s display');
    // Right for a mini PC too (#217): the row is not only a Pi's.
    expect(said).toContain('Paste the install line on the Pi or mini PC again');
    expect(view.container.textContent).toContain('Raspberry Pi and mini PC screens that finished installing');
    expect(screen.queryByText('Its screen is starting. The code appears in a moment.')).toBeNull();
    // It can still be adopted: the reason is advice, not a lock.
    expect(screen.getByRole('button', { name: 'Adopt' })).toBeTruthy();
  });

  it('has words for every reason a Pi gives, and for one it does not know', () => {
    expect(notShownLine(pi({ shown: false, why_not: 'seatd-not-running' }))).toContain('sudo systemctl enable --now seatd');
    expect(notShownLine(pi({ shown: false, why_not: 'desktop-at-boot' }))).toContain('starts a desktop');
    expect(notShownLine(pi({ shown: false, why_not: 'something-new' }))).toContain('sudo hadash-doctor');
    // A reason left from before the code came up is not said.
    expect(notShownLine(pi({ shown: true, why_not: 'seatd-not-running' }))).toBeNull();
    expect(notShownLine(pi({ shown: false }))).toBeNull();
  });
});
