/**
 * Groups — the answer is already on the screen.
 *
 * What these pin: HA's areas are offered as a separate "Suggested" section and
 * accepting sends the chosen ids (one, or all) to `POST /api/groups/suggested`;
 * a group is created by hand under a slugged id with no members; a rename is a
 * whole-record save. Styling is not pinned.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api', () => {
  class MockApiError extends Error {
    constructor(
      message: string,
      readonly status: number,
      readonly detail?: unknown,
    ) {
      super(message);
    }
  }
  return {
    ApiError: MockApiError,
    api: {
      listGroups: vi.fn(),
      suggestedGroups: vi.fn(),
      acceptGroups: vi.fn(),
      saveGroup: vi.fn(),
      patchGroup: vi.fn(),
      deleteGroup: vi.fn(),
      searchEntities: vi.fn(async () => ({ total: 0, entities: [] })),
      listAreas: vi.fn(async () => ({ areas: [] })),
      listDomains: vi.fn(async () => ({ domains: [] })),
    },
  };
});

import { api } from '../api';
import type { GroupInfo } from '../api';
import { Groups } from './Groups';

const mocked = api as unknown as Record<string, ReturnType<typeof vi.fn>>;

const kitchen: GroupInfo = {
  id: 'kitchen_lights',
  name: 'Kitchen lights',
  members: ['light.kitchen_ceiling', 'light.kitchen_island'],
  domain: 'light',
  icon: null,
  source: 'area',
  area_id: 'kitchen',
  entity_ids: ['light.kitchen_ceiling', 'light.kitchen_island'],
  member_count: 2,
  resolved_domain: 'light',
};

/** A suggestion is the bare model — no `member_count`, no `resolved_domain`. */
const offered = {
  id: 'porch_lights',
  name: 'Porch lights',
  members: ['light.porch'],
  domain: 'light',
  icon: null,
  source: 'area',
  area_id: 'porch',
} as unknown as GroupInfo;

afterEach(() => {
  vi.restoreAllMocks();
  for (const fn of Object.values(mocked)) fn.mockReset();
});

describe('Groups', () => {
  it('lists groups with their domain, count and members, and suggestions apart', async () => {
    mocked.listGroups?.mockResolvedValue({ groups: [kitchen] });
    mocked.suggestedGroups?.mockResolvedValue({ synced: true, suggestions: [offered] });
    render(<Groups />);
    expect(await screen.findByLabelText('Name of Kitchen lights')).toBeTruthy();
    expect(screen.getByText('2 entities')).toBeTruthy();
    expect(screen.getByText('light.kitchen_island')).toBeTruthy();
    const suggested = screen.getByRole('region', { name: 'Suggested from Home Assistant' });
    expect(within(suggested).getByText('Porch lights')).toBeTruthy();
  });

  it('accepts one suggestion by id, or all of them', async () => {
    mocked.listGroups?.mockResolvedValue({ groups: [] });
    mocked.suggestedGroups?.mockResolvedValue({ synced: true, suggestions: [offered, { ...offered, id: 'hall', name: 'Hall' }] });
    mocked.acceptGroups?.mockResolvedValue({ created: [kitchen] });
    render(<Groups />);
    const suggested = await screen.findByRole('region', { name: 'Suggested from Home Assistant' });

    fireEvent.click(within(suggested).getAllByRole('button', { name: 'Accept' })[0] as HTMLElement);
    await waitFor(() => expect(mocked.acceptGroups).toHaveBeenCalledWith(['porch_lights']));
    // Every accept button is disabled until that accept and its refresh are
    // done: a click before then lands on a disabled button and sends nothing.
    const createAll = within(suggested).getByRole('button', { name: 'Create them' }) as HTMLButtonElement;
    await waitFor(() => expect(createAll.disabled).toBe(false));

    fireEvent.click(createAll);
    await waitFor(() => expect(mocked.acceptGroups).toHaveBeenLastCalledWith(['porch_lights', 'hall']));
  });

  it('creates a group by hand under a slugged id with no members', async () => {
    mocked.listGroups?.mockResolvedValue({ groups: [] });
    mocked.suggestedGroups?.mockResolvedValue({ synced: true, suggestions: [] });
    mocked.saveGroup?.mockResolvedValue({ ...kitchen, id: 'porch_lights', name: 'Porch lights', members: [] });
    render(<Groups />);
    await screen.findByText(/No groups yet/);
    fireEvent.change(screen.getByLabelText('New group'), { target: { value: 'Porch lights' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create' }));
    await waitFor(() =>
      expect(mocked.saveGroup).toHaveBeenCalledWith('porch_lights', { name: 'Porch lights', members: [] }),
    );
  });

  it('renames on blur, changing only the name', async () => {
    mocked.listGroups?.mockResolvedValue({ groups: [kitchen] });
    mocked.suggestedGroups?.mockResolvedValue({ synced: true, suggestions: [] });
    mocked.patchGroup?.mockResolvedValue({ ...kitchen, name: 'Kitchen' });
    render(<Groups />);
    const name = await screen.findByLabelText('Name of Kitchen lights');
    fireEvent.change(name, { target: { value: 'Kitchen' } });
    fireEvent.blur(name);
    // A PATCH of the name alone: a whole-record save would reset the domain and icon.
    await waitFor(() => expect(mocked.patchGroup).toHaveBeenCalledWith('kitchen_lights', { name: 'Kitchen' }));
  });
});
