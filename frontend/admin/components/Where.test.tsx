import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  where: vi.fn(),
  whereTimeline: vi.fn(),
  saveWhereSettings: vi.fn(),
  listPeople: vi.fn(),
  listRooms: vi.fn(),
  updatePerson: vi.fn(),
  searchEntities: vi.fn(),
  listAreas: vi.fn(),
  listDomains: vi.fn(),
}));
vi.mock('../api', async (original) => ({ ...(await original<typeof import('../api')>()), api: mocks }));

import { Lane, roomColour, Where } from './Where';
import type { WhereNow, WhereSettings } from '../api';

const SETTINGS: WhereSettings = {
  publish: true, transition_sources: ['binary_sensor.stairs'], face_min_score: 0.9, face_seconds: 120,
  dwell_seconds: 30, dwell_unsensed_seconds: 120, floor_dwell_seconds: 300, transition_seconds: 120,
  arrival_seconds: 60, quiet_seconds: 60, empty_seconds: 60, override_seconds: 600,
  presence_dwell_seconds: 8,
};

const NOW: WhereNow = {
  now: 10_000,
  people: [{
    id: 'person_alex', entity_id: 'person.alex', name: 'Alex', sensor: 'sensor.homeframe_alex_room',
    room: 'kitchen', room_name: 'Kitchen', confidence: 'high',
    reason: 'Watch says Kitchen, and someone is there', since: 9_400, candidate: 'kitchen',
    sources: { watch: { entity_id: 'sensor.alex_watch', state: 'Kitchen', room: 'kitchen' } },
    face: { room: 'lounge', camera: 'lounge_cam', age: 700 },
  }],
  rooms: [
    { id: 'kitchen', name: 'Kitchen', floor: '2', cameras: [], occupancy: ['binary_sensor.k'], occupied: true },
    { id: 'lounge', name: 'Lounge', floor: '2', cameras: ['lounge_cam'], occupancy: ['binary_sensor.l'], occupied: false },
  ],
  transition: { entities: ['binary_sensor.stairs'], age: null },
  publishing: true,
  settings: SETTINGS,
};

describe('where is everyone', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.where.mockResolvedValue(NOW);
    mocks.whereTimeline.mockResolvedValue({
      start: 4_000, end: 10_000,
      lanes: {
        'person_alex:room': [[4_000, 'lounge'], [9_400, 'kitchen']],
        'person_alex:watch': [[4_000, 'lounge'], [9_000, '?Attic'], [9_300, 'kitchen']],
        'room:kitchen': [[4_000, 'off'], [9_350, 'on']],
      },
    });
    mocks.listPeople.mockResolvedValue({ people: [{
      id: 'person_alex', revision: 4, entity_id: 'person.alex', name: 'Alex', ha_name: 'Alex', display_name: '',
      has_photo: false, photo_url: null, crop: { focal_x: 0.5, focal_y: 0.4, zoom: 1 }, uploaded_at: null,
      in_ha: true, where: { watch: 'sensor.alex_watch', phone: null, presence: null, sleep: null,
        sleep_states: ['in_bed', 'asleep'], bedroom: null },
    }] });
    mocks.listRooms.mockResolvedValue({ rooms: [{ id: 'kitchen', name: 'Kitchen', occupancy_sources: [] }] });
    mocks.updatePerson.mockImplementation(async (_id, patch) => ({ id: 'person_alex', name: 'Alex', ...patch }));
    mocks.saveWhereSettings.mockImplementation(async (body) => body);
    mocks.searchEntities.mockResolvedValue({ entities: [], total: 0 });
    mocks.listAreas.mockResolvedValue({ areas: [] });
    mocks.listDomains.mockResolvedValue({ domains: [] });
  });

  it('says where each person is, how sure, and why', async () => {
    render(<Where />);
    const card = await screen.findByRole('article', { name: 'Where Alex is' });
    expect(within(card).getByText('Kitchen', { selector: 'strong' })).toBeTruthy();
    expect(within(card).getByText('high')).toBeTruthy();
    expect(within(card).getByText('Watch says Kitchen, and someone is there')).toBeTruthy();
    expect(within(card).getByText('sensor.homeframe_alex_room')).toBeTruthy();
    expect(within(card).getByText(/for 10 min/)).toBeTruthy();
  });

  it('draws a lane per source, and names an area that is no room', async () => {
    render(<Where />);
    const lanes = await screen.findByRole('group', { name: "Watch" });
    expect(within(lanes).getByLabelText(/^Attic \(no room here\)/)).toBeTruthy();
    expect(screen.getByRole('group', { name: 'Decided' })).toBeTruthy();
    expect(screen.getByRole('group', { name: 'Kitchen' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '24 h' }));
    await waitFor(() => expect(mocks.whereTimeline).toHaveBeenLastCalledWith(24));
  });

  it("saves a person's devices on the person", async () => {
    render(<Where />);
    const save = await screen.findByRole('button', { name: 'Save Alex' });
    fireEvent.change(screen.getByDisplayValue('in_bed, asleep'), { target: { value: 'asleep' } });
    fireEvent.click(save);
    await waitFor(() => expect(mocks.updatePerson).toHaveBeenCalledWith('person_alex', {
      entity_id: 'person.alex',
      where: { watch: 'sensor.alex_watch', phone: null, presence: null, sleep: null,
        sleep_states: ['asleep'], bedroom: null },
    }, 4));
  });

  it('removes a stairs sensor', async () => {
    render(<Where />);
    fireEvent.click(await screen.findByRole('button', { name: 'Remove binary_sensor.stairs' }));
    await waitFor(() => expect(mocks.saveWhereSettings).toHaveBeenCalledWith({ ...SETTINGS, transition_sources: [] }));
  });

  it('says so when nobody is set up', async () => {
    mocks.where.mockResolvedValue({ ...NOW, people: [] });
    render(<Where />);
    expect(await screen.findByText(/Nobody is placed yet/)).toBeTruthy();
  });
});

describe('a lane', () => {
  it('lays each stretch out by time, from the start of the window', () => {
    render(<Lane label="Watch" points={[[0, 'a'], [50, null], [75, 'b']]} start={25} end={125}
      name={(value) => value.toUpperCase()} colour={roomColour} />);
    const stretches = within(screen.getByRole('group', { name: 'Watch' })).getAllByLabelText(/·/);
    expect(stretches.map((s) => [s.style.left, s.style.width])).toEqual([['0%', '25%'], ['50%', '50%']]);
  });

  it('colours a room the same every time, and away and unknown apart', () => {
    expect(roomColour('kitchen')).toBe(roomColour('kitchen'));
    expect(roomColour('kitchen')).not.toBe(roomColour('lounge'));
    expect(roomColour('away')).toContain('color-mix');
    expect(roomColour('?Attic')).toBe('var(--color-warn)');
  });
});
