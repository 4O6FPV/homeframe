/**
 * The support table "What each device can do", and where images download from.
 */

import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { DeviceTiers, IMAGE_FILES, imagerLink, imageUrl, RELEASES } from './DeviceImage';

describe('what each device can do', () => {
  it('covers the Pis and mini PCs, each with its tier', () => {
    const { container } = render(<DeviceTiers />);
    const rows = within(screen.getByRole('table')).getAllByRole('row').slice(1);
    const tiers = (rows as HTMLTableRowElement[]).map((row) => [row.cells[0]?.textContent, row.cells[1]?.textContent]);
    expect(tiers).toEqual([
      ['Raspberry Pi 5', 'Full'],
      ['Raspberry Pi 4, Pi 400', 'Standard'],
      ['Raspberry Pi 3, Zero 2 W', 'Light'],
      ['Mini PC with AMD Radeon or Intel graphics, about 2020 or newer, 4 GB of memory or more', 'Full'],
      ['Older or slower mini PCs', 'Standard'],
      ['A mini PC whose graphics are not working', 'Light'],
    ]);
    expect(screen.getByText(/Install the graphics firmware/)).toBeTruthy();
    expect(container.querySelector('[data-device-tiers]')).toBeTruthy();
  });

  it('says what is not supported, and what to use instead', () => {
    render(<DeviceTiers />);
    const note = screen.getByText(/Not supported:/);
    expect(note.textContent).toMatch(/32-bit systems/);
    expect(note.textContent).toMatch(/Raspberry Pi OS Bullseye or older/);
    expect(note.textContent).toMatch(/Ubuntu's Chromium/);
    expect(note.textContent).toMatch(/Use the Homeframe image or Debian instead/);
  });
});

describe('the image for this server', () => {
  it('is the release tagged with the server\'s version', () => {
    expect(imageUrl('0.4.0', 'homeframe-pc-amd64.iso')).toBe(`${RELEASES}/download/v0.4.0/homeframe-pc-amd64.iso`);
    expect(imageUrl('0.4.0', IMAGE_FILES.pcText)).toBe(`${RELEASES}/download/v0.4.0/homeframe-pc-amd64-text.iso`);
    expect(imageUrl('v0.4.0', 'x.iso')).toBe(`${RELEASES}/download/v0.4.0/x.iso`);
  });

  it('is the latest release while the version is not known', () => {
    expect(imageUrl(undefined, 'x.iso')).toBe(`${RELEASES}/latest/download/x.iso`);
    expect(imageUrl('', 'x.iso')).toBe(`${RELEASES}/latest/download/x.iso`);
  });

  it('opens Imager on Homeframe\'s list with an rpi-imager link', () => {
    expect(imagerLink('https://example.com/v0.4.0/os_list_homeframe.json'))
      .toBe('rpi-imager://?repo=https%3A%2F%2Fexample.com%2Fv0.4.0%2Fos_list_homeframe.json');
  });
});
