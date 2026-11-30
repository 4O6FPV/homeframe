/**
 * One TV's editor, against a stubbed hub API.
 *
 * Pinned: a save sends only what changed — the server merges top-level keys,
 * so the patch is the changed keys, nested objects whole — and reports
 * whether the TV got it; and the two ADB steps that change what the TV boots
 * into do nothing until confirmed.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { TvConfig, TvInfo } from '../tvhub';

const mocks = vi.hoisted(() => ({
  getTv: vi.fn(),
  listAlbums: vi.fn(),
  haEntities: vi.fn(),
  saveConfig: vi.fn(),
  vehicles: vi.fn(),
  adb: vi.fn(),
  confirmDialog: vi.fn(),
}));
vi.mock('../tvhub', async (importOriginal) => {
  const real = await importOriginal<typeof import('../tvhub')>();
  const { confirmDialog: _confirm, ...hub } = mocks;
  return { ...real, tvHub: { ...real.tvHub, ...hub } };
});
vi.mock('./ui/confirm', () => ({ confirmDialog: mocks.confirmDialog }));

import { TvEditor, configPatch } from './TvEditor';

const CONFIG: TvConfig = {
  layout: 'frame',
  theme: 'night',
  accent: '#e0a040',
  favorites: [{ package: 'com.plexapp.android', icon: 'glyph' }],
  calendars: ['calendar.family'],
  wallpaper: { albums: ['bundled'], rotate_minutes: 30 },
  screensaver: { albums: [], show_weather: true },
  quick_actions: [],
};
const TV: TvInfo = {
  id: 'office',
  room: 'office',
  name: 'Office',
  config: CONFIG,
  last_seen: 0,
  last_ip: '192.0.2.50',
  adb_port: 5555,
  app_version: '1.4.2',
  state: {},
  apps: [{ package: 'com.plexapp.android', label: 'Plex' }],
  created: 0,
  online: true,
  connected: true,
};

beforeEach(() => {
  mocks.getTv.mockResolvedValue(TV);
  mocks.vehicles.mockResolvedValue({ vehicles: [] });
  mocks.listAlbums.mockResolvedValue([{ id: 'bundled', name: 'Built-in', kind: 'bundled', count: 3, images: ['b/a.jpg'] }]);
  mocks.haEntities.mockResolvedValue([
    { entity_id: 'calendar.family', name: 'Family', state: 'off' },
    { entity_id: 'calendar.work', name: 'Work', state: 'off' },
    { entity_id: 'weather.home', name: 'Home', state: 'cloudy' },
  ]);
});
afterEach(() => {
  for (const fn of Object.values(mocks)) fn.mockReset();
});

describe('the TV editor', () => {
  it('saves the changed keys as a patch with PUT, and says the TV got it', async () => {
    mocks.saveConfig.mockImplementation(async (_id: string, patch: Partial<TvConfig>) => ({
      ok: true, pushed: true, config: { ...CONFIG, ...patch },
    }));
    render(<TvEditor id="office" onBack={() => {}} />);

    fireEvent.click(await screen.findByRole('button', { name: /^Minimal/ }));
    fireEvent.click(screen.getByRole('button', { name: /^Frost/ }));
    // An ordered pick list: search, pick, and it lands after what was there.
    fireEvent.change(screen.getByRole('textbox', { name: 'Add a calendar' }), { target: { value: 'wor' } });
    fireEvent.click(screen.getByRole('option', { name: /Work/ }));

    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.saveConfig).toHaveBeenCalledTimes(1));
    expect(mocks.saveConfig).toHaveBeenCalledWith('office', {
      layout: 'minimal',
      theme: 'frost',
      calendars: ['calendar.family', 'calendar.work'],
    });
    expect(await screen.findByText('Saved and sent to the TV.')).toBeTruthy();
    // Saved: nothing is pending, so the button offers a resend instead.
    expect(screen.getByRole('button', { name: 'Save and resend' })).toBeTruthy();
  });

  it('sets how often the background changes, in plain words and within a day', async () => {
    mocks.saveConfig.mockImplementation(async (_id: string, patch: Partial<TvConfig>) => ({
      ok: true, pushed: true, config: { ...CONFIG, ...patch },
    }));
    render(<TvEditor id="office" onBack={() => {}} />);
    const every = await screen.findByLabelText(/^Change the background every/);
    fireEvent.change(every, { target: { value: '5000' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.saveConfig).toHaveBeenCalledWith('office', {
      wallpaper: { albums: ['bundled'], rotate_minutes: 1440 },
    }));
  });

  it('sets the morning and night notes a line each, empty for the built-in ones', async () => {
    mocks.getTv.mockResolvedValue({ ...TV, config: { ...CONFIG, night_notes: ['Sleep well.'] } });
    mocks.saveConfig.mockImplementation(async (_id: string, patch: Partial<TvConfig>) => ({
      ok: true, pushed: true, config: { ...CONFIG, ...patch },
    }));
    render(<TvEditor id="office" onBack={() => {}} />);
    const morning = await screen.findByLabelText(/^Morning notes \(one per line/);
    fireEvent.change(morning, { target: { value: 'Have a good day.\nHi {pets}.' } });
    const night = screen.getByLabelText(/^Night notes \(one per line/);
    expect((night as HTMLTextAreaElement).value).toBe('Sleep well.');
    fireEvent.change(night, { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.saveConfig).toHaveBeenCalledWith('office', {
      morning_notes: ['Have a good day.', 'Hi {pets}.'],
      night_notes: [],
    }));
  });

  it('says when the TV was not there to receive it', async () => {
    mocks.saveConfig.mockResolvedValue({ ok: true, pushed: false, config: { ...CONFIG, accent: '#ff0000' } });
    render(<TvEditor id="office" onBack={() => {}} />);
    fireEvent.click(await screen.findByRole('radio', { name: 'Its own' }));
    fireEvent.change(screen.getByLabelText('This TV’s accent'), { target: { value: '#ff0000' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.saveConfig).toHaveBeenCalledWith('office', { accent: '#ff0000' }));
    expect(await screen.findByText('Saved. The TV picks it up when it reconnects.')).toBeTruthy();
  });

  it('only rolls the TV back to the Google home once confirmed', async () => {
    mocks.adb.mockResolvedValue({ done: ['restored'] });
    mocks.confirmDialog.mockResolvedValue(false);
    render(<TvEditor id="office" onBack={() => {}} />);
    const rollback = await screen.findByRole('button', { name: 'Restore Google home' });
    fireEvent.click(rollback);
    await waitFor(() => expect(mocks.confirmDialog).toHaveBeenCalled());
    expect(mocks.adb).not.toHaveBeenCalled();

    mocks.confirmDialog.mockResolvedValue(true);
    fireEvent.click(rollback);
    await waitFor(() => expect(mocks.adb).toHaveBeenCalledWith('office', 'rollback', { ip: '192.0.2.50' }));
    expect((await screen.findByTestId('adb-output')).textContent).toMatch(/restored/);
  });

  it('sets what the info lines read, sending the roles whole', async () => {
    mocks.getTv.mockResolvedValue({ ...TV, config: { ...CONFIG, entities: { people: [], front_lock: 'lock.porch' } } });
    mocks.haEntities.mockResolvedValue([{ entity_id: 'person.ann', name: 'Ann', state: 'home' }]);
    mocks.saveConfig.mockImplementation(async (_id: string, patch: Partial<TvConfig>) => ({
      ok: true, pushed: true, config: { ...CONFIG, ...patch },
    }));
    render(<TvEditor id="office" onBack={() => {}} />);

    expect(await screen.findByText('What the info lines read')).toBeTruthy();
    fireEvent.change(screen.getByRole('textbox', { name: 'Add a person' }), { target: { value: 'an' } });
    fireEvent.click(screen.getByRole('option', { name: /Ann/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Add a leave-by time' }));
    fireEvent.change(screen.getByRole('combobox', { name: 'Whose' }), { target: { value: 'person.ann' } });

    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.saveConfig).toHaveBeenCalledTimes(1));
    expect(mocks.saveConfig).toHaveBeenCalledWith('office', {
      entities: { people: ['person.ann'], front_lock: 'lock.porch', leave_by: [{ sensor: '', person: 'person.ann' }] },
    });
  });

  it('offers a picker when Home Assistant has several cars, filling the car role from the one chosen', async () => {
    mocks.vehicles.mockResolvedValue({
      vehicles: [
        { id: 'dev-a', name: 'Rover', platform: 'tesla_fleet', tv_role: { name: 'Rover', level: 'sensor.rover_battery_level', range: 'sensor.rover_battery_range' } },
        { id: 'dev-b', name: 'Scout', platform: 'kia_uvo', tv_role: { name: 'Scout', level: 'sensor.scout_ev_battery_level', cable: 'binary_sensor.scout_plugged_in' } },
      ],
    });
    mocks.saveConfig.mockImplementation(async (_id: string, patch: Partial<TvConfig>) => ({
      ok: true, pushed: true, config: { ...CONFIG, ...patch },
    }));
    render(<TvEditor id="office" onBack={() => {}} />);

    const picker = await screen.findByRole('combobox', { name: /Which car/ });
    fireEvent.change(picker, { target: { value: 'dev-b' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.saveConfig).toHaveBeenCalledTimes(1));
    expect(mocks.saveConfig).toHaveBeenCalledWith('office', {
      entities: { car: { name: 'Scout', level: 'sensor.scout_ev_battery_level', cable: 'binary_sensor.scout_plugged_in' } },
    });
  });

  it('shows no car picker for a house with one car or none', async () => {
    mocks.vehicles.mockResolvedValue({
      vehicles: [{ id: 'dev-a', name: 'Rover', platform: 'tesla_fleet', tv_role: { name: 'Rover', level: 'sensor.rover_battery_level' } }],
    });
    render(<TvEditor id="office" onBack={() => {}} />);
    expect(await screen.findByText('What the info lines read')).toBeTruthy();
    await waitFor(() => expect(mocks.vehicles).toHaveBeenCalled());
    expect(screen.queryByRole('combobox', { name: /Which car/ })).toBeNull();
  });

  it('diffs only top-level keys, sending a nested object whole', () => {
    const after = { ...CONFIG, wallpaper: { ...CONFIG.wallpaper, rotate_minutes: 5 } };
    expect(configPatch(CONFIG, after)).toEqual({ wallpaper: { albums: ['bundled'], rotate_minutes: 5 } });
    expect(configPatch(CONFIG, { ...CONFIG })).toEqual({});
  });
});
