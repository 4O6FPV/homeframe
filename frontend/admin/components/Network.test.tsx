import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api')>();
  return {
    ...actual,
    api: {
      getNetwork: vi.fn(),
      saveNetwork: vi.fn(),
      getTvConnection: vi.fn(),
      saveTvConnection: vi.fn(),
    },
  };
});

import { api } from '../api';
import { NetworkAndSignIn, TvLink, restartNote } from './Network';

const network = {
  trusted_local_cidrs: '192.0.2.0/24',
  allowed_embed_hosts: '',
  cookie_secure: false,
  allowed_hosts: '',
  trusted_proxy_ips: '',
  session_max_age_seconds: 14 * 86400,
  scan_cidrs: '',
  needs_restart: [],
};

describe('Network and sign-in', () => {
  beforeEach(() => vi.clearAllMocks());

  it('saves and says which settings wait for a restart', async () => {
    vi.mocked(api.getNetwork).mockResolvedValue(network);
    vi.mocked(api.saveNetwork).mockResolvedValue({ ...network, allowed_hosts: 'screens.local', needs_restart: ['allowed_hosts'] });
    render(<NetworkAndSignIn />);

    const hosts = await screen.findByLabelText(/Names this server answers to/);
    fireEvent.change(hosts, { target: { value: 'screens.local' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(api.saveNetwork).toHaveBeenCalledWith(expect.objectContaining({ allowed_hosts: 'screens.local' })));
    expect((await screen.findAllByText(/the names it answers to take effect when the server restarts/)).length).toBeTruthy();
  });

  it('words the restart note', () => {
    expect(restartNote([])).toBe('');
    expect(restartNote(['trusted_proxy_ips'])).toContain('the proxy');
  });
});

describe('TVs', () => {
  beforeEach(() => vi.clearAllMocks());

  it('offers the address the admin was opened on and never shows the token', async () => {
    vi.mocked(api.getTvConnection).mockResolvedValue({
      lan_url: '', suggested_lan_url: 'http://192.0.2.120:8520', ha_url: 'http://ha:8123', has_ha_token: true,
    });
    vi.mocked(api.saveTvConnection).mockResolvedValue({
      lan_url: 'http://192.0.2.120:8520', suggested_lan_url: 'http://192.0.2.120:8520', ha_url: 'http://ha:8123', has_ha_token: true,
    });
    render(<TvLink />);

    const address = await screen.findByDisplayValue('http://192.0.2.120:8520');
    expect(address).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(api.saveTvConnection).toHaveBeenCalledWith({ lan_url: 'http://192.0.2.120:8520', ha_token: undefined }));

    fireEvent.click(screen.getByRole('button', { name: 'Remove token' }));
    await waitFor(() => expect(api.saveTvConnection).toHaveBeenLastCalledWith({ lan_url: 'http://192.0.2.120:8520', ha_token: '' }));
  });

  it('sets the bridge token and the activity webhook here, not in files', async () => {
    const tv = { lan_url: 'http://192.0.2.120:8520', suggested_lan_url: '', ha_url: '', has_ha_token: false };
    vi.mocked(api.getTvConnection).mockResolvedValue(tv);
    vi.mocked(api.saveTvConnection).mockResolvedValue({ ...tv, has_bridge_token: true, has_activity_webhook: true });
    render(<TvLink />);

    fireEvent.change(await screen.findByLabelText(/Bridge token/), { target: { value: 'bridge-secret' } });
    fireEvent.change(screen.getByLabelText(/Activity webhook id/), { target: { value: 'hook_1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(api.saveTvConnection).toHaveBeenCalledWith({
      lan_url: 'http://192.0.2.120:8520', bridge_token: 'bridge-secret', activity_webhook: 'hook_1',
    }));

    fireEvent.click(await screen.findByRole('button', { name: 'Remove bridge token' }));
    await waitFor(() => expect(api.saveTvConnection).toHaveBeenLastCalledWith({
      lan_url: 'http://192.0.2.120:8520', bridge_token: '',
    }));
  });
});
