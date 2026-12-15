/** Settings → Integrations and Home's banner (#132; backend api/integrations.py). */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api', () => {
  class MockApiError extends Error {
    constructor(message: string, readonly status: number) { super(message); }
  }
  return { ApiError: MockApiError, api: { integrations: vi.fn(), testIntegration: vi.fn() } };
});

import { api } from '../api';
import type { Integration, IntegrationsView } from '../api';
import { Integrations } from './Integrations';
import { IntegrationsBanner } from './IntegrationsBanner';

const mocked = api as unknown as Record<string, ReturnType<typeof vi.fn>>;

const item = (over: Partial<Integration>): Integration => ({
  id: 'x', name: 'X', credential: 'api_key', fix: '#/settings', help: '', live: true,
  set_up: true, state: 'ok', since: null, checked_at: null, problem: null, host: '',
  version: '', compat: { status: 'unknown', oldest: null, newest: null },
  failing: 0, total: 0, powers: [], screens: 0, ...over,
});

const immich = item({
  id: 'immich', name: 'Immich', state: 'problem', problem: { code: 'refused' },
  fix: '#/settings/connection-immich', host: '192.0.2.10:2283', since: 1_796_392_744,
  powers: [{ what: 'photos', count: 3 }], screens: 3,
});
const plex = item({
  id: 'plex', name: 'Plex', credential: 'token', state: 'problem', problem: { code: 'no_answer' },
  host: '192.0.2.10:32400', powers: [{ what: 'plex_rows', count: 2 }], screens: 2,
});
const music = item({
  id: 'music_assistant', name: 'Music Assistant', credential: 'token', version: '2.11.0b10',
  compat: { status: 'tested', oldest: null, newest: '2.11' }, powers: [{ what: 'music_rooms', count: 4 }],
});
const frigate = item({
  id: 'frigate', name: 'Frigate', version: '0.19.0', compat: { status: 'newer', oldest: null, newest: '0.18' },
  powers: [{ what: 'cameras', count: 5 }, { what: 'doorbell' }],
});
const mealie = item({ id: 'mealie', name: 'Mealie', state: 'off', set_up: false, fix: '#/settings/connection-mealie' });

const view = (items: Integration[], broken: string[] = []): IntegrationsView => ({
  integrations: items, broken_on_screens: broken,
});

beforeEach(() => vi.clearAllMocks());

