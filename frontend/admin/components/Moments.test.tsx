/** Settings → On its own (Moments.tsx; backend api/moments.py, docs/MOMENTS.md). */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api', () => {
  class MockApiError extends Error {
    constructor(message: string, readonly status: number) { super(message); }
  }
  return {
    ApiError: MockApiError,
    api: { moments: vi.fn(), saveMoments: vi.fn(), takeDoorbellBack: vi.fn(), takeLightsBack: vi.fn(), saveWifi: vi.fn(), testDoorbell: vi.fn(), testDoorbellSpeaker: vi.fn() },
  };
});

import { api } from '../api';
import type { MomentsOverview } from '../api';
import { Moments } from './Moments';

const mocked = api as unknown as Record<string, ReturnType<typeof vi.fn>>;

const overview = (over: Partial<MomentsOverview> = {}): MomentsOverview => ({
  settings: {
    doorbell: true, doorbell_entities: [], doorbell_cameras: {}, doorbell_phones: true,
    doorbell_speakers: {}, doorbell_replies: ['Be right there', 'Leave it at the door', 'No thanks'],
    dinner: true, dinner_text: "Dinner's ready.", guest_lights: false, guest_wifi: true,
    morning_wake: true, morning_wake_next: true, morning_trip_minutes: 15, morning_kitchen: true, kitchen_room: '', morning_lights: false,
    morning_lights_off: 'end', morning_lights_off_minutes: 10, morning_lights_off_no_sensor: false,
  },
  doorbells: [{ entity_id: 'event.front_door_doorbell', name: 'Front Door Doorbell', area: 'hall',
    camera: 'front_door', says: 'Someone is at the front door' }],
  doorbell_left_to_house: false,
  lights_left_to_house: [],
  lights_tending: [],
  wifi: null,
  rooms: [{ id: 'hall', name: 'Hall' }, { id: 'kitchen', name: 'Kitchen' }],
  screens: [{ id: 'kitchen-wall', name: 'Kitchen wall' }, { id: 'hall-tab', name: 'Hall tab' }],
  kitchen: 'kitchen',
  cameras: ['front_door', 'garden'],
  speakers: [{ entity_id: 'assist_satellite.porch', name: 'Porch satellite' }, { entity_id: 'media_player.porch', name: 'Porch speaker' }],
  tts: false,
  ...over,
});

beforeEach(() => vi.clearAllMocks());

