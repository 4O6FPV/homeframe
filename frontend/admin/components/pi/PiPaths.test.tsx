/**
 * The ways to add a Raspberry Pi screen, and "Waiting to be set up".
 *
 * What it pins: the Homeframe Imager file comes first, linked for this
 * server's version, with the rpi-imager link, the list address and the bare
 * image (with its checksum) behind it; the official-OS ways are closed under it: Imager
 * with the server's own first-boot lines to copy, the one line, and the SSH
 * guide that was here before; the table says what each device can do. The
 * waiting list never shows a code, shows the device's label as text, says
 * when the screen is still starting, and Adopt leads to typing the code.
 */

import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  piOneLine: vi.fn(),
  pairWaitingList: vi.fn(),
}));
vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});
vi.mock('../PiSetup', () => ({ PiSetup: ({ found }: { found?: string }) => <p>the SSH guide{found ? ` for ${found}` : ''}</p> }));

import { POLL_MS, useWaiting, WaitingToBeSetUp } from '../screen/Waiting';
import { PiPaths } from './PiPaths';

const LINE = {
  command: 'f="$(mktemp)" && curl … && sudo bash "$f" --pair; rm -f "$f"',
  first_boot: "runcmd:\n- [sh, -c, 'until curl …']\n- [sh, -c, 'f=… --pair']\n",
  bootstrap_sha256: 'a'.repeat(64),
  bundle_sha256: 'b'.repeat(64),
  version: '0.9.9',
  release: '0.4.0',
};

beforeEach(() => {
  mocks.piOneLine.mockResolvedValue(LINE);
  mocks.pairWaitingList.mockResolvedValue({ waiting: [] });
});
afterEach(() => vi.clearAllMocks());

const OTHER = 'Other ways: the official Raspberry Pi OS';
const openOther = () => fireEvent.click(screen.getByRole('button', { name: OTHER }));