describe('Integrations', () => {
  it('says what is wrong in plain words, what each powers, and its version', async () => {
    mocked.integrations!.mockResolvedValue(view([music, immich, plex, frigate, mealie]));
    render(<Integrations />);
    expect(await screen.findByText('Immich rejected the API key')).toBeTruthy();
    expect(screen.getByText("Plex didn't answer at 192.0.2.10:32400")).toBeTruthy();
    expect(screen.getByText(/Photos on 3 screens/)).toBeTruthy();
    expect(screen.getByText(/Music in 4 rooms/)).toBeTruthy();
    expect(screen.getByText(/5 cameras · Doorbell camera/)).toBeTruthy();
    expect(screen.getByText('Version 2.11.0b10')).toBeTruthy();
    expect(screen.getByText('Tested')).toBeTruthy();
    expect(screen.getByText('Newer than tested (0.18)')).toBeTruthy();
    // Problems first, each with its way to the fix.
    const fix = screen.getAllByRole('link', { name: 'Fix it' });
    expect(fix.map((link) => link.getAttribute('href'))).toEqual(['#/settings/connection-immich', '#/settings']);
    expect(screen.getByRole('link', { name: 'Set up' }).getAttribute('href')).toBe('#/settings/connection-mealie');
  });

  it('tests one now and shows what it found', async () => {
    mocked.integrations!.mockResolvedValue(view([immich]));
    mocked.testIntegration!.mockResolvedValue({
      integration: { ...immich, state: 'ok', problem: null, version: '3.4.2', checked_at: Date.now() / 1000,
        compat: { status: 'tested', oldest: null, newest: '3.4' } },
    });
    render(<Integrations />);
    fireEvent.click(await screen.findByRole('button', { name: 'Test Immich' }));
    await waitFor(() => expect(mocked.testIntegration).toHaveBeenCalledWith('immich'));
    expect(await screen.findByText('Immich answered.')).toBeTruthy();
    expect(screen.getByText('Version 3.4.2')).toBeTruthy();
    expect(screen.queryByText('Immich rejected the API key')).toBeNull();
  });

  it('shows when an ntfy notification last went out and last failed', async () => {
    const ntfy = item({
      id: 'ntfy', name: 'ntfy notifications', credential: 'token', live: false, fix: '#/people',
      state: 'problem', problem: { code: 'refused' }, host: 'ntfy.example.com',
      delivery: { last_ok: Date.now() / 1000 - 7200, last_failed: Date.now() / 1000 - 60 },
    });
    const waiting = item({ id: 'ntfy', name: 'ntfy notifications', live: false, state: 'unknown' });
    mocked.integrations!.mockResolvedValue(view([ntfy]));
    const { unmount } = render(<Integrations />);
    expect(await screen.findByText('ntfy notifications rejected the token')).toBeTruthy();
    expect(screen.getByText(/^Last delivered /)).toBeTruthy();
    expect(screen.getByText(/^Last failed /)).toBeTruthy();
    unmount();

    // Before any notification: it says what it is waiting for, not "Test asks it now".
    mocked.integrations!.mockResolvedValue(view([waiting]));
    render(<Integrations />);
    expect(await screen.findByText(/No notification has gone out through ntfy/)).toBeTruthy();
    expect(screen.queryByText(/Test asks it now/)).toBeNull();
    expect(screen.queryByText(/^Last delivered /)).toBeNull();
  });

  it('says whose ntfy notifications are arriving, by name and never by topic (#239)', async () => {
    const now = Date.now() / 1000;
    const person = (over: Record<string, unknown>) => ({
      id: 'person_x', name: 'X', state: 'ok', since: null, last_ok: null, last_failed: null, problem: null, ...over,
    });
    const ntfy = item({
      id: 'ntfy', name: 'ntfy notifications', credential: 'token', live: false, fix: '#/people',
      state: 'ok', delivery: {
        last_ok: now - 60, last_failed: now - 600, people: [
          person({ id: 'person_alex', name: 'Alex', state: 'problem', since: now - 3600, last_failed: now - 600, problem: { code: 'refused' } }),
          person({ id: 'person_pat', name: 'Pat', state: 'unknown' }),
          person({ id: 'person_sam', name: 'Sam', state: 'ok', last_ok: now - 60 }),
          person({
            id: 'person_lee', name: 'Lee', state: 'ok', last_ok: now - 60, last_failed: now - 7200,
            last_problem: { code: 'timeout' },
          }),
        ],
      },
    } as Partial<Integration>);
    mocked.integrations!.mockResolvedValue(view([ntfy]));
    const { container } = render(<Integrations />);
    expect(await screen.findByText("Each person's notifications")).toBeTruthy();
    const rows = [...container.querySelectorAll('[data-delivery-person]')].map((row) => row.textContent);
    expect(rows[0]).toMatch(/^AlexNot arrivingNot working since .+\. The ntfy server rejected their token\.$/);
    expect(rows[1]).toBe('PatNothing sent yetNothing has been sent to them since Homeframe began keeping track.');
    expect(rows[2]).toMatch(/^SamArrivingLast delivered [^.]+\.$/);
    // Arriving again, with the last failure and why (#239).
    expect(rows[3]).toMatch(/^LeeArrivingLast delivered .+\. Last failed .+: Their ntfy server took too long to answer\.$/);
    expect(container.textContent).not.toMatch(/person_/);
  });

  it('says how many people a failing ntfy row is failing for', async () => {
    const ntfy = item({
      id: 'ntfy', name: 'ntfy notifications', credential: 'token', live: false, fix: '#/people',
      state: 'problem', problem: { code: 'refused' }, failing: 1, total: 3,
    });
    mocked.integrations!.mockResolvedValue(view([ntfy]));
    const { container } = render(<Integrations />);
    expect(await screen.findByText('Not arriving for 1 person.')).toBeTruthy();
    expect(container.textContent).not.toMatch(/1 of 3 not working/);
  });

  it('says when it could not read the list', async () => {
    mocked.integrations!.mockRejectedValue(new Error('Server error'));
    render(<Integrations />);
    expect(await screen.findByText('Could not read the integrations: Server error')).toBeTruthy();
  });
});

describe("Home's banner", () => {
  it('names a broken service the screens rely on, and links to the page', async () => {
    mocked.integrations!.mockResolvedValue(view([immich, music], ['immich']));
    render(<IntegrationsBanner />);
    expect(await screen.findByText("Immich isn't working, and screens rely on it.")).toBeTruthy();
    expect(screen.getByText('Immich rejected the API key')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'See Integrations' }).getAttribute('href')).toBe('#/settings/services');
  });

  it('is not there when nothing the screens use is broken', async () => {
    mocked.integrations!.mockResolvedValue(view([music]));
    const { container } = render(<IntegrationsBanner />);
    await waitFor(() => expect(mocked.integrations).toHaveBeenCalled());
    expect(container.textContent).toBe('');
  });
});
