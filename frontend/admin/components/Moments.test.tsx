/** Settings → On its own (Moments.tsx; backend api/moments.py, docs/MOMENTS.md). */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api', () => {
  class MockApiError extends Error {
    constructor(message: string, readonly status: number) { super(message); }
  }
  return {
    ApiError: MockApiError,
    api: { moments: vi.fn(), saveMoments: vi.fn(), takeDoorbellBack: vi.fn(), takeLightsBack: vi.fn(), saveWifi: vi.fn() },
  };
});

import { api } from '../api';
import type { MomentsOverview } from '../api';
import { Moments } from './Moments';

const mocked = api as unknown as Record<string, ReturnType<typeof vi.fn>>;

const overview = (over: Partial<MomentsOverview> = {}): MomentsOverview => ({
  settings: {
    doorbell: true, doorbell_entities: [], doorbell_cameras: {}, doorbell_phones: true,
    dinner: true, dinner_text: "Dinner's ready.", guest_lights: false, guest_wifi: true,
    morning_wake: true, morning_wake_next: true, morning_kitchen: true, kitchen_room: '', morning_lights: false,
    morning_lights_off: 'end', morning_lights_off_minutes: 10, morning_lights_off_no_sensor: false,
  },
  doorbells: [{ entity_id: 'event.front_door_doorbell', name: 'Front Door Doorbell', area: 'hall',
    camera: 'front_door', says: 'Someone is at the front door' }],
  doorbell_left_to_house: false,
  lights_left_to_house: [],
  wifi: null,
  rooms: [{ id: 'hall', name: 'Hall' }, { id: 'kitchen', name: 'Kitchen' }],
  kitchen: 'kitchen',
  cameras: ['front_door', 'garden'],
  ...over,
});

beforeEach(() => vi.clearAllMocks());

describe('What Homeframe does on its own', () => {
  it('shows each moment and saves what was changed', async () => {
    mocked.moments!.mockResolvedValue(overview());
    mocked.saveMoments!.mockImplementation(async (settings) => overview({ settings }));
    render(<Moments />);
    expect(await screen.findByText(/Front Door Doorbell · Someone is at the front door/)).toBeTruthy();
    expect(screen.getByRole('option', { name: 'The one found: front_door' })).toBeTruthy();
    expect(screen.getByRole('option', { name: 'Found on its own: Kitchen' })).toBeTruthy();
    fireEvent.click(screen.getByRole('checkbox', { name: /turn on the lights of each room you walk into/ }));
    // Turning the lights on shows when they go back off: at the morning's end unless changed.
    expect((screen.getByLabelText(/^Turn those lights back off/) as HTMLSelectElement).value).toBe('end');
    fireEvent.change(screen.getByLabelText(/^Turn those lights back off/), { target: { value: 'left' } });
    fireEvent.change(screen.getByLabelText('Minutes the room has to be empty first'), { target: { value: '5' } });
    fireEvent.click(screen.getByRole('checkbox', { name: /wake the first screen you pass instead/ }));
    fireEvent.change(screen.getByLabelText('Its camera'), { target: { value: 'garden' } });
    fireEvent.change(screen.getByLabelText('What it says'), { target: { value: 'Supper!' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocked.saveMoments).toHaveBeenCalled());
    const sent = mocked.saveMoments!.mock.calls[0]![0];
    expect(sent.morning_lights).toBe(true);
    expect(sent.morning_lights_off).toBe('left');
    expect(sent.morning_lights_off_minutes).toBe(5);
    expect(sent.morning_wake_next).toBe(false);
    expect(sent.doorbell_cameras).toEqual({ 'event.front_door_doorbell': 'garden' });
    expect(sent.dinner_text).toBe('Supper!');
    expect(await screen.findByText('Saved.')).toBeTruthy();
  });

  it('says what it left to Home Assistant, why, and takes it back', async () => {
    mocked.moments!.mockResolvedValue(overview({
      doorbell_left_to_house: true, lights_left_to_house: [{ room: 'hall', name: 'Hall' }],
    }));
    mocked.takeDoorbellBack!.mockResolvedValue(overview({ lights_left_to_house: [{ room: 'hall', name: 'Hall' }] }));
    mocked.takeLightsBack!.mockResolvedValue(overview());
    render(<Moments />);
    expect(await screen.findByText(/already puts the doorbell on the screens/)).toBeTruthy();
    expect(screen.getByText(/already look after the lights in Hall/)).toBeTruthy();
    const [doorbell, lights] = screen.getAllByRole('button', { name: 'Take it back' });
    fireEvent.click(doorbell!);
    expect(await screen.findByText('Homeframe rings the doorbell again.')).toBeTruthy();
    expect(screen.queryByText(/already puts the doorbell on the screens/)).toBeNull();
    fireEvent.click(lights!);
    await waitFor(() => expect(mocked.takeLightsBack).toHaveBeenCalledWith('hall'));
  });

  it('keeps the Wi-Fi password write-only', async () => {
    mocked.moments!.mockResolvedValue(overview({ wifi: { ssid: 'Guest', security: 'WPA', has_password: true } }));
    mocked.saveWifi!.mockResolvedValue(overview({ wifi: { ssid: 'Guests', security: 'WPA', has_password: true } }));
    render(<Moments />);
    const name = await screen.findByLabelText('Network name');
    expect((name as HTMLInputElement).value).toBe('Guest');
    expect((screen.getByLabelText(/^Password/) as HTMLInputElement).value).toBe('');
    expect(screen.getByText(/A password is kept/)).toBeTruthy();
    fireEvent.change(name, { target: { value: 'Guests' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save the Wi-Fi' }));
    // No password typed: the kept one stays (none is sent).
    await waitFor(() => expect(mocked.saveWifi).toHaveBeenCalledWith({ ssid: 'Guests', security: 'WPA' }));
  });
});
