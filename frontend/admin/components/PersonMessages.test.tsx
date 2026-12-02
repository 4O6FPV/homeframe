/**
 * Household → Send a message and Settings → Activity → Messages
 * (PersonMessages.tsx; backend api/messages.py, docs/MESSAGES.md).
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api', () => {
  class MockApiError extends Error {
    constructor(message: string, readonly status: number) { super(message); }
  }
  return {
    ApiError: MockApiError,
    api: { messages: vi.fn(), sendMessage: vi.fn(), cancelMessage: vi.fn(), saveMessageSettings: vi.fn() },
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

const overview = (messages: SentMessage[] = []) => ({
  messages,
  people: [{ entity_id: 'person.sam', name: 'Sam' }],
  rooms: [{ id: 'kitchen', name: 'Kitchen' }],
  settings: { privacy: 'away' as const },
});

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
