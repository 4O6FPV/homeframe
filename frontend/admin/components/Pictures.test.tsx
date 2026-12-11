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
  setAlbumDrawings: vi.fn(),
}));

vi.mock('../tvhub', async (importOriginal) => {
  const real = await importOriginal<typeof import('../tvhub')>();
  return { ...real, tvHub: { ...real.tvHub, ...mocks } };
});
// The shared-album link has its own form and tests.
vi.mock('./standalone/LinkedAlbum', () => ({ LinkedAlbum: () => null }));

import { registerCatalog } from '../../src/core/i18n.js';
import adminWords from '../../src/i18n/en/admin';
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

describe('an album of a child\'s drawings (#240)', () => {
  it('saves whose drawings an album holds, and says so', async () => {
    mocks.setAlbumDrawings.mockResolvedValue({ ok: true, drawings_by: 'Mia' });
    render(<Pictures />);
    const name = await screen.findByRole('textbox', { name: 'Whose drawings are in Sam' });
    const save = screen.getByRole('button', { name: 'Save name' });
    // Nothing to save until a name is typed.
    expect((save as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(name, { target: { value: ' Mia ' } });
    fireEvent.click(save);
    await waitFor(() => expect(mocks.setAlbumDrawings).toHaveBeenCalledWith('sam', 'Mia'));
    expect(await screen.findByText(/these are .*Mia.*’s drawings/)).toBeTruthy();
  });

  it('names the child beside the album\'s kind, and clears the name', async () => {
    mocks.listAlbums.mockResolvedValue([
      { id: 'art', name: 'Art', kind: 'upload', drawings_by: 'Mia', count: 2, images: [] },
    ]);
    mocks.setAlbumDrawings.mockResolvedValue({ ok: true, drawings_by: '' });
    render(<Pictures />);
    expect(await screen.findByText(/Uploaded · 2 photos · Drawings by .*Mia/)).toBeTruthy();
    const name = screen.getByRole('textbox', { name: 'Whose drawings are in Art' }) as HTMLInputElement;
    expect(name.value).toBe('Mia');
    fireEvent.change(name, { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save name' }));
    await waitFor(() => expect(mocks.setAlbumDrawings).toHaveBeenCalledWith('art', ''));
    expect(await screen.findByText('Saved. This is an album of photos again.')).toBeTruthy();
  });

  it('offers no name for the built-in pictures', async () => {
    mocks.listAlbums.mockResolvedValue([{ id: 'bundled', name: 'Built-in', kind: 'bundled', count: 1, images: [] }]);
    render(<Pictures />);
    await screen.findByText('Built in · 1 photo');
    expect(screen.queryByRole('textbox', { name: /Whose drawings/ })).toBeNull();
  });
});
