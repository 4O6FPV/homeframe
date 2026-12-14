/**
 * Design → Custom tiles (components/tiles/), against a stubbed API: each
 * installed version says where it came from ("Reviewed" only for a gallery
 * tile whose signature verifies, else "From a file"), a tile the gallery
 * withdrew is marked with why, and a tile chosen from a file is reviewed as
 * unreviewed before anything is kept.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { CustomTilesListing, InspectedTile, TileVersion } from '../../api';

const mocks = vi.hoisted(() => ({
  customTiles: vi.fn(),
  inspectCustomTile: vi.fn(),
  installCustomTile: vi.fn(),
}));
vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});

import { CustomTiles } from './CustomTiles';
import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin';

registerCatalog('en', adminWords);

const version = (over: Partial<TileVersion>): TileVersion => ({
  id: 'porch-glow', name: 'Porch glow', version: '1.2.0', api: 2, description: '', author: 'a-neighbor', license: 'MIT',
  hash: 'ab'.repeat(32), bytes: 900, used_by: [], reviewed: false, revoked: null,
  entities: [{ slot: 'lamp', label: 'A lamp', domains: ['light'], attributes: [], actions: ['light.toggle'], optional: false }],
  ...over,
});

const LISTING: CustomTilesListing = {
  enabled: true,
  api_versions: [2],
  limits: { js_bytes: 131072, css_bytes: 0, file_bytes: 262144, per_board: 3 },
  problems: [],
  tiles: [
    { id: 'porch-glow', name: 'Porch glow', versions: [version({ reviewed: true }), version({ version: '1.1.0', hash: 'cd'.repeat(32) })] },
    { id: 'old-clock', name: 'Old clock', versions: [version({ id: 'old-clock', name: 'Old clock', hash: 'ef'.repeat(32), revoked: 'security', reviewed: true })] },
  ],
};

beforeEach(() => {
  mocks.customTiles.mockResolvedValue(LISTING);
});
afterEach(() => vi.clearAllMocks());

const rows = () => screen.getAllByRole('listitem').filter((item) => item.querySelector('h3'));

describe('custom tiles', () => {
  it('says where each version came from, and marks a withdrawn one', async () => {
    render(<CustomTiles />);
    await screen.findByRole('heading', { name: 'Old clock' });
    const [reviewed, fromFile, withdrawn] = rows();
    expect(within(reviewed!).getByText('Reviewed')).toBeTruthy();
    expect(within(fromFile!).getByText('From a file')).toBeTruthy();
    expect(within(withdrawn!).getByText('Withdrawn')).toBeTruthy();
    expect(within(withdrawn!).queryByText('Reviewed')).toBeNull();
    expect(within(withdrawn!).getByText(/withdrew this version \(a security problem\)\. No screen runs it now/)).toBeTruthy();
  });

  it('reviews a file as unreviewed, and keeps it only when the admin adds it', async () => {
    const found: InspectedTile = { tile: version({}), installed: false, revoked: null, other_versions: [] };
    mocks.inspectCustomTile.mockResolvedValue(found);
    mocks.installCustomTile.mockResolvedValue({ tile: found.tile, new: true });
    render(<CustomTiles />);
    await screen.findByRole('heading', { name: 'Old clock' });
    const file = new File([new Uint8Array([1])], 'porch-glow.hftile');
    fireEvent.change(screen.getByLabelText('Choose a tile file to add'), { target: { files: [file] } });
    expect(await screen.findByRole('heading', { name: 'Add “Porch glow”?' })).toBeTruthy();
    const review = screen.getByRole('region', { name: 'Add “Porch glow”?' });
    expect(within(review).getByText('From a file')).toBeTruthy();
    expect(within(review).getByText(/nobody reviewed it for Homeframe/)).toBeTruthy();
    expect(within(review).queryByText('Reviewed and signed')).toBeNull();
    expect(mocks.installCustomTile).not.toHaveBeenCalled();
    fireEvent.click(within(review).getByRole('button', { name: 'Add this tile' }));
    await waitFor(() => expect(mocks.installCustomTile).toHaveBeenCalledWith(file));
  });

  it('refuses a file the gallery withdrew', async () => {
    mocks.inspectCustomTile.mockResolvedValue({ tile: version({}), installed: false, revoked: 'broken', other_versions: [] });
    render(<CustomTiles />);
    await screen.findByRole('heading', { name: 'Old clock' });
    fireEvent.change(screen.getByLabelText('Choose a tile file to add'), { target: { files: [new File(['x'], 'a.hftile')] } });
    expect(await screen.findByText(/withdrew this tile \(it doesn’t work\)/)).toBeTruthy();
    expect((screen.getByRole('button', { name: 'Add this tile' }) as HTMLButtonElement).disabled).toBe(true);
  });
});
