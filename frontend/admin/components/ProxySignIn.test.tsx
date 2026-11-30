import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api')>();
  return { ...actual, api: { getProxySignIn: vi.fn(), saveProxySignIn: vi.fn() } };
});

import { api } from '../api';
import { ProxySignInSection, seenLine } from './ProxySignIn';

const loaded = {
  enabled: false,
  trusted_proxies: '',
  user_header: 'Remote-User',
  session_minutes: 60,
  logout_url: '',
  mappings: [],
  accounts: [
    { id: 'owner', name: 'Owner', role: 'admin' as const },
    { id: 'sam', name: 'Sam', role: 'viewer' as const },
  ],
  seen: { peer: '192.0.2.50', trusted: false, proxy_user: null },
};

describe('Sign-in through your proxy', () => {
  beforeEach(() => vi.clearAllMocks());

  it('maps a proxy name to an account and saves only the settings', async () => {
    vi.mocked(api.getProxySignIn).mockResolvedValue(loaded);
    vi.mocked(api.saveProxySignIn).mockImplementation(async (body) => ({ ...loaded, ...body }));
    render(<ProxySignInSection />);

    fireEvent.click(await screen.findByLabelText(/Let the proxy sign phones in/));
    fireEvent.change(screen.getByLabelText(/Proxy addresses/), { target: { value: 'npm' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add a person' }));
    fireEvent.change(screen.getByLabelText(/Proxy username/), { target: { value: 'phone-sam' } });
    fireEvent.change(screen.getByLabelText(/Signs in as/), { target: { value: 'sam' } });
    // A viewer mapping has no admin switch to get wrong.
    expect(screen.queryByLabelText(/Allow the admin this way/)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(api.saveProxySignIn).toHaveBeenCalledWith({
      enabled: true,
      trusted_proxies: 'npm',
      user_header: 'Remote-User',
      session_minutes: 60,
      logout_url: '',
      mappings: [{ remote_user: 'phone-sam', user_id: 'sam', allow_admin: false }],
    }));
  });

  it('asks before letting an admin account in through the proxy', async () => {
    vi.mocked(api.getProxySignIn).mockResolvedValue({
      ...loaded,
      mappings: [{ remote_user: 'phone-owner', user_id: 'owner', allow_admin: false }],
    });
    render(<ProxySignInSection />);
    const allow = await screen.findByLabelText(/Allow the admin this way/);
    expect((allow as HTMLInputElement).checked).toBe(false);
  });

  it('says what the server saw', () => {
    expect(seenLine(loaded.seen)).toContain('not a trusted proxy');
    expect(seenLine({ peer: '192.0.2.10', trusted: true, proxy_user: 'phone-sam' })).toContain('signed in there as phone-sam');
  });
});
