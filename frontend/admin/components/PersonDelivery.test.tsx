/**
 * People → the person → where messages go and their phone notifications
 * (PersonDelivery.tsx; backend api/people.py, messages/push.py).
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api', () => {
  class MockApiError extends Error {
    constructor(message: string, readonly status: number) { super(message); }
  }
  return { ApiError: MockApiError, api: { updatePerson: vi.fn(), personPush: vi.fn() } };
});

import { api } from '../api';
import type { PersonInfo } from '../api';
import { PersonDelivery } from './PersonDelivery';
// The admin's words (registered by the shell, as in the app).
import './Shell';

const mocked = api as unknown as Record<string, ReturnType<typeof vi.fn>>;

const sam = (over: Partial<PersonInfo> = {}): PersonInfo => ({
  id: 'person_sam', revision: 2, entity_id: 'person.sam', name: 'Sam', ha_name: 'Sam', display_name: '',
  has_photo: false, photo_url: null, crop: { focal_x: 0.5, focal_y: 0.5, zoom: 1 }, uploaded_at: null, in_ha: true,
  deliver: 'auto', push: { ha_notify: null, ntfy_url: null, ntfy_topic: null }, ...over,
});

beforeEach(() => vi.clearAllMocks());

describe('where messages to a person go', () => {
  it('saves their default', async () => {
    const onSaved = vi.fn();
    const onStatus = vi.fn();
    mocked.updatePerson!.mockResolvedValue(sam({ deliver: 'phone', revision: 3 }));
    render(<PersonDelivery person={sam()} onSaved={onSaved} onStatus={onStatus} />);
    fireEvent.change(screen.getByLabelText('Messages go to'), { target: { value: 'phone' } });
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(mocked.updatePerson).toHaveBeenCalledWith('person_sam', { deliver: 'phone', entity_id: 'person.sam' }, 2);
    expect(onStatus).toHaveBeenCalledWith({ tone: 'ok', message: expect.stringMatching(/goes to their phone/) });
  });

  it('suggests their Home Assistant app and saves it, and keeps an ntfy token write-only', async () => {
    mocked.personPush!.mockResolvedValue({
      services: ['notify.mobile_app_pixel_8', 'notify.mobile_app_tablet'], suggested: 'notify.mobile_app_pixel_8', ntfy_token_set: false,
    });
    mocked.updatePerson!.mockImplementation(async (_id: string, patch: Record<string, unknown>) => sam({ push: patch.push as PersonInfo['push'] }));
    const onSaved = vi.fn();
    render(<PersonDelivery person={sam()} onSaved={onSaved} onStatus={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Phone notifications' }));
    expect(await screen.findByText(/notify\.mobile_app_pixel_8 looks like theirs/)).toBeTruthy();
    expect(mocked.personPush).toHaveBeenCalledWith('person_sam', 'person.sam');
    fireEvent.change(screen.getByLabelText(/Home Assistant app/), { target: { value: 'notify.mobile_app_pixel_8' } });
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(mocked.updatePerson).toHaveBeenLastCalledWith('person_sam', {
      push: { ha_notify: 'notify.mobile_app_pixel_8', ntfy_url: null, ntfy_topic: null }, entity_id: 'person.sam',
    }, 2);

    const token = screen.getByLabelText(/ntfy access token/) as HTMLInputElement;
    expect(token.type).toBe('password');
    fireEvent.change(token, { target: { value: 'tk_abc' } });
    fireEvent.blur(token);
    await waitFor(() => expect(mocked.updatePerson).toHaveBeenLastCalledWith('person_sam', { ntfy_token: 'tk_abc', entity_id: 'person.sam' }, 2));
    await waitFor(() => expect(token.value).toBe(''));
    expect(await screen.findByRole('button', { name: 'Forget the token' })).toBeTruthy();
  });

  it('refuses a topic with spaces before saving', async () => {
    mocked.personPush!.mockResolvedValue({ services: [], suggested: null, ntfy_token_set: false });
    render(<PersonDelivery person={sam()} onSaved={vi.fn()} onStatus={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Phone notifications' }));
    const topic = await screen.findByLabelText(/ntfy topic/);
    fireEvent.change(topic, { target: { value: 'has space' } });
    fireEvent.blur(topic);
    expect(screen.getByText('Letters, digits, - and _ only')).toBeTruthy();
    expect(mocked.updatePerson).not.toHaveBeenCalled();
  });
  it('chooses when a message goes to the phone, keeping the services as they are', async () => {
    mocked.personPush!.mockResolvedValue({ services: ['notify.mobile_app_pixel_8'], suggested: null, ntfy_token_set: false });
    const push = { ha_notify: 'notify.mobile_app_pixel_8', ntfy_url: null, ntfy_topic: null, when: 'always' as const };
    mocked.updatePerson!.mockImplementation(async (_id: string, patch: Record<string, unknown>) => sam({ push: patch.push as PersonInfo['push'], revision: 3 }));
    const onSaved = vi.fn();
    const onStatus = vi.fn();
    render(<PersonDelivery person={sam({ push })} onSaved={onSaved} onStatus={onStatus} />);
    const when = await screen.findByLabelText(/Send to the phone/) as HTMLSelectElement;
    expect(when.value).toBe('always');
    expect([...when.options].map((option) => option.textContent)).toEqual(['Always', 'Only when away (default)', 'Only for urgent']);
    fireEvent.change(when, { target: { value: 'away' } });
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(mocked.updatePerson).toHaveBeenLastCalledWith('person_sam', { push: { ...push, when: 'away' }, entity_id: 'person.sam' }, 2);
    expect(onStatus).toHaveBeenLastCalledWith({ tone: 'ok', message: expect.stringMatching(/only while they’re away/) });
    fireEvent.change(when, { target: { value: 'urgent' } });
    await waitFor(() => expect(mocked.updatePerson).toHaveBeenLastCalledWith('person_sam', { push: { ...push, when: 'urgent' }, entity_id: 'person.sam' }, 2));
  });

  it('shows only when away when the record does not say', async () => {
    mocked.personPush!.mockResolvedValue({ services: [], suggested: null, ntfy_token_set: false });
    render(<PersonDelivery person={sam()} onSaved={vi.fn()} onStatus={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Phone notifications' }));
    expect((await screen.findByLabelText(/Send to the phone/) as HTMLSelectElement).value).toBe('away');
  });
});
