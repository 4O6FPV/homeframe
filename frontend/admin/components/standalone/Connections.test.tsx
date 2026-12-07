/**
 * Bring your own services (#138), against a stubbed API: an iCloud account is
 * connected with an app-specific password and its calendars picked, a
 * Homeframe list is linked to a Todoist project (and one Home Assistant
 * already has is said so), Paperless-ngx is connected with its tags, and each
 * connection's health is listed. No password or token is ever shown back.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin.json';
import type { StandaloneState } from '../../api/standalone';

registerCatalog('en', adminWords);

const mocks = vi.hoisted(() => ({
  standalone: vi.fn(),
  listPeople: vi.fn(),
  serviceHealth: vi.fn(),
  connectDav: vi.fn(),
  davCollections: vi.fn(),
  addDavCalendar: vi.fn(),
  changeDavPassword: vi.fn(),
  connectTodoist: vi.fn(),
  taskLists: vi.fn(),
  linkList: vi.fn(),
  syncList: vi.fn(),
  unlinkList: vi.fn(),
  connectPaperless: vi.fn(),
  startSignIn: vi.fn(),
}));
vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});

import { StandaloneSources } from './Sources';

const EMPTY: StandaloneState = {
  mode: 'standalone',
  effective_mode: 'standalone',
  ha_configured: false,
  calendars: [],
  weather: null,
  lists: [
    { id: 'shopping', name: 'Shopping', kind: 'shopping', entity_id: 'todo.homeframe_shopping', open: 2 },
    { id: 'todo', name: 'To do', kind: 'todo', entity_id: 'todo.homeframe_todo', open: 0 },
  ],
  countdowns: [],
  accounts: [],
  dav_accounts: [],
  todoist: null,
  paperless: null,
};

const ICLOUD = {
  id: 'icloud_dav', provider: 'icloud' as const, label: 'sam@example.test', username: 'sam@example.test',
  server: 'https://caldav.icloud.com/…', connected_at: 1, calendars: 0, error: '', folder: '',
};
const HOME = { url: 'https://p42-caldav.icloud.com/1/calendars/home/', name: 'Home', colour: '#c58af0', events: true, tasks: false, writable: true, added: false, id: '' };
const HOLIDAYS = { ...HOME, url: 'https://p42-caldav.icloud.com/1/calendars/holidays/', name: 'US Holidays', writable: false };

beforeEach(() => {
  mocks.standalone.mockResolvedValue(EMPTY);
  mocks.listPeople.mockResolvedValue({ people: [] });
  mocks.serviceHealth.mockResolvedValue({ connections: [] });
});
afterEach(() => {
  vi.clearAllMocks();
});

describe('an iCloud account', () => {
  it('is connected with an app-specific password, and its calendars are picked', async () => {
    const connected = { ...EMPTY, dav_accounts: [ICLOUD] };
    mocks.connectDav.mockResolvedValue({ standalone: connected, account: 'icloud_dav', calendars: [HOME, HOLIDAYS], lists: [] });
    mocks.davCollections.mockResolvedValue({ calendars: [HOME, HOLIDAYS], lists: [] });
    mocks.addDavCalendar.mockResolvedValue({ ...connected, dav_accounts: [{ ...ICLOUD, calendars: 1 }] });
    render(<StandaloneSources />);
    fireEvent.click(await screen.findByRole('button', { name: 'Connect iCloud or CalDAV' }));
    // iCloud's address is known: only the email and the app-specific password are asked for.
    expect(screen.queryByLabelText(/Server address/)).toBeNull();
    const connect = screen.getAllByRole('button', { name: 'Connect iCloud or CalDAV' }).at(-1) as HTMLButtonElement;
    expect(connect.disabled).toBe(true);
    fireEvent.change(screen.getByRole('textbox', { name: 'Apple Account email' }), { target: { value: ' sam@example.test ' } });
    fireEvent.change(screen.getByLabelText(/^App password/), { target: { value: 'abcd-efgh-ijkl-mnop' } });
    fireEvent.click(connect);
    await waitFor(() => expect(mocks.connectDav).toHaveBeenCalledWith({
      provider: 'icloud', username: 'sam@example.test', password: 'abcd-efgh-ijkl-mnop',
    }));
    // The account opens on its calendars; a read-only one says so and offers no changes.
    const addHome = await screen.findByRole('button', { name: 'Add Home' });
    expect(screen.getByText(/US Holidays · read-only/)).toBeTruthy();
    expect(screen.getAllByRole('checkbox', { name: 'Add and change events from Homeframe' })).toHaveLength(1);
    fireEvent.click(addHome);
    await waitFor(() => expect(mocks.addDavCalendar).toHaveBeenCalledWith('icloud_dav', { url: HOME.url, writable: true }));
    expect(await screen.findByText('Home added.')).toBeTruthy();
    expect(document.body.textContent).not.toContain('abcd-efgh-ijkl-mnop');
    expect(document.querySelector('input[value="abcd-efgh-ijkl-mnop"]')).toBeNull();
  });

  it('a Nextcloud or other server asks for its address too', async () => {
    render(<StandaloneSources />);
    fireEvent.click(await screen.findByRole('button', { name: 'Connect iCloud or CalDAV' }));
    fireEvent.click(screen.getByRole('button', { name: 'Nextcloud' }));
    expect(screen.getByLabelText(/Nextcloud address/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Other CalDAV' }));
    expect(screen.getByLabelText(/Server address/)).toBeTruthy();
  });

  it('takes a new app password when the old one was revoked', async () => {
    mocks.standalone.mockResolvedValue({ ...EMPTY, dav_accounts: [{ ...ICLOUD, calendars: 1, error: 'The server refused the user name or app password.' }] });
    mocks.changeDavPassword.mockResolvedValue({ ...EMPTY, dav_accounts: [{ ...ICLOUD, calendars: 1 }] });
    render(<StandaloneSources />);
    expect(await screen.findByText(/refused the user name or app password/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'New app password' }));
    fireEvent.change(screen.getByLabelText(/^App password/), { target: { value: 'wxyz-wxyz-wxyz-wxyz' } });
    fireEvent.click(screen.getByRole('button', { name: 'Use this password' }));
    await waitFor(() => expect(mocks.changeDavPassword).toHaveBeenCalledWith('icloud_dav', 'wxyz-wxyz-wxyz-wxyz'));
    expect(await screen.findByText('Signed in again.')).toBeTruthy();
  });
});

describe('task managers', () => {
  const WITH_TODOIST: StandaloneState = { ...EMPTY, todoist: { label: '', connected_at: 1, error: '' } };
  const PROJECTS = [
    { remote_id: 'p1', name: 'Groceries', linked: '', in_home_assistant: '' },
    { remote_id: 'p2', name: 'Chores', linked: '', in_home_assistant: 'todo.chores' },
  ];

  it('connects Todoist with a token and links a project to the shopping list', async () => {
    mocks.connectTodoist.mockResolvedValue({ standalone: WITH_TODOIST, lists: PROJECTS });
    mocks.taskLists.mockResolvedValue({ lists: PROJECTS });
    const linked: StandaloneState = {
      ...WITH_TODOIST,
      lists: [{ ...EMPTY.lists[0]!, source: 'todoist', account: '', status: { state: 'ok', fetched_at: 2, error: '' } }, EMPTY.lists[1]!],
    };
    mocks.linkList.mockResolvedValue(linked);
    render(<StandaloneSources />);
    fireEvent.click(await screen.findByRole('button', { name: 'Link to a task manager' }));
    fireEvent.change(screen.getByLabelText(/Todoist API token/), { target: { value: '0123456789abcdef' } });
    fireEvent.click(screen.getByRole('button', { name: 'Connect Todoist' }));
    await waitFor(() => expect(mocks.connectTodoist).toHaveBeenCalledWith('0123456789abcdef'));
    // Its projects; one Home Assistant already has says so, and is not linked by accident.
    expect(await screen.findByText(/Already in Home Assistant as todo.chores/)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Link Chores' }).textContent).toBe('Link anyway');
    fireEvent.change(screen.getByRole('combobox', { name: 'Homeframe list for Groceries' }), { target: { value: 'shopping' } });
    fireEvent.click(screen.getByRole('button', { name: 'Link Groceries' }));
    await waitFor(() => expect(mocks.linkList).toHaveBeenCalledWith({
      source: 'todoist', account: '', remote_id: 'p1', list_id: 'shopping', anyway: false,
    }));
    expect(await screen.findByText(/also in Todoist/)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Sync now' })).toBeTruthy();
    expect(document.body.textContent).not.toContain('0123456789abcdef');
  });

  it('Microsoft To Do is asked for at the Microsoft sign-in, and only when wanted', async () => {
    mocks.startSignIn.mockResolvedValue({ flow: 'f1', method: 'device', user_code: 'ABCD', verification_url: 'https://microsoft.com/devicelogin', interval: 60, expires_in: 900 });
    render(<StandaloneSources />);
    fireEvent.click(await screen.findByRole('button', { name: 'Sign in to an account' }));
    fireEvent.click(screen.getByRole('button', { name: 'Microsoft 365' }));
    fireEvent.change(screen.getByRole('textbox', { name: 'Client ID' }), { target: { value: '11111111-2222-3333-4444-555555555555' } });
    fireEvent.click(screen.getByRole('checkbox', { name: 'Also my Microsoft To Do lists' }));
    fireEvent.click(screen.getByRole('button', { name: 'Get a code' }));
    await waitFor(() => expect(mocks.startSignIn).toHaveBeenCalledWith({
      provider: 'microsoft', client_id: '11111111-2222-3333-4444-555555555555', tenant: 'common', tasks: true, method: 'device',
    }));
  });
});

describe('documents', () => {
  it('connects Paperless-ngx with its tags, and never shows the token back', async () => {
    mocks.connectPaperless.mockResolvedValue({
      ...EMPTY,
      paperless: { url: 'http://paperless.local:8000', tags: ['Homeframe', 'Family'], inbox_tag: 'Homeframe inbox', connected_at: 1, has_token: true, error: '' },
    });
    render(<StandaloneSources />);
    const connect = await screen.findByRole('button', { name: 'Connect Paperless-ngx' }) as HTMLButtonElement;
    expect(connect.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(/^Paperless-ngx address/), { target: { value: 'http://paperless.local:8000' } });
    fireEvent.change(screen.getByLabelText(/^API token/), { target: { value: 'f0e1d2c3b4a59687' } });
    fireEvent.change(screen.getByLabelText(/^Tags for stored documents/), { target: { value: 'Homeframe, Family,' } });
    fireEvent.change(screen.getByLabelText(/^Inbox tag/), { target: { value: 'Homeframe inbox' } });
    fireEvent.click(connect);
    await waitFor(() => expect(mocks.connectPaperless).toHaveBeenCalledWith({
      url: 'http://paperless.local:8000', token: 'f0e1d2c3b4a59687', tags: ['Homeframe', 'Family'], inbox_tag: 'Homeframe inbox', // gitleaks:allow (made up)
    }));
    expect(await screen.findByText('Paperless-ngx is connected.')).toBeTruthy();
    expect(screen.getByText(/A token is stored/)).toBeTruthy();
    expect(document.querySelector('input[value="f0e1d2c3b4a59687"]')).toBeNull();
    expect(screen.getByRole('button', { name: 'Look for new documents now' })).toBeTruthy();
  });
});

describe('connected services', () => {
  it('lists each with how it is doing, and nothing when none is connected', async () => {
    mocks.serviceHealth.mockResolvedValue({ connections: [
      { id: 'icloud_dav', kind: 'icloud', name: 'Apple iCloud', label: 'sam@example.test', state: 'degraded',
        message: 'The server refused the user name or app password.', fix: 'Check the app password under Settings, Calendars & weather.',
        help: 'icloud-calendar', checked_at: 1 },
      { id: 'todoist', kind: 'todoist', name: 'Todoist', label: '', state: 'ok', message: '', fix: '', help: 'todoist', checked_at: 2 },
    ] });
    render(<StandaloneSources />);
    expect(await screen.findByText('Apple iCloud · sam@example.test')).toBeTruthy();
    expect(screen.getByText('Not answering')).toBeTruthy();
    expect(screen.getByText('Working')).toBeTruthy();
    expect(screen.getByText(/Check the app password/)).toBeTruthy();
  });

  it('shows no section in a house with nothing connected', async () => {
    render(<StandaloneSources />);
    await screen.findByRole('button', { name: 'Connect iCloud or CalDAV' });
    expect(screen.queryByText('Connected services')).toBeNull();
  });
});
