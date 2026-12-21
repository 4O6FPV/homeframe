/**
 * An album from a link (#239): a Nextcloud folder is offered once a Nextcloud
 * account is connected, and the album is made from the account picked from
 * the list and the folder typed.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin';

registerCatalog('en', adminWords);

const mocks = vi.hoisted(() => ({ standalone: vi.fn(), createAlbum: vi.fn() }));
vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return { ...real, api: { ...real.api, standalone: mocks.standalone } };
});
vi.mock('../../tvhub', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../tvhub')>();
  return { ...real, tvHub: { ...real.tvHub, createAlbum: mocks.createAlbum } };
});

import { LinkedAlbum } from './LinkedAlbum';

const CLOUD = {
  id: 'nextcloud_sam', provider: 'nextcloud' as const, label: 'Nextcloud', username: 'sam',
  server: 'https://cloud.example.test', connected_at: 1, calendars: 1, error: '',
};

describe('LinkedAlbum', () => {
  beforeEach(() => {
    mocks.standalone.mockReset();
    mocks.createAlbum.mockReset().mockResolvedValue({ id: 'a1' });
  });

  it('offers no Nextcloud folder without a Nextcloud account', async () => {
    mocks.standalone.mockResolvedValue({ dav_accounts: [{ ...CLOUD, provider: 'icloud' }] });
    render(<LinkedAlbum onDone={() => undefined} />);
    await waitFor(() => expect(mocks.standalone).toHaveBeenCalled());
    expect(screen.queryByRole('radio', { name: 'Nextcloud folder' })).toBeNull();
    expect(screen.queryByText('Nextcloud folder')).toBeNull();
  });

  it('makes an album from a folder of the connected Nextcloud', async () => {
    mocks.standalone.mockResolvedValue({ dav_accounts: [CLOUD] });
    const done = vi.fn();
    render(<LinkedAlbum onDone={done} />);
    fireEvent.click(await screen.findByText('Nextcloud folder'));
    fireEvent.change(screen.getByLabelText('Album name'), { target: { value: 'Frame' } });
    fireEvent.change(screen.getByLabelText(/^Folder/), { target: { value: 'Photos/Frame' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add album' }));
    await waitFor(() => expect(mocks.createAlbum).toHaveBeenCalledWith({
      name: 'Frame', kind: 'nextcloud', source: 'nextcloud_sam:Photos/Frame',
    }));
    await waitFor(() => expect(done).toHaveBeenCalled());
  });
});
