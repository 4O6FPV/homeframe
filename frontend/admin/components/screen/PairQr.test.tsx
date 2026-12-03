/**
 * The QR code on Add a screen (#108): this server's address and a one-time
 * invite; the device that scanned it is offered at once with its code, and the
 * next device gets a fresh code.
 */

import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { ScreenWaiting } from '../../api';

const mocks = vi.hoisted(() => ({ pairInvite: vi.fn(), toCanvas: vi.fn(async () => undefined) }));
vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return { ...real, api: { ...real.api, pairInvite: mocks.pairInvite } };
});
vi.mock('qrcode', () => ({ default: { toCanvas: mocks.toCanvas } }));

import { inviteUrl, PairQr } from './PairQr';
import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin.json';

registerCatalog('en', adminWords);

const phone = (invite: string): ScreenWaiting => ({
  kind: 'tablet', kind_label: 'The Homeframe app', label: 'moto g play - 2024', address: '192.0.2.111',
  expires_in: 540, waiting_s: 2, shown: null, code: 'XKN-KF6', invite,
});

describe('the QR code the Homeframe app scans', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    let n = 0;
    mocks.pairInvite.mockImplementation(async () => { n += 1; return { invite_id: `inv${n}`, token: `token-${n}`, expires_in: 600 }; });
  });

  it('carries this server’s address and the invite', () => {
    expect(inviteUrl('http://192.0.2.10:8080/', 'a-b_c')).toBe('http://192.0.2.10:8080/pair?invite=a-b_c');
  });

  it('draws a code for this page’s address with a new invite', async () => {
    render(<PairQr waiting={[]} onSetUp={() => undefined} />);
    await waitFor(() => expect(mocks.toCanvas).toHaveBeenCalled());
    expect(mocks.toCanvas).toHaveBeenLastCalledWith(expect.anything(), `${window.location.origin}/pair?invite=token-1`, expect.anything());
    expect(screen.getByText(/tap/).textContent).toContain('Scan a code');
  });

  it('offers the device that scanned it, with its code, and shows a fresh code', async () => {
    const onSetUp = vi.fn();
    const { rerender } = render(<PairQr waiting={[]} onSetUp={onSetUp} />);
    await waitFor(() => expect(mocks.pairInvite).toHaveBeenCalledTimes(1));
    await act(async () => { rerender(<PairQr waiting={[phone('inv1'), { ...phone('elsewhere'), label: 'Other', code: 'ACD-3FG' }]} onSetUp={onSetUp} />); });
    // Used: the next device gets another.
    await waitFor(() => expect(mocks.pairInvite).toHaveBeenCalledTimes(2));
    fireEvent.click(screen.getByRole('button', { name: 'Set up Homeframe app on moto g play - 2024' }));
    expect(onSetUp).toHaveBeenCalledWith({ flow: 'code', address: '192.0.2.111', name: 'moto g play - 2024', code: 'XKN-KF6' });
    expect(screen.getByText(/scanned the code on this page/)).toBeTruthy();
    // Somebody else's invite is not this page's.
    expect(screen.queryByText(/Other/)).toBeNull();
  });

  it('says so when the server will not make one', async () => {
    mocks.pairInvite.mockRejectedValueOnce(new Error('down'));
    render(<PairQr waiting={[]} onSetUp={() => undefined} />);
    expect(await screen.findByText('Could not ask the server.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    await waitFor(() => expect(mocks.pairInvite).toHaveBeenCalledTimes(2));
  });
});
