/**
 * Adding a mini PC screen: the Homeframe image first (the ISO for this
 * server's version, its checksum, how to write and boot the USB stick), and
 * Debian by hand or SSH closed under it.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ piOneLine: vi.fn() }));
vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});
vi.mock('../PiSetup', () => ({ PiSetup: () => <p>the SSH guide</p> }));

import { PcPaths } from './PcPaths';

const LINE = { command: 'curl … | sudo bash', first_boot: '', bootstrap_sha256: 'a', bundle_sha256: 'b', version: '0.9.9', release: '0.5.1' };
const OTHER = 'Other ways: install Debian yourself';

beforeEach(() => mocks.piOneLine.mockResolvedValue(LINE));
afterEach(() => vi.clearAllMocks());

describe('adding a mini PC', () => {
  it('starts with the Homeframe image and how to write and boot the USB stick', async () => {
    render(<PcPaths />);
    const download = screen.getByRole('link', { name: 'Download the Homeframe image' });
    await waitFor(() => expect(download.getAttribute('href')).toMatch(/\/download\/v0\.5\.1\/homeframe-pc-amd64\.iso$/));
    expect(screen.getByRole('link', { name: 'Its checksum (SHA-256)' }).getAttribute('href')).toMatch(/homeframe-pc-amd64\.iso\.sha256$/);
    expect(screen.getByText(/balenaEtcher/)).toBeTruthy();
    expect(screen.getByText('DD mode')).toBeTruthy();
    expect(screen.getByText(/Everything on that disk is erased/)).toBeTruthy();
    expect(screen.getByText(/15 to 20 minutes/)).toBeTruthy();
    expect(screen.getByRole('button', { name: OTHER, expanded: false })).toBeTruthy();
    expect(screen.queryByRole('textbox', { name: 'The line to paste on the PC' })).toBeNull();
  });

  it('keeps Debian with the one line, and SSH, under the other ways', async () => {
    render(<PcPaths />);
    fireEvent.click(screen.getByRole('button', { name: OTHER }));
    const line = await screen.findByRole('textbox', { name: 'The line to paste on the PC' });
    expect((line as HTMLTextAreaElement).value).toBe(LINE.command);
    expect(screen.getByText(/Debian 13/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Adopt over SSH' }));
    expect(screen.getByText('the SSH guide')).toBeTruthy();
  });
});
