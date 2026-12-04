/**
 * "Download the app" on Add a screen (#111): a link and a QR code to this
 * server's own build of the Homeframe app, or what to do when it holds none.
 */

import { render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ tabletApks: vi.fn(), toCanvas: vi.fn(async () => undefined) }));
vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return { ...real, api: { ...real.api, tabletApks: mocks.tabletApks } };
});
vi.mock('qrcode', () => ({ default: { toCanvas: mocks.toCanvas } }));

import { appUrl, GetTheApp, megabytes } from './GetTheApp';
import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin.json';

registerCatalog('en', adminWords);

const BUILD = { package: 'app.homeframe.tablet', version_code: 1_000_170_009, version_name: '0.17.0', size: 50_210_087, sha256: 'ab'.repeat(32) };

describe('download the app', () => {
  beforeEach(() => vi.clearAllMocks());

  it('is this server’s own address', () => {
    expect(appUrl('http://192.0.2.10:8080/')).toBe('http://192.0.2.10:8080/app/homeframe.apk');
    expect(megabytes(50_210_087)).toBe('48 MB');
    expect(megabytes(10)).toBe('1 MB');
  });

  it('links and draws a code for the build the server holds', async () => {
    mocks.tabletApks.mockResolvedValue({ apks: ['a.apk'], newest: 'a.apk', newest_build: BUILD });
    render(<GetTheApp />);
    const link = await screen.findByRole('link', { name: 'Download Homeframe 0.17.0 (48 MB)' });
    expect(link.getAttribute('href')).toBe(`${window.location.origin}/app/homeframe.apk`);
    await waitFor(() => expect(mocks.toCanvas).toHaveBeenCalledWith(expect.anything(), `${window.location.origin}/app/homeframe.apk`, expect.anything()));
    expect(screen.getByRole('img', { name: 'QR code to download the Homeframe app' })).toBeTruthy();
  });

  it('says where to upload one when the server holds none', async () => {
    mocks.tabletApks.mockResolvedValue({ apks: [], newest: null, newest_build: null });
    render(<GetTheApp />);
    expect(await screen.findByText(/No Homeframe app on this server yet/)).toBeTruthy();
    expect(screen.queryByRole('link')).toBeNull();
    expect(mocks.toCanvas).not.toHaveBeenCalled();
  });
});
