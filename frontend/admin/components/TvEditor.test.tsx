/**
 * One TV's editor, against a stubbed hub API.
 *
 * Pinned: a save sends only what changed — the server merges top-level keys,
 * so the patch is the changed keys, nested objects whole — and reports
 * whether the TV got it; and the two ADB steps that change what the TV boots
 * into do nothing until confirmed.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { TvConfig, TvInfo } from '../tvhub';

const mocks = vi.hoisted(() => ({
  getTv: vi.fn(),
  listAlbums: vi.fn(),
  haEntities: vi.fn(),
  saveConfig: vi.fn(),
  vehicles: vi.fn(),
  adb: vi.fn(),
  adbKeyboard: vi.fn(),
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
  // What the editor reads beside the hub (camera names, the areas and entities
  // of its pickers, the screensavers, the themes) has no server here. Those
  // were real requests to jsdom's localhost, five a test, each refused
  // whenever the loaded box got round to it: an error and a re-render landing
  // mid-test, or in the next one. Refused at once instead; every caller
  // already copes with that.
  vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('no server in this test'); }));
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
  vi.unstubAllGlobals();
});

/** A group of choices by its name (a selector, not a role query). */
function group(name: string): HTMLElement {
  const found = document.querySelector<HTMLElement>(`[role="group"][aria-label="${name}"]`);
  expect(found, name).toBeTruthy();
  return found!;
}

/** One of the editor's sections, by its title (a DOM walk, not a role query). */
function sectionTitled(title: string): HTMLElement {
  const heading = [...document.querySelectorAll('section h2')].find((h) => h.textContent === title);
  expect(heading, title).toBeTruthy();
  return heading!.closest('section')!;
}

describe('the TV editor', () => {
  it('saves the changed keys as a patch with PUT, and says the TV got it', async () => {
    mocks.saveConfig.mockImplementation(async (_id: string, patch: Partial<TvConfig>) => ({
      ok: true, pushed: true, config: { ...CONFIG, ...patch },
    }));
    render(<TvEditor id="office" onBack={() => {}} />);
    // Every load is an answered mock: wait for the editor once, by a selector,
    // then ask each question inside the part of the page it is about. A role
    // query over the whole editor (500-odd nodes) costs 50-200 ms, and
    // findByRole ran one per poll and per DOM change while the editor loaded:
    // the first test of the file took 15 s under a loaded CI run and timed out
    // (vitest-clock, 2026-12-03). Same questions, each over the few nodes it is about.
    const layout = within(await waitFor(() => group('Layout')));
    const theme = within(group('Theme'));
    const info = within(sectionTitled('Home screen information'));
    const bar = within(screen.getByText('Office', { selector: 'h2' }).parentElement!);

    fireEvent.click(layout.getByRole('button', { name: /^Minimal/ }));
    fireEvent.click(theme.getByRole('button', { name: /^Frost/ }));
    // An ordered pick list: search, pick, and it lands after what was there.
    fireEvent.change(info.getByRole('textbox', { name: 'Add a calendar' }), { target: { value: 'wor' } });
    fireEvent.click(info.getByRole('option', { name: /Work/ }));

    fireEvent.click(bar.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.saveConfig).toHaveBeenCalledTimes(1));
    expect(mocks.saveConfig).toHaveBeenCalledWith('office', {
      layout: 'minimal',
      theme: 'frost',
      calendars: ['calendar.family', 'calendar.work'],
    });
    expect(await bar.findByText('Saved and sent to the TV.')).toBeTruthy();
    // Saved: nothing is pending, so the button offers a resend instead.
    expect(bar.getByRole('button', { name: 'Save and resend' })).toBeTruthy();
  });

  it('leaves official weather alerts off until each choice is turned on (#240)', async () => {
    mocks.saveConfig.mockImplementation(async (_id: string, patch: Partial<TvConfig>) => ({
      ok: true, pushed: true, config: { ...CONFIG, ...patch },
    }));
    render(<TvEditor id="office" onBack={() => {}} />);
    await waitFor(() => group('Layout'));
    const box = (name: string) => screen.queryByLabelText(name) as HTMLInputElement | null;
    expect(box('Show official weather alerts on this TV')!.checked).toBe(false);
    expect(box('Wake this TV for a Severe or Extreme alert')!.checked).toBe(false);
    // The night choice is offered only to a TV that wakes at all.
    expect(box('Also in its quiet hours, for Extreme alerts only')).toBeNull();
    fireEvent.click(box('Show official weather alerts on this TV')!);
    fireEvent.click(box('Wake this TV for a Severe or Extreme alert')!);
    expect(box('Also in its quiet hours, for Extreme alerts only')!.checked).toBe(false);
    const bar = within(screen.getByText('Office', { selector: 'h2' }).parentElement!);
    fireEvent.click(bar.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.saveConfig).toHaveBeenCalledTimes(1));
    expect(mocks.saveConfig).toHaveBeenCalledWith('office', { weather_alerts: true, wake_for_weather: true });
  });

  it('sets the language on this TV, or gives it back to the house (#95)', async () => {
    mocks.saveConfig.mockImplementation(async (_id: string, patch: Partial<TvConfig>) => ({
      ok: true, pushed: true, config: { ...CONFIG, ...patch },
    }));
    render(<TvEditor id="office" onBack={() => {}} />);
    const language = await screen.findByLabelText('Language on this screen') as HTMLSelectElement;
    expect(language.value).toBe('');
    expect([...language.options].map((option) => option.value)).toContain('ar');
    fireEvent.change(language, { target: { value: 'ar' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.saveConfig).toHaveBeenCalledWith('office', { locale: 'ar' }));
    await screen.findByText('Saved and sent to the TV.');
    fireEvent.change(language, { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.saveConfig).toHaveBeenLastCalledWith('office', { locale: null }));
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

  it('offers the on-screen keyboard only when the TV types on a phone, and only on a click', async () => {
    mocks.getTv.mockResolvedValue({ ...TV, keyboard: { default: 'com.google.android.tv.remote.service/.ImeBridgeService', on_screen: false } });
    mocks.adbKeyboard.mockResolvedValue({ keyboard: 'com.google.android.inputmethod.latin/com.android.inputmethod.latin.LatinIME' });
    render(<TvEditor id="office" onBack={() => {}} />);
    const offer = await screen.findByRole('button', { name: 'Use the on-screen keyboard' });
    expect(mocks.adbKeyboard).not.toHaveBeenCalled();
    fireEvent.click(offer);
    await waitFor(() => expect(mocks.adbKeyboard).toHaveBeenCalledWith('office', { ip: '192.0.2.50' }));
    await waitFor(() => expect(screen.queryByTestId('tv-keyboard')).toBeNull());
    expect((await screen.findByTestId('adb-output')).textContent).toMatch(/on-screen keyboard again/);
  });

  it('says nothing about the keyboard when the TV draws its own, or does not say', async () => {
    mocks.getTv.mockResolvedValue({ ...TV, keyboard: { default: 'com.google.android.inputmethod.latin/com.android.inputmethod.latin.LatinIME', on_screen: true } });
    render(<TvEditor id="office" onBack={() => {}} />);
    await screen.findByRole('button', { name: 'Restore Google home' });
    expect(screen.queryByTestId('tv-keyboard')).toBeNull();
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