describe('What Homeframe does on its own', () => {
  it('tries the doorbell on one screen, silently, and says how many rang', async () => {
    mocked.moments!.mockResolvedValue(overview());
    mocked.testDoorbell!.mockResolvedValue({ rang: 1, screens: ['Kitchen wall'], camera: null, place: 'the door' });
    render(<Moments />);
    await screen.findByText(/Front Door Doorbell/);
    fireEvent.change(screen.getByLabelText(/^Try the doorbell/), { target: { value: 'kitchen-wall' } });
    fireEvent.click(screen.getByRole('checkbox', { name: /Silent/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Try it' }));
    await waitFor(() => expect(mocked.testDoorbell).toHaveBeenCalledWith({ silent: true, tvs: false, screen: 'kitchen-wall' }));
    expect(await screen.findByText('Ringing 1 screen.')).toBeTruthy();
    mocked.testDoorbell!.mockResolvedValue({ rang: 0, screens: [], camera: null, place: 'the door' });
    fireEvent.change(screen.getByLabelText(/^Try the doorbell/), { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Try it' }));
    expect(await screen.findByText(/Nothing rang/)).toBeTruthy();
    expect(mocked.testDoorbell).toHaveBeenLastCalledWith({ silent: true, tvs: false });
  });

  it('says why nothing rang and offers to ring it anyway in quiet hours', async () => {
    mocked.moments!.mockResolvedValue(overview());
    mocked.testDoorbell!.mockResolvedValue({
      rang: 0, screens: [], camera: null, place: 'the door',
      skipped: [{ screen: 'kitchen-wall', name: 'Kitchen wall', why: 'quiet' }],
    });
    render(<Moments />);
    await screen.findByText(/Front Door Doorbell/);
    fireEvent.change(screen.getByLabelText(/^Try the doorbell/), { target: { value: 'kitchen-wall' } });
    fireEvent.click(screen.getByRole('button', { name: 'Try it' }));
    expect(await screen.findByText('Nothing rang: Kitchen wall is in quiet hours.')).toBeTruthy();
    mocked.testDoorbell!.mockResolvedValue({ rang: 1, screens: ['Kitchen wall'], camera: null, place: 'the door', skipped: [] });
    fireEvent.click(screen.getByRole('button', { name: 'Ring it anyway' }));
    await waitFor(() => expect(mocked.testDoorbell).toHaveBeenLastCalledWith({ silent: false, tvs: false, screen: 'kitchen-wall', anyway: true }));
    expect(await screen.findByText('Ringing 1 screen.')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Ring it anyway' })).toBeNull();
  });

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
    fireEvent.change(screen.getByLabelText(/^Minutes out of the bedroom that still count as a trip/), { target: { value: '90' } });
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
    expect(sent.morning_trip_minutes).toBe(60); // held to the hour at most
    expect(sent.doorbell_cameras).toEqual({ 'event.front_door_doorbell': 'garden' });
    expect(sent.dinner_text).toBe('Supper!');
    expect(await screen.findByText('Saved.')).toBeTruthy();
  });

  it('sets the speaker at the door, and then its quick replies', async () => {
    mocked.moments!.mockResolvedValue(overview());
    mocked.saveMoments!.mockImplementation(async (settings) => overview({ settings }));
    render(<Moments />);
    const speaker = await screen.findByLabelText(/^Speaker at the door/) as HTMLSelectElement;
    // None as it comes: no quick replies to edit, and nothing changes on the ring.
    expect(speaker.value).toBe('');
    expect(screen.queryByLabelText('Reply 1')).toBeNull();
    fireEvent.change(speaker, { target: { value: 'media_player.porch' } });
    // A media player needs Home Assistant's text-to-speech, and this house has none.
    expect(screen.getByText(/Home Assistant has none yet/)).toBeTruthy();
    fireEvent.change(speaker, { target: { value: 'assist_satellite.porch' } });
    expect(screen.queryByText(/Home Assistant has none yet/)).toBeNull();
    expect((screen.getByLabelText('Reply 1') as HTMLInputElement).value).toBe('Be right there');
    // Reorder, remove, change, add.
    fireEvent.click(screen.getByRole('button', { name: 'Move reply 3 up' }));
    fireEvent.click(screen.getByRole('button', { name: 'Remove reply 1' }));
    fireEvent.change(screen.getByLabelText('Reply 2'), { target: { value: 'Leave it by the gate' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add a reply' }));
    fireEvent.change(screen.getByLabelText('Reply 3'), { target: { value: 'One minute' } });
    expect((screen.getByRole('button', { name: 'Move reply 1 up' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocked.saveMoments).toHaveBeenCalled());
    const sent = mocked.saveMoments!.mock.calls[0]![0];
    expect(sent.doorbell_speakers).toEqual({ 'event.front_door_doorbell': 'assist_satellite.porch' });
    expect(sent.doorbell_replies).toEqual(['No thanks', 'Leave it by the gate', 'One minute']);
    // Back to none: the setting goes, the feature is off.
    fireEvent.change(screen.getByLabelText(/^Speaker at the door/), { target: { value: '' } });
    expect(screen.queryByLabelText('Reply 1')).toBeNull();
  });

  it('chooses the voice for a media player at the door, the first one unless chosen', async () => {
    const voices = [{ entity_id: 'tts.cloud', name: 'Cloud' }, { entity_id: 'tts.piper', name: 'Piper' }];
    mocked.moments!.mockResolvedValue(overview({ tts: true, tts_entities: voices }));
    mocked.saveMoments!.mockImplementation(async (settings) => overview({ settings, tts: true, tts_entities: voices }));
    render(<Moments />);
    const speaker = await screen.findByLabelText(/^Speaker at the door/) as HTMLSelectElement;
    // No speaker, or a voice satellite (it speaks with its own): no voice to choose.
    expect(screen.queryByLabelText(/^Voice/)).toBeNull();
    fireEvent.change(speaker, { target: { value: 'assist_satellite.porch' } });
    expect(screen.queryByLabelText(/^Voice/)).toBeNull();
    fireEvent.change(speaker, { target: { value: 'media_player.porch' } });
    const voice = screen.getByLabelText(/^Voice/) as HTMLSelectElement;
    expect(voice.value).toBe('');
    expect(voice.options[0]!.textContent).toBe('Default: Cloud');
    fireEvent.change(voice, { target: { value: 'tts.piper' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocked.saveMoments).toHaveBeenCalled());
    expect(mocked.saveMoments!.mock.calls[0]![0].doorbell_tts).toEqual({ 'event.front_door_doorbell': 'tts.piper' });
    // Back to the default: the choice goes.
    fireEvent.change(screen.getByLabelText(/^Voice/), { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocked.saveMoments).toHaveBeenCalledTimes(2));
    expect(mocked.saveMoments!.mock.calls[1]![0].doorbell_tts).toEqual({});
  });

  it('tries the speaker chosen in the form, saved or not, and says what happened', async () => {
    const voices = [{ entity_id: 'tts.cloud', name: 'Cloud' }, { entity_id: 'tts.piper', name: 'Piper' }];
    mocked.moments!.mockResolvedValue(overview({ tts: true, tts_entities: voices }));
    mocked.testDoorbellSpeaker!.mockResolvedValue({ ok: true, code: null, said: 'This is a test from Homeframe.' });
    render(<Moments />);
    const speaker = await screen.findByLabelText(/^Speaker at the door/) as HTMLSelectElement;
    // No speaker: nothing to try.
    expect(screen.queryByRole('button', { name: /^Try the speaker/ })).toBeNull();
    fireEvent.change(speaker, { target: { value: 'assist_satellite.porch' } });
    fireEvent.click(screen.getByRole('button', { name: 'Try the speaker for Front Door Doorbell' }));
    await waitFor(() => expect(mocked.testDoorbellSpeaker).toHaveBeenCalledWith(
      { speaker: 'assist_satellite.porch', words: 'This is a test from Homeframe.' }));
    expect(await screen.findByText(/should say “This is a test from Homeframe.” now/)).toBeTruthy();
    expect(mocked.saveMoments).not.toHaveBeenCalled();
    // A media player, with the voice chosen for it; then why it was not said.
    fireEvent.change(speaker, { target: { value: 'media_player.porch' } });
    fireEvent.change(screen.getByLabelText(/^Voice/), { target: { value: 'tts.piper' } });
    mocked.testDoorbellSpeaker!.mockResolvedValue({ ok: false, code: 'failed', said: '' });
    fireEvent.click(screen.getByRole('button', { name: 'Try the speaker for Front Door Doorbell' }));
    await waitFor(() => expect(mocked.testDoorbellSpeaker).toHaveBeenLastCalledWith(
      { speaker: 'media_player.porch', tts: 'tts.piper', words: 'This is a test from Homeframe.' }));
    expect(await screen.findByText(/The speaker did not take it/)).toBeTruthy();
    mocked.testDoorbellSpeaker!.mockResolvedValue({ ok: false, code: 'no_tts', said: '' });
    fireEvent.click(screen.getByRole('button', { name: 'Try the speaker for Front Door Doorbell' }));
    expect(await screen.findAllByText(/Home Assistant has none yet/)).not.toHaveLength(0);
  });

  it('says which rooms the morning lit and what each waits for', async () => {
    mocked.moments!.mockResolvedValue(overview({
      lights_tending: [
        { room: 'hall', name: 'Hall', lights: 2, at: null, why: 'occupied' },
        { room: 'kitchen', name: 'Kitchen', lights: 1, at: null, why: 'changed' },
      ],
    }));
    render(<Moments />);
    expect(await screen.findByText(/Hall: stays on while somebody is there/)).toBeTruthy();
    expect(screen.getByText(/Kitchen: stays on, somebody changed its lights/)).toBeTruthy();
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
