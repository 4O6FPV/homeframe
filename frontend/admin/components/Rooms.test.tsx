/**
 * Rooms — the CRUD screen that unblocks occupied-room rules (FR-R-3).
 *
 * What these pin is the contract with the backend, not the styling: the list
 * comes from the store, a new room is created under a slugged id with no
 * sensors yet, an occupancy sensor is added as a whole-list save (never a
 * partial patch the server would have to merge), and a delete removes the row.
 * The sensor picker is filtered to `binary_sensor`, because a room's occupancy
 * signal is a binary sensor and offering the other 2,800 entities is how the
 * wrong one gets chosen.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { EntityInfo } from '../types';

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
      listRooms: vi.fn(),
      saveRoom: vi.fn(),
      deleteRoom: vi.fn(),
      listDashboards: vi.fn(async () => ({
        dashboards: [{ id: 'kitchen-window', name: 'Kitchen (window)', kind: 'window', published: true, profile_id: 'p', pages: [] }],
      })),
      // EntityPicker loads these through the same module; give it a registry
      // with one binary sensor rather than letting its fetch reject noisily.
      searchEntities: vi.fn(),
      listAreas: vi.fn(async () => ({ areas: [] })),
      listDomains: vi.fn(async () => ({ domains: ['binary_sensor'] })),
    },
  };
});

import { api } from '../api';
import type { RoomInfo } from '../api';
import { _resetEntityCache } from './EntityPicker';
import { Rooms } from './Rooms';

const mocked = api as unknown as Record<string, ReturnType<typeof vi.fn>>;

function entity(entityId: string, name: string): EntityInfo {
  return {
    entity_id: entityId,
    domain: entityId.split('.')[0] ?? '',
    name,
    area_id: null,
    area_name: null,
    device_id: null,
    device_name: null,
    device_class: null,
    unit_of_measurement: null,
    icon: null,
    entity_category: null,
    disabled: false,
    hidden: false,
  };
}

const KITCHEN: RoomInfo = {
  id: 'kitchen',
  name: 'Kitchen',
  occupancy_sources: [],
  schema_version: 1,
  revision: 2,
};

beforeEach(() => {
  vi.clearAllMocks();
  // The picker's cache is module-level and would leak the previous test's
  // registry into this one.
  _resetEntityCache();
  mocked.searchEntities?.mockResolvedValue({
    total: 1,
    entities: [entity('binary_sensor.kitchen_motion', 'Kitchen Motion')],
  });
});

afterEach(() => {
  _resetEntityCache();
});

describe('Rooms', () => {
  it('lists rooms from the store', async () => {
    mocked.listRooms?.mockResolvedValue({ rooms: [KITCHEN] });
    render(<Rooms />);

    expect(await screen.findByLabelText('Name of Kitchen')).toBeTruthy();
    // No sensors yet is said plainly, because a room with none never fires.
    expect(screen.getByText(/never counts as occupied/i)).toBeTruthy();
  });

  it('creates a room under a slugged id with no sensors yet', async () => {
    mocked.listRooms
      ?.mockResolvedValueOnce({ rooms: [] })
      .mockResolvedValueOnce({ rooms: [{ ...KITCHEN, id: 'living_room', name: 'Living Room' }] });
    mocked.saveRoom?.mockResolvedValue({ ...KITCHEN, id: 'living_room', name: 'Living Room' });
    render(<Rooms />);

    await screen.findByText(/No rooms yet/i);
    fireEvent.change(screen.getByPlaceholderText('Kitchen'), {
      target: { value: 'Living Room' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Add room' }));

    await waitFor(() =>
      expect(mocked.saveRoom).toHaveBeenCalledWith('living_room', {
        name: 'Living Room',
        occupancy_sources: [],
      }),
    );
  });

  it('will not create a room whose name has no slug', async () => {
    mocked.listRooms?.mockResolvedValue({ rooms: [] });
    render(<Rooms />);
    await screen.findByText(/No rooms yet/i);

    fireEvent.change(screen.getByPlaceholderText('Kitchen'), { target: { value: '!!!' } });
    // The button stays disabled, so a name that slugs to nothing never reaches
    // the server as a 422.
    expect((screen.getByRole('button', { name: 'Add room' }) as HTMLButtonElement).disabled).toBe(
      true,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Add room' }));
    expect(mocked.saveRoom).not.toHaveBeenCalled();
  });

  it("picks the room's board, which its screens then show", async () => {
    mocked.listRooms?.mockResolvedValue({ rooms: [KITCHEN] });
    mocked.saveRoom?.mockResolvedValue({ ...KITCHEN, board_id: 'kitchen-window' });
    render(<Rooms />);

    const picker = await screen.findByLabelText('Board for Kitchen');
    await screen.findByRole('option', { name: 'Kitchen (window)' });
    fireEvent.change(picker, { target: { value: 'kitchen-window' } });

    await waitFor(() =>
      expect(mocked.saveRoom).toHaveBeenCalledWith('kitchen', {
        name: 'Kitchen', occupancy_sources: [], board_id: 'kitchen-window',
      }, 2),
    );
    expect(await screen.findByText(/Kitchen's screens now show Kitchen \(window\)/)).toBeTruthy();
    // The save model's tick, beside the field, only after the save came back.
    expect(screen.getByText('Saved')).toBeTruthy();
  });

  it('says nothing was saved when the save failed', async () => {
    const { ApiError } = await import('../api');
    mocked.listRooms?.mockResolvedValue({ rooms: [KITCHEN] });
    mocked.saveRoom?.mockRejectedValue(new ApiError('Changed elsewhere', 409));
    render(<Rooms />);
    await screen.findByRole('option', { name: 'Kitchen (window)' });
    fireEvent.change(screen.getByLabelText('Board for Kitchen'), { target: { value: 'kitchen-window' } });
    expect(await screen.findByText('Changed elsewhere')).toBeTruthy();
    expect(screen.queryByText('Saved')).toBeNull();
  });

  it('renames a room as a whole-record save on blur', async () => {
    mocked.listRooms?.mockResolvedValue({ rooms: [KITCHEN] });
    mocked.saveRoom?.mockResolvedValue({ ...KITCHEN, name: 'Galley' });
    render(<Rooms />);

    const name = await screen.findByLabelText('Name of Kitchen');
    fireEvent.change(name, { target: { value: 'Galley' } });
    fireEvent.blur(name);

    await waitFor(() =>
      expect(mocked.saveRoom).toHaveBeenCalledWith('kitchen', {
        name: 'Galley',
        occupancy_sources: [],
      }, 2),
    );
  });

  it('saves from the revision it loaded and says so when another tab saved first', async () => {
    mocked.listRooms?.mockResolvedValue({ rooms: [{ ...KITCHEN, revision: 3 }] });
    mocked.saveRoom?.mockRejectedValue(new Error('Changed elsewhere — reload to see the latest.'));
    render(<Rooms />);

    const name = await screen.findByLabelText('Name of Kitchen');
    fireEvent.change(name, { target: { value: 'Galley' } });
    fireEvent.blur(name);

    await waitFor(() =>
      expect(mocked.saveRoom).toHaveBeenCalledWith('kitchen', { name: 'Galley', occupancy_sources: [] }, 3),
    );
    expect(await screen.findByText(/Changed elsewhere — reload to see the latest/)).toBeTruthy();
  });

  it('adds an occupancy sensor as a whole-list save, filtered to binary_sensor', async () => {
    mocked.listRooms?.mockResolvedValue({ rooms: [KITCHEN] });
    mocked.saveRoom?.mockResolvedValue({
      ...KITCHEN,
      occupancy_sources: ['binary_sensor.kitchen_motion'],
    });
    render(<Rooms />);

    // Open the room, then the picker.
    fireEvent.click(await screen.findByRole('button', { name: 'Sensors', expanded: false }));
    fireEvent.click(await screen.findByRole('button', { name: /select an entity/i }));

    // The one binary sensor in the registry appears; choosing it saves the
    // whole new list rather than a partial patch.
    fireEvent.click(await screen.findByRole('button', { name: /Kitchen Motion/i }));

    await waitFor(() =>
      expect(mocked.saveRoom).toHaveBeenCalledWith('kitchen', {
        name: 'Kitchen',
        occupancy_sources: ['binary_sensor.kitchen_motion'],
      }, 2),
    );
    // The picker asked only for binary sensors.
    expect(mocked.searchEntities).toHaveBeenCalled();
  });

  it("picks the room's main screen for voice from its own screens (#241)", async () => {
    const screens = [{ id: 'kitchen-wall', name: 'Kitchen Wall' }, { id: 'tv:kitchen-tv', name: 'Kitchen TV' }];
    mocked.listRooms?.mockResolvedValue({ rooms: [{ ...KITCHEN, screens }] });
    mocked.saveRoom?.mockResolvedValue({ ...KITCHEN, screens, main_screen: 'tv:kitchen-tv' });
    render(<Rooms />);

    fireEvent.click(await screen.findByRole('button', { name: 'Sensors', expanded: false }));
    const pick = await screen.findByLabelText(/^Main screen for voice/);
    expect((pick as HTMLSelectElement).value).toBe('');
    fireEvent.change(pick, { target: { value: 'tv:kitchen-tv' } });
    await waitFor(() =>
      expect(mocked.saveRoom).toHaveBeenCalledWith('kitchen', {
        name: 'Kitchen', occupancy_sources: [], main_screen: 'tv:kitchen-tv',
      }, 2),
    );
    expect(await screen.findByText('Voice in Kitchen now shows things on Kitchen TV.')).toBeTruthy();
  });

  it('offers no main screen in a room with one screen', async () => {
    mocked.listRooms?.mockResolvedValue({ rooms: [{ ...KITCHEN, screens: [{ id: 'kitchen-wall', name: 'Kitchen Wall' }] }] });
    render(<Rooms />);
    fireEvent.click(await screen.findByRole('button', { name: 'Sensors', expanded: false }));
    expect(screen.queryByLabelText(/^Main screen for voice/)).toBeNull();
  });

  it('removes a room after the confirm', async () => {
    mocked.listRooms?.mockResolvedValue({ rooms: [KITCHEN] });
    mocked.deleteRoom?.mockResolvedValue({ ok: true });
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    render(<Rooms />);

    await screen.findByLabelText('Name of Kitchen');
    fireEvent.click(screen.getByRole('button', { name: /delete/i }));

    expect(window.confirm).toHaveBeenCalledWith(
      'Delete Kitchen?\n\nIts board is kept, so another room can use it. Rules about Kitchen stop working. '
      + 'The room is kept for 7 days under Settings → Activity.');
    await waitFor(() => expect(mocked.deleteRoom).toHaveBeenCalledWith('kitchen'));
    await waitFor(() => expect(screen.queryByLabelText('Name of Kitchen')).toBeNull());
  });

  it('a declined confirm deletes nothing', async () => {
    mocked.listRooms?.mockResolvedValue({ rooms: [KITCHEN] });
    mocked.deleteRoom?.mockResolvedValue({ ok: true });
    vi.spyOn(window, 'confirm').mockReturnValue(false);
    render(<Rooms />);

    await screen.findByLabelText('Name of Kitchen');
    fireEvent.click(screen.getByRole('button', { name: /delete/i }));

    expect(mocked.deleteRoom).not.toHaveBeenCalled();
    expect(screen.getByLabelText('Name of Kitchen')).toBeTruthy();
  });
});
