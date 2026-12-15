import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api')>();
  return { ...actual, api: { getOidc: vi.fn(), saveOidc: vi.fn(), testOidc: vi.fn(), linkOidc: vi.fn() } };
});

import { api } from '../api';
import { groupList, OidcSignInSection, testLines } from './OidcSignIn';

const loaded = {
  enabled: false,
  label: '',
  issuer: '',
  client_id: '',
  scopes: 'openid profile email groups',
  groups_claim: 'groups',
  admin_groups: [],
  adult_groups: [],
  kid_groups: [],
  create_accounts: true,
  default_dashboard_id: null,
  email_links: [],
  has_client_secret: false,
  redirect_uris: [
    { where: 'here' as const, url: 'http://192.0.2.10:8080/api/auth/oidc/callback' },
    { where: 'public' as const, url: 'https://home.example.com/api/auth/oidc/callback' },
  ],
  accounts: [
    { id: 'owner', name: 'Owner', role: 'admin' as const, has_password: true, oidc_linked: false },
    { id: 'sam', name: 'Sam', role: 'viewer' as const, has_password: true, oidc_linked: false },
  ],
  boards: [{ id: 'family', name: 'Family' }],
};

describe('Sign in with your own provider', () => {
  beforeEach(() => vi.clearAllMocks());

  it('saves the settings, the groups as lists, and the secret only when one was typed', async () => {
    vi.mocked(api.getOidc).mockResolvedValue(loaded);
    vi.mocked(api.saveOidc).mockImplementation(async ({ client_secret: _s, clear_client_secret: _c, ...body }) => ({
      ...loaded, ...body, has_client_secret: true,
    }));
    render(<OidcSignInSection />);

    fireEvent.click(await screen.findByLabelText(/Offer this on the sign-in page/));
    fireEvent.change(screen.getByLabelText(/Issuer address/), { target: { value: 'https://auth.example.com' } });
    fireEvent.change(screen.getByLabelText(/Client ID/), { target: { value: 'homeframe' } });
    fireEvent.change(screen.getByLabelText(/Client secret/), { target: { value: 'hunter2-hunter2' } });
    fireEvent.change(screen.getByLabelText(/Groups that are admins/), { target: { value: ' house admins , owners ' } });
    fireEvent.change(screen.getByLabelText(/Groups that are kids/), { target: { value: 'kids' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(api.saveOidc).toHaveBeenCalledWith({
      enabled: true,
      label: '',
      issuer: 'https://auth.example.com',
      client_id: 'homeframe',
      scopes: 'openid profile email groups',
      groups_claim: 'groups',
      admin_groups: ['house admins', 'owners'],
      adult_groups: [],
      kid_groups: ['kids'],
      create_accounts: true,
      default_dashboard_id: null,
      email_links: [],
      client_secret: 'hunter2-hunter2',
    }));
    // The typed secret is gone from the page once it is saved.
    await waitFor(() => expect((screen.getByLabelText(/Client secret/) as HTMLInputElement).value).toBe(''));
    expect(screen.getByLabelText(/Remove the saved secret/)).toBeTruthy();

    // A second save, with nothing typed, sends no secret at all.
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(api.saveOidc).toHaveBeenCalledTimes(2));
    expect(vi.mocked(api.saveOidc).mock.calls[1]?.[0]).not.toHaveProperty('client_secret');
  });

  it('shows each redirect address to copy', async () => {
    vi.mocked(api.getOidc).mockResolvedValue(loaded);
    render(<OidcSignInSection />);
    const here = await screen.findByLabelText(/The address this page is open on/) as HTMLInputElement;
    expect(here.value).toBe('http://192.0.2.10:8080/api/auth/oidc/callback');
    expect(here.readOnly).toBe(true);
    expect((screen.getByLabelText(/Your public address/) as HTMLInputElement).value)
      .toBe('https://home.example.com/api/auth/oidc/callback');
  });

  it('tests the issuer in the form and says what was found', async () => {
    vi.mocked(api.getOidc).mockResolvedValue({ ...loaded, issuer: 'https://auth.example.com' });
    vi.mocked(api.testOidc).mockResolvedValue({
      ok: false,
      checks: [
        { id: 'discovery', ok: true, issuer: 'https://auth.example.com' },
        { id: 'keys', ok: true, count: 2 },
        { id: 'pkce', ok: true },
        { id: 'scopes', ok: false, missing: ['groups'] },
      ],
      warnings: [],
    });
    render(<OidcSignInSection />);
    fireEvent.click(await screen.findByRole('button', { name: 'Test' }));
    await waitFor(() => expect(api.testOidc).toHaveBeenCalledWith('https://auth.example.com'));
    expect(await screen.findByText(/It publishes 2 signing keys/)).toBeTruthy();
    expect(screen.getByText(/does not list these scopes: groups/)).toBeTruthy();
    expect(screen.getByRole('alert').textContent).toMatch(/did not work/);
  });

  it('offers the sign-out settings with the addresses to register, and saves them', async () => {
    const withSignOut = {
      ...loaded,
      rp_logout: false,
      backchannel_logout: true,
      post_logout_uris: [{ where: 'here' as const, url: 'http://192.0.2.10:8080/login' }],
      backchannel_uris: [{ where: 'here' as const, url: 'http://192.0.2.10:8080/api/auth/oidc/backchannel-logout' }],
      frontchannel_logout: true,
      frontchannel_uris: [{ where: 'here' as const, url: 'http://192.0.2.10:8080/api/auth/oidc/frontchannel-logout' }],
    };
    vi.mocked(api.getOidc).mockResolvedValue(withSignOut);
    vi.mocked(api.saveOidc).mockResolvedValue(withSignOut);
    render(<OidcSignInSection />);

    const out = await screen.findByLabelText(/Sign out of your provider when signing out of Homeframe/) as HTMLInputElement;
    const back = screen.getByLabelText(/Let your provider sign people out of Homeframe/) as HTMLInputElement;
    // Signing out at the provider is off until asked for; the provider's own word is on.
    const front = screen.getByLabelText(/sign-out page sign people out of Homeframe/) as HTMLInputElement;
    expect([out.checked, back.checked, front.checked]).toEqual([false, true, true]);
    expect((screen.getByLabelText(/Return address after signing out/) as HTMLInputElement).value)
      .toBe('http://192.0.2.10:8080/login');
    expect((screen.getByLabelText(/Back-channel logout address/) as HTMLInputElement).value)
      .toBe('http://192.0.2.10:8080/api/auth/oidc/backchannel-logout');
    expect((screen.getByLabelText(/Front-channel logout address/) as HTMLInputElement).value)
      .toBe('http://192.0.2.10:8080/api/auth/oidc/frontchannel-logout');

    fireEvent.click(front);
    fireEvent.click(out);
    fireEvent.click(back);
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(api.saveOidc).toHaveBeenCalled());
    const sent = vi.mocked(api.saveOidc).mock.calls[0]?.[0];
    expect(sent).toMatchObject({ rp_logout: true, backchannel_logout: false, frontchannel_logout: false });
    // The addresses are the server's to say, never sent back.
    expect(sent).not.toHaveProperty('post_logout_uris');
    expect(sent).not.toHaveProperty('backchannel_uris');
    expect(sent).not.toHaveProperty('frontchannel_uris');
  });

  it('offers only accounts that are not admins for linking by email', async () => {
    vi.mocked(api.getOidc).mockResolvedValue(loaded);
    render(<OidcSignInSection />);
    fireEvent.click(await screen.findByRole('button', { name: 'Add an email' }));
    const options = Array.from((screen.getByLabelText(/Homeframe account/) as HTMLSelectElement).options).map((o) => o.value);
    expect(options).toEqual(['', 'sam']);
  });

  it('keeps Link my account for when the provider is on', async () => {
    vi.mocked(api.getOidc).mockResolvedValue(loaded);
    render(<OidcSignInSection />);
    const button = await screen.findByRole('button', { name: 'Link my account' });
    expect(button.getAttribute('aria-disabled')).toBe('true');
    fireEvent.click(button);
    expect(api.linkOidc).not.toHaveBeenCalled();
  });
});

describe('helpers', () => {
  it('splits group names on commas and keeps their inner spaces', () => {
    expect(groupList(' a , b c ,, ')).toEqual(['a', 'b c']);
  });

  it('says what the provider can do about signing out, without calling it a failure', () => {
    const lines = testLines({
      ok: true, checks: [{ id: 'pkce', ok: true }], warnings: [],
      logout: { end_session: false, backchannel: true, frontchannel: false },
    });
    expect(lines.map((line) => line.ok)).toEqual([true, true, true, true]);
    expect(lines[1]?.text).toMatch(/has no sign-out address/);
    expect(lines[2]?.text).toMatch(/can tell Homeframe when someone signs out/);
    expect(lines[3]?.text).toMatch(/does not say its sign-out page can sign people out/);
  });

  it('adds the plain-http warning to the test lines', () => {
    const lines = testLines({ ok: true, checks: [{ id: 'pkce', ok: true }], warnings: ['http'] });
    expect(lines).toHaveLength(2);
    expect(lines[1]?.ok).toBe(false);
  });
});