describe('the ways to add a Pi', () => {
  it('starts with the Homeframe Imager file for this server\'s version, the others closed', async () => {
    render(<PiPaths />);
    const manifest = await screen.findByRole('link', { name: 'Download the Homeframe Imager file' });
    await waitFor(() => expect(manifest.getAttribute('href')).toMatch(/\/releases\/download\/v0\.4\.0\/homeframe\.rpi-imager-manifest$/));
    expect(screen.getByText(/Imager opens with/).textContent).toMatch(/Double-click the file you downloaded/);
    expect(screen.getByText(/shows its own Wi-Fi setup/)).toBeTruthy();
    expect(screen.getByText(/shows a code and a setup key/)).toBeTruthy();
    // "Use custom" is no longer the main way: it is only under the advanced file.
    expect(screen.queryByText(/Use custom/)).toBeNull();
    expect(screen.queryByRole('link', { name: 'Download the image file' })).toBeNull();
    expect(screen.getByRole('button', { name: OTHER, expanded: false })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'New Pi: Raspberry Pi Imager' })).toBeNull();
  });

  it('offers the rpi-imager link and the list address when the file does not open Imager', async () => {
    render(<PiPaths />);
    await waitFor(() => expect(mocks.piOneLine).toHaveBeenCalled());
    fireEvent.click(screen.getByRole('button', { name: 'The file does not open Imager?' }));
    const list = await screen.findByRole('textbox', { name: 'Homeframe\'s list for Imager' });
    await waitFor(() => expect((list as HTMLTextAreaElement).value).toMatch(/\/releases\/download\/v0\.4\.0\/os_list_homeframe\.json$/));
    const link = screen.getByRole('link', { name: 'Open Homeframe in Raspberry Pi Imager' });
    expect(link.getAttribute('href')).toBe(`rpi-imager://?repo=${encodeURIComponent((list as HTMLTextAreaElement).value)}`);
    expect(screen.getByText(/Use custom URL/)).toBeTruthy();
  });

  it('keeps the image file and its checksum as the advanced way, saying Imager then offers no settings', async () => {
    render(<PiPaths />);
    await waitFor(() => expect(mocks.piOneLine).toHaveBeenCalled());
    fireEvent.click(screen.getByRole('button', { name: 'Advanced: the image file' }));
    const download = screen.getByRole('link', { name: 'Download the image file' });
    await waitFor(() => expect(download.getAttribute('href')).toMatch(/\/releases\/download\/v0\.4\.0\/homeframe-pi-arm64\.img\.xz$/));
    expect(screen.getByRole('link', { name: 'Its checksum (SHA-256)' }).getAttribute('href')).toMatch(/homeframe-pi-arm64\.img\.xz\.sha256$/);
    expect(screen.getByText(/Imager then offers no\s+Wi-Fi, user or other settings/)).toBeTruthy();
  });

  it('keeps Raspberry Pi Imager and the first-boot lines under the other ways', async () => {
    render(<PiPaths />);
    openOther();
    expect(screen.getByRole('button', { name: 'New Pi: Raspberry Pi Imager', pressed: true })).toBeTruthy();
    const lines = await screen.findByRole('textbox', { name: 'First-boot lines for user-data' });
    expect((lines as HTMLTextAreaElement).value).toBe(LINE.first_boot);
    expect(screen.getByText(/runcmd:/, { selector: 'strong' })).toBeTruthy();
    expect(screen.queryByText(/the SSH guide/)).toBeNull();
  });

  it('offers the one line for a Pi that already runs Raspberry Pi OS', async () => {
    render(<PiPaths />);
    openOther();
    fireEvent.click(screen.getByRole('button', { name: 'It already has Raspberry Pi OS' }));
    const line = await screen.findByRole('textbox', { name: 'The line to paste on the Pi' });
    expect((line as HTMLTextAreaElement).value).toBe(LINE.command);
    expect(screen.getByText('Installs version 0.9.9.')).toBeTruthy();
  });

  it('keeps the SSH guide, and a Pi found on the network starts there', async () => {
    await act(async () => { render(<PiPaths found={{ name: 'hall-screen', round: 1 }} />); });
    expect(screen.getByRole('button', { name: OTHER, expanded: true })).toBeTruthy();
    expect(screen.queryByRole('link', { name: 'Download the Homeframe Imager file' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Adopt over SSH', pressed: true })).toBeTruthy();
    expect(screen.getByText('the SSH guide for hall-screen')).toBeTruthy();
  });

  it('says what each device can do', async () => {
    await act(async () => { render(<PiPaths />); });
    const table = screen.getByRole('table');
    expect(within(table).getByText('Raspberry Pi 3, Zero 2 W')).toBeTruthy();
    expect(screen.getByText(/Not supported: 32-bit systems/)).toBeTruthy();
  });

  it('says so when the server cannot make the line', async () => {
    mocks.piOneLine.mockRejectedValue(new Error('No agent source'));
    render(<PiPaths />);
    openOther();
    expect(await screen.findByText(/could not make the install line: No agent source/)).toBeTruthy();
  });
});

describe('waiting to be set up', () => {
  it('is not there when no Pi waits', () => {
    // The Homeframe app waiting is offered under "Found on your network" (#108), not here.
    render(<WaitingToBeSetUp waiting={[
      { kind: 'tablet', kind_label: 'The Homeframe app', label: 'Pixel 8', address: '192.0.2.9', expires_in: 540, waiting_s: 3, shown: null, code: 'ACD-3FG' },
    ]} onAdopt={() => undefined} />);
    expect(screen.queryByRole('region', { name: 'Waiting to be set up' })).toBeNull();
  });

  it('asks the server every couple of seconds, so a device shows up at once (#108)', async () => {
    vi.useFakeTimers();
    try {
      function Probe() { return <p>{useWaiting().length} waiting</p>; }
      render(<Probe />);
      expect(mocks.pairWaitingList).toHaveBeenCalledTimes(1);
      await act(async () => { vi.advanceTimersByTime(POLL_MS); });
      expect(mocks.pairWaitingList).toHaveBeenCalledTimes(2);
      expect(POLL_MS).toBeLessThanOrEqual(2000);
    } finally {
      vi.useRealTimers();
    }
  });

  it('lists each Pi with its address and Adopt, never a code', async () => {
    const adopt = vi.fn();
    render(<WaitingToBeSetUp waiting={[
      { kind: 'agent', kind_label: 'A Raspberry Pi wall screen', label: '<b>Raspberry Pi 5 · hall-pi</b>', address: '192.0.2.7', expires_in: 540, waiting_s: 60, shown: false },
    ]} onAdopt={adopt} />);
    const region = await screen.findByRole('region', { name: 'Waiting to be set up' });
    // The device's own words, as text.
    expect(within(region).getByText('<b>Raspberry Pi 5 · hall-pi</b>')).toBeTruthy();
    expect(within(region).getByText('192.0.2.7')).toBeTruthy();
    expect(within(region).getByText('Its screen is starting. The code appears in a moment.')).toBeTruthy();
    fireEvent.click(within(region).getByRole('button', { name: 'Adopt' }));
    expect(adopt).toHaveBeenCalledWith(expect.objectContaining({ address: '192.0.2.7' }));
  });
});

describe('an address a Pi cannot reach', () => {
  it('says so when the admin is open at localhost', async () => {
    // jsdom serves the tests from localhost.
    await act(async () => { render(<PiPaths />); });
    openOther();
    expect(screen.getByText(/which a Pi cannot reach/)).toBeTruthy();
  });
});
