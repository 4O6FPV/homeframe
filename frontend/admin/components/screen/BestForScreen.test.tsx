/**
 * "Best for this screen" (#83): the count of photos that fit, the strip best
 * first, the whole library on request, and one tap to add a photo to the
 * chosen album (an Immich album takes Immich photos only).
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { FitSuggestion, FitSuggestions } from '../../api';

const mocks = vi.hoisted(() => ({
  frameSuggestions: vi.fn(),
  addSuggestion: vi.fn(),
}));

vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});

import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin.json';
import { BestForScreen, targetsFor } from './BestForScreen';

registerCatalog('en', adminWords);

const photo = (ref: string, extra: Partial<FitSuggestion> = {}): FitSuggestion => ({
  ref, url: `/api/wallpapers/img/${ref}?size=sd`, w: 3024, h: 4032, mp: 12.2, fits: true, known: true,
  paired: false, fav: false, taken: null, in_rotation: false, ...extra,
});

const ALBUMS: FitSuggestions = {
  screen: { w: 1080, h: 1920, source: 'reported' },
  mode: 'prefer', pair: true, scope: 'albums', total: 1840, fitting: 312, unknown: 0,
  photos: [photo('u/a', { in_rotation: true, fav: true }), photo('u/b', { fits: false, w: 4032, h: 3024, in_rotation: true })],
  targets: [{ id: 'trips', name: 'Trips', kind: 'upload', shown: true }],
  immich: true,
};

const LIBRARY: FitSuggestions = {
  ...ALBUMS,
  scope: 'library', total: 3695, fitting: 1204,
  photos: [photo('i/tall'), photo('i/flat', { fits: false })],
  targets: [
    { id: 'trips', name: 'Trips', kind: 'upload', shown: true },
    { id: 'shared', name: 'Shared', kind: 'immich', shown: false },
  ],
};

beforeEach(() => {
  vi.clearAllMocks();
  mocks.frameSuggestions.mockImplementation(async (_id: string, scope: string) => (scope === 'library' ? LIBRARY : ALBUMS));
  mocks.addSuggestion.mockResolvedValue({ ok: true, album: 'shared', name: 'Shared', kind: 'immich' });
});

describe('Best for this screen', () => {
  it('counts the photos that fit and lists them best first', async () => {
    render(<BestForScreen panelId="hall" />);
    expect(await screen.findByText('312 of 1,840 photos fit this screen')).toBeTruthy();
    expect(mocks.frameSuggestions).toHaveBeenCalledWith('hall', 'albums');
    expect(screen.getByText('Judged for 1080 × 1920 pixels, the size this screen reports.')).toBeTruthy();
    const [first, second] = within(screen.getByTestId('best-strip')).getAllByRole('listitem') as [HTMLElement, HTMLElement];
    const items = [first, second];
    expect(items.map((item) => item.dataset.fits)).toEqual(['1', '0']);
    expect(within(first).getByText('Fits · Favorite')).toBeTruthy();
    expect(within(second).getByText('Does not fit')).toBeTruthy();
    // Already in the album this screen shows: nothing to add.
    expect(within(first).queryByRole('button')).toBeNull();
    expect(within(first).getByText('In the album')).toBeTruthy();
  });

  it('looks in the whole library and adds a photo to an Immich album in one tap', async () => {
    render(<BestForScreen panelId="hall" />);
    await screen.findByText('312 of 1,840 photos fit this screen');
    fireEvent.click(screen.getByRole('checkbox', { name: 'Look in the whole Immich library' }));
    expect(await screen.findByText('1,204 of 3,695 photos fit this screen')).toBeTruthy();
    expect(mocks.frameSuggestions).toHaveBeenLastCalledWith('hall', 'library');
    fireEvent.change(screen.getByRole('combobox', { name: 'Add photos to' }), { target: { value: 'shared' } });
    const [first] = within(screen.getByTestId('best-strip')).getAllByRole('listitem') as [HTMLElement];
    fireEvent.click(within(first).getByRole('button', { name: 'Add to the album' }));
    await waitFor(() => expect(mocks.addSuggestion).toHaveBeenCalledWith('hall', 'i/tall', 'shared'));
    expect(await screen.findByText('Added to Shared.')).toBeTruthy();
    expect(within(first).getByText('In the album')).toBeTruthy();
  });

  it('says when none fit, and offers an Immich album only Immich photos', async () => {
    mocks.frameSuggestions.mockResolvedValue({ ...ALBUMS, fitting: 0, photos: [photo('u/b', { fits: false })] });
    render(<BestForScreen panelId="hall" />);
    expect(await screen.findByText(/None of these photos fit this screen/)).toBeTruthy();
    expect(targetsFor(photo('u/x'), LIBRARY.targets).map((t) => t.id)).toEqual(['trips']);
    expect(targetsFor(photo('i/x'), LIBRARY.targets).map((t) => t.id)).toEqual(['trips', 'shared']);
  });

  it('says why when the photos could not be looked at', async () => {
    mocks.frameSuggestions.mockRejectedValue(new Error('Immich is not answering'));
    render(<BestForScreen panelId="hall" />);
    expect(await screen.findByText('Could not look at the photos: Immich is not answering')).toBeTruthy();
  });
});
