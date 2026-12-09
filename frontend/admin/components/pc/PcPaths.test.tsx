/**
 * Adding a mini PC screen: the Homeframe image first (the setup stick's ISO
 * for this server's version, its checksum, how to write and start the USB
 * stick, what the setup on the screen asks), and the text installer, Debian
 * by hand or SSH closed under it.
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
const OTHER = 'Other ways: the text installer, or Debian yourself';

beforeEach(() => mocks.piOneLine.mockResolvedValue(LINE));
afterEach(() => vi.clearAllMocks());

describe('adding a mini PC', () => {
  it('starts with the Homeframe image: write the stick, start from it, follow the setup on the screen', async () => {
    render(<PcPaths />);
    const download = screen.getByRole('link', { name: 'Download the Homeframe image' });
    await waitFor(() => expect(download.getAttribute('href')).toMatch(/\/download\/v0\.5\.1\/homeframe-pc-amd64\.iso$/));
    expect(screen.getByRole('link', { name: 'Its checksum (SHA-256)' }).getAttribute('href')).toMatch(/homeframe-pc-amd64\.iso\.sha256$/);
    expect(screen.getByText(/balenaEtcher/)).toBeTruthy();
    expect(screen.getByText('DD mode')).toBeTruthy();
    // The setup stick's own flow: Wi-Fi on the screen, the disk, a minute, the stick out.
    expect(screen.getByText(/pick your Wi-Fi on the screen/)).toBeTruthy();
    expect(screen.getByText(/the install itself needs no network/)).toBeTruthy();
    expect(screen.getByText(/Everything on that disk is erased/)).toBeTruthy();
    expect(screen.getByText(/in about a minute/)).toBeTruthy();
    expect(screen.getByText('Restart now')).toBeTruthy();
    expect(screen.queryByText(/15 to 20 minutes/)).toBeNull();
    expect(screen.getByRole('button', { name: OTHER, expanded: false })).toBeTruthy();
    expect(screen.queryByRole('link', { name: 'Download the text installer' })).toBeNull();
    expect(screen.queryByRole('textbox', { name: 'The line to paste on the PC' })).toBeNull();
  });

  it('offers the text installer first under the other ways, for a PC the image cannot start', async () => {
    render(<PcPaths />);
    fireEvent.click(screen.getByRole('button', { name: OTHER }));
    const fallback = screen.getByRole('link', { name: 'Download the text installer' });
    await waitFor(() => expect(fallback.getAttribute('href')).toMatch(/\/download\/v0\.5\.1\/homeframe-pc-amd64-text\.iso$/));
    const sums = screen.getAllByRole('link', { name: 'Its checksum (SHA-256)' }).map((a) => a.getAttribute('href'));
    expect(sums.some((href) => /homeframe-pc-amd64-text\.iso\.sha256$/.test(href ?? ''))).toBe(true);
    expect(screen.getByText(/15 to 20 minutes/)).toBeTruthy();
    expect(screen.getByText(/needs a network cable, or Wi-Fi that it asks for/)).toBeTruthy();
    // The main download is still the setup stick.
    expect(screen.getByRole('link', { name: 'Download the Homeframe image' }).getAttribute('href')).toMatch(/homeframe-pc-amd64\.iso$/);
  });

  it('keeps Debian with the one line, and SSH, under the other ways', async () => {
    render(<PcPaths />);
    fireEvent.click(screen.getByRole('button', { name: OTHER }));
    fireEvent.click(screen.getByRole('button', { name: 'It already has Debian' }));
    const line = await screen.findByRole('textbox', { name: 'The line to paste on the PC' });
    expect((line as HTMLTextAreaElement).value).toBe(LINE.command);
    expect(screen.getByText(/Debian 13/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Adopt over SSH' }));
    expect(screen.getByText('the SSH guide')).toBeTruthy();
  });
});
