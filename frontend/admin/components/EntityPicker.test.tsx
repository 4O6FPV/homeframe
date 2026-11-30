/**
 * Groups in the entity picker open to show their members, and a member that is
 * itself a group opens in turn (backend api/ha.py `group_members`). A member
 * outside the picker's domains is shown but cannot be chosen.
 */

import { fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { EntityInfo } from '../types';

vi.mock('../api', () => ({
  api: {
    searchEntities: vi.fn(),
    listAreas: vi.fn(async () => ({ areas: [] })),
    listDomains: vi.fn(async () => ({ domains: [] })),
    listHaGroups: vi.fn(),
  },
}));

import { api } from '../api';
import { EntityListPicker, EntityPicker, _resetEntityCache } from './EntityPicker';

const mocked = api as unknown as Record<string, ReturnType<typeof vi.fn>>;

function entity(entityId: string, name: string): EntityInfo {
  return {
    entity_id: entityId, domain: entityId.split('.')[0] ?? '', name,
    area_id: null, area_name: null, device_id: null, device_name: null, device_class: null,
    unit_of_measurement: null, icon: null, entity_category: null, disabled: false, hidden: false,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  _resetEntityCache();
  mocked.searchEntities?.mockResolvedValue({
    total: 5,
    entities: [
      entity('group.upstairs', 'Upstairs'),
      entity('group.bedroom', 'Bedroom'),
      entity('light.bed_left', 'Bed left'),
      entity('light.landing', 'Landing'),
      entity('switch.fan', 'Fan'),
    ],
  });
  mocked.listHaGroups?.mockResolvedValue({
    groups: {
      'group.upstairs': ['group.bedroom', 'light.landing', 'switch.fan'],
      'group.bedroom': ['light.bed_left', 'group.upstairs'],
    },
  });
});

afterEach(() => _resetEntityCache());

async function openPicker(domains?: string[]) {
  const onChange = vi.fn();
  render(<EntityPicker value={null} onChange={onChange} domains={domains} label="Light" />);
  fireEvent.click(await screen.findByRole('button', { name: /select an entity/i }));
  return onChange;
}

describe('EntityPicker groups', () => {
  it('opens a group, and a group inside it, and picks a member', async () => {
    const onChange = await openPicker();

    fireEvent.click(await screen.findByRole('button', { name: 'Show the 3 in Upstairs' }));
    const upstairs = screen.getByRole('list', { name: 'In Upstairs' });
    expect(within(upstairs).getByText('Landing')).toBeTruthy();

    fireEvent.click(within(upstairs).getByRole('button', { name: 'Show the 1 in Bedroom' }));
    // The bedroom's way back to upstairs is not offered: it would open forever.
    const bedroom = screen.getByRole('list', { name: 'In Bedroom' });
    expect(within(bedroom).queryByText('Upstairs')).toBeNull();

    fireEvent.click(within(bedroom).getByRole('button', { name: /Bed left/ }));
    expect(onChange).toHaveBeenCalledWith('light.bed_left');
  });

  it('shows a member the picker cannot take, without letting it be chosen', async () => {
    mocked.searchEntities?.mockResolvedValue({
      total: 3,
      entities: [entity('light.upstairs', 'Upstairs lights'), entity('light.landing', 'Landing'), entity('switch.fan', 'Fan')],
    });
    mocked.listHaGroups?.mockResolvedValue({ groups: { 'light.upstairs': ['light.landing', 'switch.fan'] } });
    await openPicker(['light']);

    fireEvent.click(await screen.findByRole('button', { name: 'Show the 2 in Upstairs lights' }));
    const members = screen.getByRole('list', { name: 'In Upstairs lights' });
    expect((within(members).getByRole('button', { name: /Landing/ }) as HTMLButtonElement).disabled).toBe(false);
    expect((within(members).getByRole('button', { name: /Fan/ }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('still lists everything when the members cannot be had', async () => {
    mocked.listHaGroups?.mockRejectedValue(new Error('Home Assistant is not reachable'));
    await openPicker();
    expect(await screen.findByRole('button', { name: /Upstairs/ })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /^Show the/ })).toBeNull();
  });
});

describe('EntityListPicker', () => {
  it('shows the chosen ones by name, adds from the picker and removes from a chip', async () => {
    const onChange = vi.fn();
    render(<EntityListPicker value={['light.landing']} onChange={onChange} label="Lights" />);
    const chosen = screen.getByRole('list', { name: 'Lights' });
    expect(await within(chosen).findByText('Landing')).toBeTruthy();
    fireEvent.click(within(chosen).getByRole('button', { name: 'Remove Landing' }));
    expect(onChange).toHaveBeenLastCalledWith([]);

    fireEvent.click(await screen.findByRole('button', { name: /select an entity/i }));
    fireEvent.click(await screen.findByText('Fan'));
    expect(onChange).toHaveBeenLastCalledWith(['light.landing', 'switch.fan']);
  });
});
