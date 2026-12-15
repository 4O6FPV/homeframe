/**
 * Household → Inbox (#52): a flyer's proposals are approved, edited or
 * rejected one by one; a file dropped on the page is added; the settings never
 * send a stored key back unless a new one was typed; a photo is added by its
 * link; people are linked to the household's Telegram bot with a one-time code.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { InboxItem, InboxSettings } from '../../api/inbox';

const flyer: InboxItem = {
  id: 'f1', kind: 'photo', content_type: 'image/jpeg', bytes: 9, name: 'flyer.jpg', note: 'From school',
  by_name: 'Sam', at: 1_780_000_000, status: 'pending', title: 'the school flyer', file: true,
  reading: { state: 'read', provider: 'ha', count: 2 },
  proposals: [
    {
      id: 'p1', kind: 'event', status: 'proposed', title: 'Spring concert', confidence: 0.95,
      source: 'Spring Concert, Thursday 6:30 PM', who: [{ id: 'local_mia', name: 'Mia' }], warnings: [],
      all_day: false, start: '2026-03-12T18:30:00-07:00', end: '2026-03-12T19:30:00-07:00', calendar: 'calendar.family',
    },
    {
      id: 'p2', kind: 'todo', status: 'proposed', title: 'Sign the slip', confidence: 0.5,
      source: 'Return the slip by Friday', who: [], warnings: ['This date has passed.'], list: 'todo.shopping',
    },
  ],
};

const settings: InboxSettings = {
  provider: 'ha', ha_entity: '', openai_url: '', openai_model: '', auto_read: true, retention_days: 30,
  default_calendar: '', has_openai_key: true, has_imap_password: false,
  email: { enabled: false, host: '', port: 993, username: '', folder: 'INBOX', senders: [], every_minutes: 10 },
};

const api = vi.hoisted(() => ({
  inbox: vi.fn(),
  choices: vi.fn(),
  decide: vi.fn(),
  upload: vi.fn(),
  addText: vi.fn(),
  addLink: vi.fn(),
  telegram: vi.fn(),
  telegramCode: vi.fn(),
  telegramUnlink: vi.fn(),
  testTelegram: vi.fn(),
  read: vi.fn(),
  settings: vi.fn(),
  saveSettings: vi.fn(),
  markInbox: vi.fn(),
  deleteInbox: vi.fn(),
  testReader: vi.fn(),
  testEmail: vi.fn(),
  inboxFileUrl: (id: string) => `/api/inbox/${id}/file`,
}));

vi.mock('../../api/inbox', () => ({ inboxApi: api }));

const byo = vi.hoisted(() => ({
  documentDestinations: vi.fn(),
  storeDocument: vi.fn(),
}));
vi.mock('../../api/byo', () => ({ byoApi: byo }));

import { InboxPage } from './InboxPage';

beforeEach(() => {
  vi.clearAllMocks();
  api.inbox.mockResolvedValue({ items: [flyer], pending: 1, reading: true });
  api.choices.mockResolvedValue({
    ai_tasks: [{ id: 'ai_task.local', name: 'Local AI' }], calendars: [{ id: 'calendar.family', name: 'Family' }],
    lists: [{ id: 'todo.shopping', name: 'Shopping' }], meals: false, people: [], zone: 'America/Los_Angeles', ha: true,
  });
  api.decide.mockResolvedValue(flyer);
  api.upload.mockResolvedValue(flyer);
  api.settings.mockResolvedValue(settings);
  byo.documentDestinations.mockResolvedValue({ destinations: [] });
  byo.storeDocument.mockResolvedValue({ ...flyer, filed: { service: 'paperless', at: 1_780_000_100 } });
  api.saveSettings.mockImplementation(async (sent) => ({ ...settings, ...sent }));
  api.addLink.mockResolvedValue({ ...flyer, id: 'l1', link_host: 'photos.example.com' });
  api.telegram.mockResolvedValue({
    bot: 'house_bot', error: '', linked: [{ user: 'alex', name: 'Alex', at: 1_780_000_000 }],
    people: [{ id: 'alex', name: 'Alex' }, { id: 'sam', name: 'Sam' }],
  });
  api.telegramCode.mockResolvedValue({ code: 'K7QF2M9X', expires: 1_780_000_900, bot: 'house_bot', link: 'https://t.me/house_bot?start=K7QF2M9X' });
  api.telegramUnlink.mockResolvedValue({ ok: true });
});

describe('the household inbox page', () => {
  it('stores a document in Paperless-ngx while its proposals still wait, and says where it went', async () => {
    byo.documentDestinations.mockResolvedValue({ destinations: [
      { service: 'paperless', account: '', name: 'Paperless-ngx', where: 'http://paperless.local/…' },
    ] });
    render(<InboxPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Store in Paperless-ngx' }));
    await waitFor(() => expect(byo.storeDocument).toHaveBeenCalledWith('f1', { service: 'paperless', account: '' }));
  });

  it('offers no storing once the original is gone or it was stored', async () => {
    byo.documentDestinations.mockResolvedValue({ destinations: [
      { service: 'paperless', account: '', name: 'Paperless-ngx', where: 'http://paperless.local/…' },
    ] });
    api.inbox.mockResolvedValue({ items: [
      { ...flyer, file: false },
      { ...flyer, id: 'f2', note: 'Stored one', filed: { service: 'paperless', at: 1_780_000_100 } },
    ], pending: 2, reading: true });
    render(<InboxPage />);
    expect(await screen.findByText('Stored in Paperless-ngx')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Store in Paperless-ngx' })).toBeNull();
  });

  it('shows each proposal with how sure it was and where it came from', async () => {
    render(<InboxPage />);
    const list = await screen.findByRole('list', { name: 'What From school proposes' });
    expect(within(list).getByText('Spring concert')).toBeTruthy();
    expect(within(list).getByText('Sure')).toBeTruthy();
    expect(within(list).getByText('Check this')).toBeTruthy();
    expect(within(list).getByText('Spring Concert, Thursday 6:30 PM')).toBeTruthy();
    expect(within(list).getByText('This date has passed.')).toBeTruthy();
    expect(await within(list).findByText(/To Family · For Mia/)).toBeTruthy();
    expect(screen.getByText('2 things from the school flyer')).toBeTruthy();
  });

  it('approves, edits and rejects one at a time', async () => {
    render(<InboxPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Approve Spring concert' }));
    await waitFor(() => expect(api.decide).toHaveBeenCalledWith('f1', 'p1', 'approve', undefined));

    fireEvent.click(screen.getByRole('button', { name: 'Reject Sign the slip' }));
    await waitFor(() => expect(api.decide).toHaveBeenCalledWith('f1', 'p2', 'reject', undefined));

    fireEvent.click(screen.getByRole('button', { name: 'Edit Spring concert' }));
    const form = screen.getByRole('form', { name: 'Edit Spring concert' });
    fireEvent.change(within(form).getByLabelText('What'), { target: { value: 'Spring concert (Mia sings)' } });
    fireEvent.change(within(form).getByLabelText('Starts'), { target: { value: '19:00' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Approve with changes' }));
    await waitFor(() => expect(api.decide).toHaveBeenLastCalledWith('f1', 'p1', 'approve', expect.objectContaining({
      title: 'Spring concert (Mia sings)', start: '2026-03-12T19:00', calendar: 'calendar.family',
    })));
  });

  it('adds a file dropped on it', async () => {
    render(<InboxPage />);
    const file = new File(['%PDF-1.7'], 'trip.pdf', { type: 'application/pdf' });
    fireEvent.drop(await screen.findByTestId('inbox-drop'), { dataTransfer: { files: [file] } });
    await waitFor(() => expect(api.upload).toHaveBeenCalledWith(file));
    expect(await screen.findByText('Added. Reading it now…')).toBeTruthy();
  });

  it('says where documents go, and keeps a stored key unless a new one is typed', async () => {
    render(<InboxPage />);
    expect((await screen.findAllByText(/sent to nobody but the AI you choose here/)).length).toBeGreaterThan(0);
    fireEvent.click(await screen.findByRole('button', { name: 'Save inbox settings' }));
    await waitFor(() => expect(api.saveSettings).toHaveBeenCalled());
    const sent = api.saveSettings.mock.calls[0]?.[0];
    expect(sent).toMatchObject({ provider: 'ha', openai_key: null, imap_password: null });
    expect(sent).not.toHaveProperty('has_openai_key');
  });

  it('says where the documents go once, not again above the settings’ buttons', async () => {
    render(<InboxPage />);
    // The settings are there: the note used to be said a second time inside them.
    await screen.findByRole('button', { name: 'Save inbox settings' });
    expect(screen.getAllByText(/^Photos, PDFs and emails stay on this server/)).toHaveLength(1);
  });

  it('adds a photo by its link, and says where a linked photo lives', async () => {
    api.inbox.mockResolvedValue({ items: [{ ...flyer, link_host: 'photos.example.com', via: 'telegram' }], pending: 1, reading: true });
    render(<InboxPage />);
    expect(await screen.findByText(/a link to photos\.example\.com · by Telegram/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText(/^Or add a photo by its link/), { target: { value: ' https://photos.example.com/flyer.jpg ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add the photo' }));
    await waitFor(() => expect(api.addLink).toHaveBeenCalledWith('https://photos.example.com/flyer.jpg'));
  });

  it('links someone to the Telegram bot with a code, and keeps the stored token', async () => {
    api.settings.mockResolvedValue({ ...settings, telegram: { enabled: true }, has_telegram_token: true });
    render(<InboxPage />);
    expect(await screen.findByText('Your bot is @house_bot.')).toBeTruthy();
    const linked = screen.getByRole('list', { name: 'Linked to the bot' });
    expect(within(linked).getByText('Alex')).toBeTruthy();
    const who = screen.getByLabelText('Link someone');
    expect(within(who).queryByText('Alex')).toBeNull();
    fireEvent.change(who, { target: { value: 'sam' } });
    fireEvent.click(screen.getByRole('button', { name: 'Make a link code' }));
    await waitFor(() => expect(api.telegramCode).toHaveBeenCalledWith('sam'));
    expect(await screen.findByText(/Sam: send \/start K7QF2M9X to @house_bot/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Unlink Alex' }));
    await waitFor(() => expect(api.telegramUnlink).toHaveBeenCalledWith('alex'));
    fireEvent.click(screen.getByRole('button', { name: 'Save inbox settings' }));
    await waitFor(() => expect(api.saveSettings).toHaveBeenCalled());
    const sent = api.saveSettings.mock.calls[0]?.[0];
    expect(sent).toMatchObject({ telegram: { enabled: true }, telegram_token: null });
    expect(sent).not.toHaveProperty('has_telegram_token');
  });
});
