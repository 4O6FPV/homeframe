/**
 * Pictures: besides linking an Immich album, an album can follow Immich's
 * favorites or one person Immich has named, and says which kind it is.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  listAlbums: vi.fn(),
  immichStatus: vi.fn(),
  immichAlbums: vi.fn(),
  immichPeople: vi.fn(),
  createAlbum: vi.fn(),
}));

vi.mock('../tvhub', async (importOriginal) => {
  const real = await importOriginal<typeof import('../tvhub')>();
  return { ...real, tvHub: { ...real.tvHub, ...mocks } };
});
// The shared-album link has its own form and tests.
vi.mock('./standalone/LinkedAlbum', () => ({ LinkedAlbum: () => null }));

import { registerCatalog } from '../../src/core/i18n.js';
import adminWords from '../../src/i18n/en/admin.json';
import { Pictures } from './Pictures';

registerCatalog('en', adminWords);

beforeEach(() => {
  vi.clearAllMocks();
  mocks.listAlbums.mockResolvedValue([
    { id: 'sam', name: 'Sam', kind: 'immich_person', immich_album_id: 'person-sam', count: 4, images: [] },
  ]);
  mocks.immichStatus.mockResolvedValue({ configured: true });
  mocks.immichAlbums.mockResolvedValue([]);
  mocks.immichPeople.mockResolvedValue([{ id: 'person-alex', name: 'Alex' }, { id: 'person-sam', name: 'Sam' }]);
  mocks.createAlbum.mockResolvedValue({ id: 'new' });
});

describe('following Immich in Pictures', () => {
  it('follows Immich favorites as an album named Favorites', async () => {
    render(<Pictures />);
    fireEvent.click(await screen.findByRole('button', { name: 'Follow favorites' }));
    await waitFor(() => expect(mocks.createAlbum).toHaveBeenCalledWith({ name: 'Favorites', kind: 'immich_favorites' }));
  });

  it('follows a person by name, and offers nobody already followed', async () => {
    render(<Pictures />);
    const pick = await screen.findByRole('combobox', { name: 'Follow a person' });
    expect(screen.queryByRole('option', { name: 'Sam' })).toBeNull();
    fireEvent.change(pick, { target: { value: 'person-alex' } });
    await waitFor(() => expect(mocks.createAlbum).toHaveBeenCalledWith({
      name: 'Alex', kind: 'immich_person', immich_album_id: 'person-alex',
    }));
  });

  it('says what kind an album that follows a person is', async () => {
    render(<Pictures />);
    expect(await screen.findByText('Immich person · 4 photos')).toBeTruthy();
  });
});
