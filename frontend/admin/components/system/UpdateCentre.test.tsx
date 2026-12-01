/**
 * Settings → System → Updates (UpdateCentre.tsx), against a stubbed API: the
 * add-on links to Home Assistant, a Docker install without the helper shows
 * the commands and no install button, with the helper it installs (after a
 * confirm) and offers Roll back, the policy saves, release notes are text,
 * and the TVs and tablets are listed with their versions.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin.json';
import type { ServerUpdateState, UpdateCentre as Centre } from '../../api';

registerCatalog('en', adminWords);

const mocks = vi.hoisted(() => ({
  updateCentre: vi.fn(),
  setUpdatePolicy: vi.fn(),
  checkForUpdates: vi.fn(),
  installServerUpdate: vi.fn(),
  rollBackServer: vi.fn(),
  confirm: vi.fn(),
}));
vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});
vi.mock('../ui/confirm', () => ({ confirmDialog: mocks.confirm }));

import { UpdateCentre } from './UpdateCentre';

const server = (over: Partial<ServerUpdateState>): ServerUpdateState => ({
  version: '0.4.0',
  install: 'docker',
  policy: 'notify',
  checks: true,
  published: true,
  last_check: { at: 1_796_000_000, ok: true, error: null },
  latest: {
    version: '0.4.1',
    notes: '### Security\n\n- <b>not html</b>',
    security: true,
    url: 'https://github.com/o/r/releases/tag/v0.4.1',
    published_at: null,
  },
  addon: null,
  helper: null,
  commands: { verify: ['cosign verify …'], update: ['docker compose pull server announce'], rollback: ['docker compose up -d server announce'] },
  ...over,
});

const centre = (over: Partial<ServerUpdateState> = {}): Centre => ({
  server: server(over),
  screens: { shipped: '0.4.0', total: 2, behind: 1 },
  tvs: [{ id: 'tv1', name: 'Den TV', href: '#/screens/tv/tv1', state: 'working', version: '0.3.0', behind: true }],
  tablets: [{ id: 'tab', name: 'Hall tablet', href: '#/screens/panel/tab', state: 'working', version: '0.4.0', behind: false }],
});

beforeEach(() => {
  mocks.confirm.mockResolvedValue(true);
});
afterEach(() => vi.clearAllMocks());

describe('the update centre', () => {
  it('shows the commands, not a button, without the helper', async () => {
    mocks.updateCentre.mockResolvedValue(centre());
    render(<UpdateCentre />);
    expect(await screen.findByText('Version 0.4.1 is available')).toBeTruthy();
    expect(screen.getByTestId('update-commands').textContent).toContain('docker compose pull server announce');
    expect(screen.queryByRole('button', { name: 'Install 0.4.1' })).toBeNull();
    // The notes are shown as text: GitHub's words are never HTML here.
    expect(screen.getByTestId('release-notes').textContent).toContain('<b>not html</b>');
    expect(screen.getByText('Includes security fixes')).toBeTruthy();
  });

  it('installs through the helper after asking, and offers Roll back', async () => {
    const withHelper = centre({
      helper: { state: 'idle', step: null, message: null, action: null, version: null, can_roll_back: true, previous: '0.3.9' },
    });
    mocks.updateCentre.mockResolvedValue(withHelper);
    mocks.installServerUpdate.mockResolvedValue({ ...withHelper, request: 'x' });
    render(<UpdateCentre />);
    fireEvent.click(await screen.findByRole('button', { name: 'Install 0.4.1' }));
    await waitFor(() => expect(mocks.installServerUpdate).toHaveBeenCalledWith('0.4.1'));
    expect(mocks.confirm).toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Roll back to 0.3.9' })).toBeTruthy();
    expect(screen.queryByTestId('update-commands')).toBeNull();
  });

  it('does nothing when the install is not confirmed', async () => {
    mocks.confirm.mockResolvedValue(false);
    mocks.updateCentre.mockResolvedValue(centre({
      helper: { state: 'idle', step: null, message: null, action: null, version: null, can_roll_back: false, previous: null },
    }));
    render(<UpdateCentre />);
    fireEvent.click(await screen.findByRole('button', { name: 'Install 0.4.1' }));
    await waitFor(() => expect(mocks.confirm).toHaveBeenCalled());
    expect(mocks.installServerUpdate).not.toHaveBeenCalled();
  });

  it('saves the policy', async () => {
    mocks.updateCentre.mockResolvedValue(centre());
    mocks.setUpdatePolicy.mockResolvedValue(centre({ policy: 'off', checks: false }));
    render(<UpdateCentre />);
    fireEvent.click(await screen.findByRole('button', { name: "Don't check" }));
    await waitFor(() => expect(mocks.setUpdatePolicy).toHaveBeenCalledWith('off'));
    expect(await screen.findByText('Homeframe will not check for new versions.')).toBeTruthy();
  });

  it('sends the add-on to Home Assistant', async () => {
    mocks.updateCentre.mockResolvedValue(centre({
      install: 'addon', checks: false, latest: null,
      addon: { version: '0.4.0', latest: '0.4.1', update_available: true, slug: 'abc_homeframe',
        link: 'https://my.home-assistant.io/redirect/supervisor_addon/?addon=abc_homeframe' },
    }));
    render(<UpdateCentre />);
    const link = await screen.findByRole('link', { name: 'Update in Home Assistant' });
    expect(link.getAttribute('href')).toContain('addon=abc_homeframe');
    expect(screen.queryByRole('button', { name: 'Check now' })).toBeNull();
  });

  it('lists the TV and tablet apps with their versions', async () => {
    mocks.updateCentre.mockResolvedValue(centre());
    render(<UpdateCentre />);
    expect(await screen.findByText('Older than the server')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Den TV' }).getAttribute('href')).toBe('#/screens/tv/tv1');
    expect(screen.getByText('2 screens, 1 behind.')).toBeTruthy();
  });
});
