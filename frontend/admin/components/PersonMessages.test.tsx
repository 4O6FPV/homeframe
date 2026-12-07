/**
 * Household → Send a message and Settings → Activity → Messages
 * (PersonMessages.tsx; backend api/messages.py, docs/MESSAGES.md).
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api', () => {
  class MockApiError extends Error {
    constructor(message: string, readonly status: number) { super(message); }
  }
  return {
    ApiError: MockApiError,
    api: { messages: vi.fn(), sendMessage: vi.fn(), cancelMessage: vi.fn(), saveMessageSettings: vi.fn(), saveMessageChime: vi.fn() },
  };
});

import { api } from '../api';
import type { SentMessage } from '../api';
import { MessageHistory, SendMessage } from './PersonMessages';

const mocked = api as unknown as Record<string, ReturnType<typeof vi.fn>>;

const message = (over: Partial<SentMessage> = {}): SentMessage => ({
  id: 'aaaaaaaaaaaa', to_kind: 'person', to: 'person.sam', to_name: 'Sam', text: 'The package is here',
  urgent: false, sender: 'Alex', sent_at: 1_764_000_000, expires_at: 1_764_086_400, status: 'showing',
  reason: 'On the screens in Kitchen, where Sam is', shown_on: ['Kitchen wall'], finished_at: null, seen_on: '',
  ...over,
});

const overview = (messages: SentMessage[] = [], sam: { phone?: boolean; deliver?: 'auto' | 'phone' | 'both' } = {}) => ({
  messages,
  people: [{ entity_id: 'person.sam', name: 'Sam', phone: true, deliver: 'auto' as const, ...sam }],
  rooms: [{ id: 'kitchen', name: 'Kitchen' }],
  settings: { privacy: 'away' as const, chime: true },
});

async function pickSam() {
  await screen.findByRole('option', { name: 'Sam' });
  fireEvent.change(screen.getByLabelText(/^To/), { target: { value: 'person:person.sam' } });
  fireEvent.change(screen.getByLabelText(/^Message/), { target: { value: 'Test' } });
}

const whereButton = (name: string) => within(screen.getByRole('group', { name: 'Where' })).getByRole('button', { name }) as HTMLButtonElement;

beforeEach(() => vi.clearAllMocks());

describe('Send a message', () => {
  it('sends to a person and says where it went', async () => {
    mocked.messages!.mockResolvedValue(overview());
    mocked.sendMessage!.mockResolvedValue({ ok: true, message: message() });
    render(<SendMessage />);
    const to = await screen.findByLabelText(/^To/);
    await screen.findByRole('option', { name: 'Sam' });
    fireEvent.change(to, { target: { value: 'person:person.sam' } });
    fireEvent.change(screen.getByLabelText(/^Message/), { target: { value: 'The package is here' } });
    fireEvent.click(screen.getByRole('checkbox', { name: /Urgent/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    expect(await screen.findByText('Showing. On the screens in Kitchen, where Sam is.')).toBeTruthy();
    expect(mocked.sendMessage).toHaveBeenCalledWith({ person: 'person.sam', text: 'The package is here', urgent: true, hours: 24 });
  });

  it('sends to a room, and cannot send with nobody chosen', async () => {
    mocked.messages!.mockResolvedValue(overview());
    mocked.sendMessage!.mockResolvedValue({ ok: true, message: message({ to_kind: 'room', status: 'waiting', reason: 'Waiting for a screen in Kitchen' }) });
    render(<SendMessage />);
    await screen.findByRole('option', { name: 'Kitchen' });
    fireEvent.change(screen.getByLabelText(/^Message/), { target: { value: 'Dinner' } });
    expect((screen.getByRole('button', { name: 'Send' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(/^To/), { target: { value: 'room:kitchen' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    expect(await screen.findByText('Waiting. Waiting for a screen in Kitchen.')).toBeTruthy();
    expect(mocked.sendMessage).toHaveBeenCalledWith({ room: 'kitchen', text: 'Dinner', urgent: false, hours: 24 });
  });

  it('sends only to the screens chosen, and a room offers its own (#127)', async () => {
    mocked.messages!.mockResolvedValue({
      ...overview(),
      screens: [
        { id: 'kitchen-wall', name: 'Kitchen wall', room: 'kitchen', room_name: 'Kitchen', kind: 'screen', online: true },
        { id: 'office-tab', name: 'Office tablet', room: 'office', room_name: 'Office', kind: 'screen', online: false },
      ],
    });
    mocked.sendMessage!.mockResolvedValue({ ok: true, message: message({ reason: 'On Office tablet' }) });
    render(<SendMessage />);
    await pickSam();
    fireEvent.click(screen.getByRole('checkbox', { name: /Choose the screens/ }));
    const send = screen.getByRole('button', { name: 'Send' }) as HTMLButtonElement;
    expect(send.disabled).toBe(true);
    fireEvent.click(screen.getByRole('checkbox', { name: 'Office tablet · Office · closed now' }));
    expect(send.disabled).toBe(false);
    fireEvent.click(send);
    await screen.findByText('Showing. On Office tablet.');
    expect(mocked.sendMessage).toHaveBeenCalledWith({ person: 'person.sam', text: 'Test', urgent: false, hours: 24, screens: ['office-tab'] });

    fireEvent.click(whereButton('Their phone'));
    expect(screen.queryByRole('checkbox', { name: /Choose the screens/ })).toBeNull();
    fireEvent.change(screen.getByLabelText(/^To/), { target: { value: 'room:kitchen' } });
    fireEvent.click(screen.getByRole('checkbox', { name: /Choose the screens/ }));
    expect(screen.getByRole('checkbox', { name: 'Kitchen wall · Kitchen' })).toBeTruthy();
    expect(screen.queryByRole('checkbox', { name: /Office tablet/ })).toBeNull();
  });

  it('says why a send was refused', async () => {
    mocked.messages!.mockResolvedValue(overview());
    mocked.sendMessage!.mockRejectedValue(new Error('There is nobody called Sam here.'));
    render(<SendMessage />);
    await screen.findByRole('option', { name: 'Sam' });
    fireEvent.change(screen.getByLabelText(/^To/), { target: { value: 'person:person.sam' } });
    fireEvent.change(screen.getByLabelText(/^Message/), { target: { value: 'Hi' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    expect(await screen.findByText('There is nobody called Sam here.')).toBeTruthy();
  });

  it('saves who sees a private message’s words', async () => {
    mocked.messages!.mockResolvedValue(overview());
    mocked.saveMessageSettings!.mockResolvedValue({ privacy: 'always' });
    render(<SendMessage />);
    const privacy = await screen.findByLabelText(/^Private messages/);
    await waitFor(() => expect((privacy as HTMLSelectElement).disabled).toBe(false));
    fireEvent.change(privacy, { target: { value: 'always' } });
    expect(await screen.findByText('Saved.')).toBeTruthy();
    expect(mocked.saveMessageSettings).toHaveBeenCalledWith('always');
  });
});

describe('where a message goes', () => {
  it('sends it to their phone only', async () => {
    mocked.messages!.mockResolvedValue(overview());
    mocked.sendMessage!.mockResolvedValue({ ok: true, message: message({ deliver: 'phone', reason: 'On Sam’s phone' }) });
    render(<SendMessage />);
    await pickSam();
    expect(whereButton('Where they are').getAttribute('aria-pressed')).toBe('true');
    fireEvent.click(whereButton('Their phone'));
    expect(whereButton('Their phone').getAttribute('aria-pressed')).toBe('true');
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    await screen.findByText(/Showing\./);
    expect(mocked.sendMessage).toHaveBeenCalledWith({ person: 'person.sam', text: 'Test', urgent: false, hours: 24, deliver: 'phone' });
  });

  it('shows the person’s default and sends both, silently', async () => {
    mocked.messages!.mockResolvedValue(overview([], { deliver: 'both' }));
    mocked.sendMessage!.mockResolvedValue({ ok: true, message: message() });
    render(<SendMessage />);
    await pickSam();
    expect(whereButton('Both').getAttribute('aria-pressed')).toBe('true');
    fireEvent.click(screen.getByRole('checkbox', { name: /Silent/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    await screen.findByText(/Showing\./);
    // Their default is not sent: the server applies it, so a later change of it still holds.
    expect(mocked.sendMessage).toHaveBeenCalledWith({ person: 'person.sam', text: 'Test', urgent: false, hours: 24, silent: true });
  });

  it('cannot pick their phone when they have none, and says why', async () => {
    mocked.messages!.mockResolvedValue(overview([], { phone: false, deliver: 'phone' }));
    render(<SendMessage />);
    await pickSam();
    expect(whereButton('Their phone').disabled).toBe(true);
    expect(whereButton('Where they are').getAttribute('aria-pressed')).toBe('true');
    expect(screen.getByText(/Sam has no phone to send to yet/)).toBeTruthy();
  });

  it('has no Where for a room', async () => {
    mocked.messages!.mockResolvedValue(overview());
    render(<SendMessage />);
    await screen.findByRole('option', { name: 'Kitchen' });
    fireEvent.change(screen.getByLabelText(/^To/), { target: { value: 'room:kitchen' } });
    expect(screen.queryByRole('group', { name: 'Where' })).toBeNull();
  });

  it('turns the chime off for the house', async () => {
    mocked.messages!.mockResolvedValue(overview());
    mocked.saveMessageChime!.mockResolvedValue({ privacy: 'away', chime: false });
    render(<SendMessage />);
    const chime = await screen.findByRole('checkbox', { name: /Chime on screens/ });
    await waitFor(() => expect((chime as HTMLInputElement).disabled).toBe(false));
    fireEvent.click(chime);
    expect(await screen.findByText('Saved.')).toBeTruthy();
    expect(mocked.saveMessageChime).toHaveBeenCalledWith(false);
  });
});

describe('the message history', () => {
  it('says what became of each one and takes a live one back', async () => {
    mocked.messages!.mockResolvedValue(overview([
      message(),
      message({ id: 'bbbbbbbbbbbb', text: 'Call me', status: 'seen', seen_on: 'Office tablet', finished_at: 1_764_000_600 }),
      message({ id: 'cccccccccccc', text: 'Old news', status: 'expired' }),
    ]));
    mocked.cancelMessage!.mockResolvedValue({ ok: true, message: message({ status: 'canceled' }) });
    render(<MessageHistory />);
    expect(await screen.findByText(/To Sam: “The package is here”/)).toBeTruthy();
    expect(screen.getByText(/Seen on Office tablet/)).toBeTruthy();
    expect(screen.getByText(/Expired before anyone saw it/)).toBeTruthy();
    expect(screen.getAllByRole('button', { name: 'Take back' })).toHaveLength(1);
    fireEvent.click(screen.getByRole('button', { name: 'Take back' }));
    expect(await screen.findByText('Taken off every screen.')).toBeTruthy();
    expect(mocked.cancelMessage).toHaveBeenCalledWith('aaaaaaaaaaaa');
  });

  it('has a quiet empty state', async () => {
    mocked.messages!.mockResolvedValue(overview());
    render(<MessageHistory />);
    expect(await screen.findByText('No messages sent yet.')).toBeTruthy();
  });
});
