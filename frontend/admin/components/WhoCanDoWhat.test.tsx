/**
 * Who can do what, and temporary access (#126): the matrix says the server's
 * answer in words and edits a person's rooms; an unsaved change is previewed;
 * a lock is never ticked for you and is given only after an explicit
 * confirmation that sends the server's token back; a grant can be ended; an
 * Adult tablet's unknown voices are chosen per screen.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api', () => {
  class MockApiError extends Error {
    constructor(message: string, readonly status: number, readonly detail?: unknown) {
      super(message);
    }
  }
  return {
    ApiError: MockApiError,
    api: {
      getPermissions: vi.fn(), savePermissions: vi.fn(), previewMatrix: vi.fn(),
      createGrant: vi.fn(), revokeGrant: vi.fn(),
    },
  };
});

import { api, ApiError, type MatrixCell, type MatrixRow, type PermissionsView } from '../api';
import { Permissions } from './Permissions';

const mocked = api as unknown as Record<
  'getPermissions' | 'savePermissions' | 'previewMatrix' | 'createGrant' | 'revokeGrant', ReturnType<typeof vi.fn>>;

const none: MatrixCell = { level: 'none', grants: [] };
const all: MatrixCell = { level: 'all', grants: [] };
const UNTIL = '2026-12-05T05:00:00+00:00';

function row(key: string, name: string, kind: MatrixRow['kind'], cells: Partial<MatrixRow['cells']>,
  extra: Partial<MatrixRow> = {}): MatrixRow {
  return {
    key, name, kind, profile: 'adult', ended: false,
    cells: {
      lights: all, climate: all, cameras: all, locks: all, alarm: all,
      music: { level: 'full', grants: [] }, calendar: { level: 'all', delete: true, grants: [] }, admin: none,
      ...cells,
    },
    ...extra,
  };
}

function view(config: Partial<PermissionsView['config']> = {}, grants: PermissionsView['grants'] = []): PermissionsView {
  return {
    config: {
      screens: {}, people: { person_mia: { profile: 'kid', rooms: ['bedroom'] } }, options: {}, simple_locks: false,
      guest_queue_limit: 3, guest_badges: false, revision: 1, ...config,
    },
    profiles: [
      { id: 'admin', restricted: false, never_locks: false, kinds: null, music: 'full' },
      { id: 'adult', restricted: false, never_locks: false, kinds: null, music: 'full' },
      { id: 'kid', restricted: true, never_locks: true, kinds: ['lights'], music: 'full' },
      { id: 'guest', restricted: true, never_locks: true, kinds: ['lights'], music: 'queue' },
      { id: 'simple', restricted: true, never_locks: false, kinds: null, music: 'full' },
    ],
    kinds: [{ id: 'lights', domains: ['light'], forbidden_for: [] }],
    screens: [
      { key: 'panel:hall', name: 'Hall', kind: 'panel', room: 'hall', board_id: 'hall' },
      { key: 'visitors', name: 'Visitors on your Wi-Fi', kind: 'visitors', room: null, board_id: null },
    ],
    people: [
      { id: 'person_mia', name: 'Mia', kid: true, accounts: [] },
      { id: 'person_sitter', name: 'Sitter', kid: false, accounts: ['Sitter'] },
    ],
    rooms: [{ id: 'bedroom', name: 'Bedroom' }, { id: 'hall', name: 'Hall' }],
    refusals: [],
    today: '2026-12-04',
    matrix: {
      capabilities: ['lights', 'climate', 'cameras', 'locks', 'alarm', 'music', 'calendar', 'admin'],
      rows: [
        row('person:person_mia', 'Mia', 'person', {
          lights: { level: 'some', rooms: ['bedroom'], things: [], grants: [] }, climate: none, locks: none, alarm: none,
          calendar: none,
        }, { profile: 'kid', rooms: ['bedroom'] }),
        row('person:person_sitter', 'Sitter', 'person', {
          locks: { level: 'some', things: ['lock.front_door'], grants: [{ id: 'g1', until: UNTIL }] }, alarm: none,
        }, { profile: 'guest' }),
        row('panel:hall', 'Hall', 'panel', {}),
        row('visitors', 'Visitors on your Wi-Fi', 'visitors', {}),
      ],
    },
    grants,
    grant_capabilities: ['lights', 'climate', 'cameras', 'music', 'things'],
    door_things: [
      { id: 'lock.front_door', name: 'Front door', kind: 'locks', room: 'hall' },
      { id: 'cover.garage_door', name: 'Garage door', kind: 'locks', room: '' },
    ],
  };
}

beforeEach(() => {
  mocked.getPermissions.mockResolvedValue(view());
  mocked.savePermissions.mockImplementation(async (config) => view(config));
  mocked.previewMatrix.mockImplementation(async () => view().matrix);
});

afterEach(() => {
  vi.clearAllMocks();
});

describe('Who can do what', () => {
  it('shows each cell as the server decided it, and says it in words', async () => {
    render(<Permissions />);
    const table = await screen.findByRole('table', { name: 'Who can do what' });
    const mia = within(table).getByRole('button', { name: 'Mia' }).closest('tr') as HTMLElement;
    expect(within(mia).getByText('Bedroom')).toBeTruthy();
    expect(within(mia).getByText('Mia can turn lights on and off in Bedroom.')).toBeTruthy();
    expect(within(mia).getByText('Mia can’t use the locks, doors or garage.')).toBeTruthy();
    const sitter = within(table).getByRole('button', { name: 'Sitter' }).closest('tr') as HTMLElement;
    expect(within(sitter).getByText(/^Front door · until/)).toBeTruthy();
    expect(within(sitter).getByText(/Sitter can use Front door\. Given until/)).toBeTruthy();

    fireEvent.click(within(table).getByRole('button', { name: 'Mia' }));
    const why = screen.getByRole('list', { name: 'What Mia can do' });
    expect(within(why).getByText('Mia can’t change the calendars.')).toBeTruthy();
    expect(screen.getByText(/on their own phone, and by voice/)).toBeTruthy();
    // A Kid is never offered a lock, not even for a while.
    expect(within(why).queryByRole('button', { name: /Give Mia Locks and garage/ })).toBeNull();
    expect(within(why).getByRole('button', { name: 'Give Mia Heating and cooling for a while' })).toBeTruthy();
  });

  it('edits a person’s own rooms, previews it, and saves it', async () => {
    render(<Permissions />);
    const table = await screen.findByRole('table', { name: 'Who can do what' });
    fireEvent.click(within(table).getByRole('button', { name: 'Mia' }));
    const rooms = screen.getByRole('group', { name: 'Mia’s own rooms' });
    expect((within(rooms).getByRole('checkbox', { name: 'Bedroom' }) as HTMLInputElement).checked).toBe(true);
    fireEvent.click(within(rooms).getByRole('checkbox', { name: 'Hall' }));
    await waitFor(() => expect(mocked.previewMatrix).toHaveBeenCalled());
    expect(mocked.previewMatrix.mock.lastCall?.[0].people.person_mia.rooms).toEqual(['bedroom', 'hall']);
    expect(await screen.findByText(/Showing your unsaved changes/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocked.savePermissions).toHaveBeenCalledOnce());
    expect(mocked.savePermissions.mock.lastCall?.[0].people.person_mia).toEqual({ profile: 'kid', rooms: ['bedroom', 'hall'] });
  });

  it('adds an override for one person, shows it as one, and clears it (#150)', async () => {
    const base = view({ overrides: { person_mia: { climate: 'allow' } } });
    const withOverrides: PermissionsView = {
      ...base,
      override_capabilities: ['lights', 'switches', 'fans', 'covers', 'climate', 'media', 'lists', 'calendars', 'vacuums', 'cameras', 'music'],
      matrix: {
        ...base.matrix!,
        rows: base.matrix!.rows.map((r) => (r.key === 'person:person_mia'
          ? { ...r, overrides: { climate: 'allow' as const }, cells: { ...r.cells, climate: { ...all, override: 'allow' as const } } }
          : r)),
      },
    };
    mocked.getPermissions.mockResolvedValue(withOverrides);
    render(<Permissions />);
    const table = await screen.findByRole('table', { name: 'Who can do what' });
    const mia = within(table).getByRole('button', { name: 'Mia' }).closest('tr') as HTMLElement;
    // The cell an override decides says so, and the row is marked.
    expect(within(mia).getByText('Override: allowed')).toBeTruthy();
    expect(within(mia).getByText('Has overrides')).toBeTruthy();
    expect(within(mia).getByText(/Mia can change the heating and cooling in every room\. An override for this person decides this\./)).toBeTruthy();
    const hall = within(table).getByRole('button', { name: 'Hall' }).closest('tr') as HTMLElement;
    expect(within(hall).queryByText('Has overrides')).toBeNull();

    fireEvent.click(within(table).getByRole('button', { name: 'Mia' }));
    const group = screen.getByRole('group', { name: 'Overrides for Mia' });
    const list = within(group).getByRole('list', { name: 'Mia’s overrides' });
    expect(within(list).getByText('Always allowed: change the heating and cooling')).toBeTruthy();
    // No lock, alarm, scene or particular thing is offered.
    const what = within(group).getByRole('combobox', { name: 'What to override for Mia' }) as HTMLSelectElement;
    expect([...what.options].map((o) => o.value)).toEqual(withOverrides.override_capabilities);
    // Deny is what the form starts on.
    expect((within(group).getByRole('combobox', { name: 'Rule for Mia' }) as HTMLSelectElement).value).toBe('deny');
    fireEvent.change(what, { target: { value: 'cameras' } });
    fireEvent.click(within(group).getByRole('button', { name: 'Add an override for Mia' }));
    expect(within(list).getByText('Never allowed: see the cameras')).toBeTruthy();
    await waitFor(() => expect(mocked.previewMatrix).toHaveBeenCalled());
    expect(mocked.previewMatrix.mock.lastCall?.[0].overrides).toEqual({ person_mia: { climate: 'allow', cameras: 'deny' } });

    fireEvent.click(within(group).getByRole('button', { name: 'Clear Mia’s override: change the heating and cooling' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocked.savePermissions).toHaveBeenCalledOnce());
    expect(mocked.savePermissions.mock.lastCall?.[0].overrides).toEqual({ person_mia: { cameras: 'deny' } });
  });

  it('offers no overrides on a server that has none, nor for a screen', async () => {
    const first = render(<Permissions />);
    let table = await screen.findByRole('table', { name: 'Who can do what' });
    fireEvent.click(within(table).getByRole('button', { name: 'Mia' }));
    expect(screen.queryByRole('group', { name: 'Overrides for Mia' })).toBeNull();
    first.unmount();

    mocked.getPermissions.mockResolvedValue({ ...view(), override_capabilities: ['lights', 'cameras'] });
    render(<Permissions />);
    table = await screen.findByRole('table', { name: 'Who can do what' });
    fireEvent.click(within(table).getByRole('button', { name: 'Hall' }));
    expect(screen.getByRole('list', { name: 'What Hall can do' })).toBeTruthy();
    expect(screen.queryByRole('group', { name: /^Overrides for/ })).toBeNull();
    fireEvent.click(within(table).getByRole('button', { name: 'Mia' }));
    expect(within(screen.getByRole('group', { name: 'Overrides for Mia' })).getByText('No overrides. Mia goes by their profile.')).toBeTruthy();
  });

  it('gives a lock only after an explicit confirmation, with the server’s token', async () => {
    mocked.createGrant
      .mockRejectedValueOnce(new (ApiError as unknown as new (m: string, s: number, d: unknown) => Error)('confirm', 428, {
        detail: { code: 'confirm', message: 'Confirm', confirm: 'tok123', things: [{ id: 'lock.front_door', name: 'Front door' }] },
      }))
      .mockResolvedValueOnce({ ...view(), grant: {} });
    render(<Permissions />);
    const section = (await screen.findByRole('heading', { name: 'Temporary access' })).closest('section') as HTMLElement;
    fireEvent.change(within(section).getByRole('combobox', { name: 'To' }), { target: { value: 'person:person_sitter' } });
    fireEvent.change(within(section).getByRole('combobox', { name: 'What' }), { target: { value: 'things' } });
    const door = within(section).getByRole('checkbox', { name: 'Front door' }) as HTMLInputElement;
    expect(door.checked).toBe(false);
    expect((within(section).getByRole('checkbox', { name: 'Garage door' }) as HTMLInputElement).checked).toBe(false);
    fireEvent.click(door);
    fireEvent.click(within(section).getByRole('button', { name: 'Give' }));
    await waitFor(() => expect(mocked.createGrant).toHaveBeenCalledOnce());
    expect(mocked.createGrant.mock.lastCall?.[0]).toMatchObject({
      to: 'person:person_sitter', capability: 'things', entities: ['lock.front_door'],
    });
    expect(mocked.createGrant.mock.lastCall?.[0].confirm).toBeUndefined();
    expect(await within(section).findByText(/Sitter will be able to use Front door until/)).toBeTruthy();
    fireEvent.click(within(section).getByRole('button', { name: 'Yes, give this access' }));
    await waitFor(() => expect(mocked.createGrant).toHaveBeenCalledTimes(2));
    expect(mocked.createGrant.mock.lastCall?.[0]).toMatchObject({ confirm: 'tok123', entities: ['lock.front_door'] });
  });

  it('lists what is given and ends it on request', async () => {
    const until = new Date(Date.now() + 3_600_000).toISOString();
    mocked.getPermissions.mockResolvedValue(view({}, [{
      id: 'g1', to: 'person:person_sitter', capability: 'things', rooms: [], entities: ['lock.front_door'], until,
      sensitive: true, note: 'Sitter', created_at: null, created_by: null, revoked_at: null, revoked_by: null,
    }]));
    mocked.revokeGrant.mockResolvedValue({ ...view(), grant: {} });
    render(<Permissions />);
    const live = await screen.findByRole('list', { name: 'Given now' });
    expect(within(live).getByText(/Sitter can use Front door until/)).toBeTruthy();
    expect(within(live).getByText('A lock, the alarm or a garage door')).toBeTruthy();
    fireEvent.click(within(live).getByRole('button', { name: 'End Sitter’s permission to use Front door now' }));
    await waitFor(() => expect(mocked.revokeGrant).toHaveBeenCalledWith('g1'));
  });

  it('holds an Adult tablet’s unknown voices to a cautious profile, and says it needs voice ID', async () => {
    render(<Permissions />);
    const select = await screen.findByRole('combobox', { name: 'Unknown voices on Hall' });
    fireEvent.change(select, { target: { value: 'guest' } });
    expect(screen.getByText(/Needs the house’s voice ID/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocked.savePermissions).toHaveBeenCalledOnce());
    expect(mocked.savePermissions.mock.lastCall?.[0].screens['panel:hall']).toEqual({ profile: 'adult', unknown_voice: 'guest' });
  });
});
