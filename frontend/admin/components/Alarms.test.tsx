/**
 * Alarms — the admin's alarm clocks. A made-up house: Alex, a bedside screen
 * and a kitchen wall. The table reads the server's whole state; the form's
 * fields become the request body; ringing rows answer Snooze and Dismiss.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  alarms: vi.fn(),
  createAlarm: vi.fn(),
  updateAlarm: vi.fn(),
  deleteAlarm: vi.fn(),
  snoozeAlarm: vi.fn(),
  dismissAlarm: vi.fn(),
  toggleSkipNext: vi.fn(),
  alarmSounds: vi.fn(),
  alarmDefaults: vi.fn(),
  saveAlarmDefaults: vi.fn(),
  uploadAlarmSound: vi.fn(),
  changeAlarmSound: vi.fn(),
  deleteAlarmSound: vi.fn(),
  listPanels: vi.fn(),
  listPeople: vi.fn(),
  confirmDialog: vi.fn(async () => true),
}));

vi.mock('../api/alarms', () => ({ alarmsApi: mocks }));
vi.mock('../api', () => ({
  api: { listPanels: mocks.listPanels, listPeople: mocks.listPeople },
  ApiError: class extends Error {},
}));
vi.mock('./ui/confirm', () => ({ confirmDialog: mocks.confirmDialog }));
// The real picker loads every entity; a test only needs "pick this id".
vi.mock('./EntityPicker', () => ({
  EntityPicker: ({ label, onChange }: { label: string; onChange: (id: string | null) => void }) => (
    <input aria-label={label} onKeyDown={(e) => { if (e.key === 'Enter') onChange((e.target as HTMLInputElement).value); }} />
  ),
}));

import { Alarms } from './Alarms';
import { daysWords, timeWords } from './alarms/AlarmForm';
import { choose } from './menu.testutil';

const NOW = new Date(2026, 10, 2, 22, 0).getTime();
const wake = { lights: [], brightness: 80, lead_minutes: 0, covers: [] };
const WORK = {
  id: 'work', label: 'Work', time: '06:30', days: [0, 1, 2, 3, 4], enabled: true, person: 'person_alex', panels: ['bedside'],
  snooze_minutes: 9, sound: 'gentle', sounds: [] as string[], rise_seconds: 60, volume: 80, speakers: [] as string[],
  skip_when_away: true, skip_next: false, wake,
};
const sound = (id: string, name: string, extra = {}) => ({
  id, name, description: '', kind: 'alarm', source: 'builtin', seconds: 30, credit: null, url: `/api/alarms/sounds/${id}/file`, ...extra,
});
const SOUNDS = [
  sound('gentle', 'Gentle'), sound('classic', 'Classic'), sound('birdsong', 'Birdsong'),
  sound('rain', 'Rain', { kind: 'sleep', source: 'recorded', credit: 'Someone (CC0)' }),
];
const DEFAULTS = {
  sound: 'birdsong', sounds: [] as string[], rise_seconds: 300, volume: 60, snooze_minutes: 10, skip_when_away: true,
  wake, speakers: [] as string[], person_by_panel: { bedside: 'person_alex' },
};
/** The open alarm form (the defaults below the table have fields of the same names). */
const form = (title: RegExp | string = 'A new alarm') => screen.getByRole('heading', { name: title }).closest('.hda-surface') as HTMLElement;
const NAP = { ...WORK, id: 'nap', label: 'Nap', time: '14:00', days: [], person: null, panels: ['kitchen'], enabled: false };

function state(extra = {}) {
  return {
    type: 'alarms', now: NOW, revision: 3, alarms: [WORK, NAP],
    upcoming: [{ alarm_id: 'work', at: new Date(2026, 10, 3, 6, 30).getTime(), panels: ['bedside'] }],
    ringing: [], ...extra,
  };
}

beforeEach(() => {
  mocks.alarms.mockResolvedValue(state());
  for (const call of [mocks.createAlarm, mocks.updateAlarm, mocks.deleteAlarm, mocks.snoozeAlarm, mocks.dismissAlarm, mocks.toggleSkipNext]) {
    call.mockResolvedValue(state());
  }
  mocks.listPanels.mockResolvedValue({ panels: [{ id: 'bedside', name: 'Bedside' }, { id: 'kitchen', name: 'Kitchen' }] });
  mocks.listPeople.mockResolvedValue({ people: [{ id: 'person_alex', name: 'Alex' }] });
  mocks.alarmSounds.mockResolvedValue({ sounds: SOUNDS });
  mocks.alarmDefaults.mockResolvedValue(DEFAULTS);
  mocks.saveAlarmDefaults.mockImplementation(async (body: unknown) => body);
  vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue(undefined);
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {});
});
afterEach(() => {
  for (const mock of Object.values(mocks)) mock.mockReset();
  mocks.confirmDialog.mockResolvedValue(true);
});

describe('alarm words', () => {
  it('reads days and times the way a person says them', () => {
    expect(daysWords([])).toBe('Once');
    expect(daysWords([4, 3, 2, 1, 0])).toBe('Weekdays');
    expect(daysWords([5, 6])).toBe('Weekends');
    expect(daysWords([0, 1, 2, 3, 4, 5, 6])).toBe('Every day');
    expect(daysWords([0, 2])).toBe('Mon, Wed');
    expect(timeWords('06:30')).toMatch(/6:30/);
  });
});

describe('Alarms', () => {
  it('lists every alarm: when, who, where, the next ring and its state', async () => {
    render(<Alarms />);
    const work = (await screen.findByText('Work')).closest('tr')!;
    expect(work.textContent).toContain('Weekdays');
    await waitFor(() => expect(work.textContent).toContain('Alex'));
    expect(work.textContent).toContain('Bedside');
    expect(work.textContent).toMatch(/Tue 6:30/);
    const nap = screen.getByText('Nap').closest('tr')!;
    expect(nap.textContent).toContain('Once');
    expect(nap.textContent).toContain('Anybody');
    expect(within(nap).getByText('off')).toBeTruthy();
    expect(nap.textContent).toContain('—');
    expect(within(work).queryByRole('button', { name: 'Snooze' })).toBeNull();
  });

  it('adds an alarm with every field, starting from the defaults, only once it rings somewhere', async () => {
    render(<Alarms />);
    await screen.findByText('Work');
    await waitFor(() => expect(mocks.listPanels).toHaveBeenCalled());
    await waitFor(() => expect(mocks.alarmDefaults).toHaveBeenCalled());
    await screen.findByRole('button', { name: 'Save defaults' });
    fireEvent.click(screen.getByRole('button', { name: 'Add an alarm' }));
    const f = form();
    const add = within(f).getByRole('button', { name: 'Add' }) as HTMLButtonElement;
    expect(add.disabled).toBe(true);
    expect(within(f).getByText('Pick at least one screen')).toBeTruthy();
    // A new alarm starts where one set on a screen does.
    expect((within(f).getByLabelText('Sound') as HTMLSelectElement).value).toBe('birdsong');
    expect((within(f).getByLabelText(/^Gets louder over/) as HTMLSelectElement).value).toBe('300');
    fireEvent.change(within(f).getByLabelText('Time'), { target: { value: '05:45' } });
    fireEvent.change(within(f).getByLabelText(/^Label/), { target: { value: ' Gym ' } });
    fireEvent.change(within(f).getByLabelText('For'), { target: { value: 'person_alex' } });
    fireEvent.click(within(f).getByLabelText('Fri'));
    fireEvent.click(within(f).getByLabelText('Sat'));
    fireEvent.click(within(f).getByLabelText('Bedside'));
    fireEvent.change(within(f).getByLabelText('Sound'), { target: { value: 'classic' } });
    fireEvent.change(within(f).getByLabelText(/^Gets louder over/), { target: { value: '900' } });
    fireEvent.change(within(f).getByLabelText(/^Volume/), { target: { value: '45' } });
    fireEvent.click(within(f).getByRole('button', { name: 'Gentle' }));
    fireEvent.click(within(f).getByRole('button', { name: 'Birdsong' }));
    fireEvent.change(within(f).getByLabelText(/^Snooze/), { target: { value: '5' } });
    fireEvent.click(within(f).getByLabelText('Skip when they are away'));
    fireEvent.click(within(f).getByLabelText('Skip the next one only'));
    const speaker = within(f).getByLabelText('Add a speaker');
    (speaker as HTMLInputElement).value = 'media_player.bedroom';
    fireEvent.keyDown(speaker, { key: 'Enter' });
    const light = within(f).getByLabelText('Add a light');
    (light as HTMLInputElement).value = 'light.bedroom_lamp';
    fireEvent.keyDown(light, { key: 'Enter' });
    expect(within(f).getByRole('button', { name: 'Remove light.bedroom_lamp' })).toBeTruthy();
    fireEvent.change(within(f).getByLabelText(/^Brightness/), { target: { value: '150' } });
    fireEvent.change(within(f).getByLabelText(/^Start the lights/), { target: { value: '20' } });
    const cover = within(f).getByLabelText('Add a cover');
    (cover as HTMLInputElement).value = 'cover.bedroom_blind';
    fireEvent.keyDown(cover, { key: 'Enter' });
    expect(add.disabled).toBe(false);
    fireEvent.click(add);
    await waitFor(() => expect(mocks.createAlarm).toHaveBeenCalled());
    expect(mocks.createAlarm).toHaveBeenCalledWith({
      label: 'Gym', time: '05:45', days: [0, 1, 2, 3, 5], enabled: true, person: 'person_alex', panels: ['bedside'],
      snooze_minutes: 5, sound: 'classic', sounds: ['gentle', 'birdsong'], rise_seconds: 900, volume: 45,
      speakers: ['media_player.bedroom'], skip_when_away: false, skip_next: true,
      wake: { lights: ['light.bedroom_lamp'], brightness: 100, lead_minutes: 20, covers: ['cover.bedroom_blind'] },
    });
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Add' })).toBeNull());
  });

  it('plays a sound from the form, one preview at a time, and stops when the form closes', async () => {
    const play = vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue(undefined);
    const pause = vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {});
    render(<Alarms />);
    fireEvent.click(within((await screen.findByText('Work')).closest('tr')!).getByRole('button', { name: 'Edit' }));
    const f = form(/^Alarm · /);
    await waitFor(() => expect(within(f).getByRole('button', { name: 'Play Gentle' })).toBeTruthy());
    fireEvent.click(within(f).getByRole('button', { name: 'Play Gentle' }));
    expect(play).toHaveBeenCalledTimes(1);
    expect(within(f).getByRole('button', { name: 'Stop Gentle' }).getAttribute('aria-pressed')).toBe('true');
    // Another preview (the library's Classic) stops this one.
    const library = screen.getByRole('region', { name: 'Sounds' });
    fireEvent.click(within(library).getByRole('button', { name: 'Play Classic' }));
    expect(within(f).getByRole('button', { name: 'Play Gentle' })).toBeTruthy();
    expect(within(library).getByRole('button', { name: 'Stop Classic' })).toBeTruthy();
    fireEvent.click(within(library).getByRole('button', { name: 'Stop Classic' }));
    fireEvent.click(within(f).getByRole('button', { name: 'Play Gentle' }));
    pause.mockClear();
    fireEvent.click(within(f).getByRole('button', { name: 'Cancel' }));
    expect(pause).toHaveBeenCalled();
    expect(within(library).getByRole('button', { name: 'Play Gentle' })).toBeTruthy();
  });

  it('names each alarm’s sound in the table', async () => {
    mocks.alarms.mockResolvedValue({ ...state(), alarms: [{ ...WORK, sound: 'birdsong' }, { ...NAP, sounds: ['gentle', 'classic'] }] });
    render(<Alarms />);
    const work = (await screen.findByText('Work')).closest('tr')!;
    await waitFor(() => expect(work.textContent).toContain('Birdsong'));
    expect(screen.getByText('Nap').closest('tr')!.textContent).toContain('Gentle, Classic in turn');
  });

  it('edits an alarm as a patch of its fields, without its id', async () => {
    render(<Alarms />);
    fireEvent.click(within((await screen.findByText('Work')).closest('tr')!).getByRole('button', { name: 'Edit' }));
    fireEvent.change(screen.getByLabelText('Time'), { target: { value: '06:45' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.updateAlarm).toHaveBeenCalled());
    const [id, body] = mocks.updateAlarm.mock.calls[0]!;
    expect(id).toBe('work');
    expect(body).toEqual({ ...WORK, id: undefined, time: '06:45' } as unknown as typeof body);
    expect(body).not.toHaveProperty('id');
  });

  it('snoozes and dismisses a ringing alarm, and shows a snoozed one', async () => {
    mocks.alarms.mockResolvedValue(state({ ringing: [{ alarm_id: 'work', occurrence_at: NOW, since: NOW, snoozed_until: null, panels: ['bedside'] }] }));
    mocks.snoozeAlarm.mockResolvedValue(state({ ringing: [{ alarm_id: 'work', occurrence_at: NOW, since: NOW, snoozed_until: NOW + 9 * 60_000, panels: ['bedside'] }] }));
    render(<Alarms />);
    const row = (await screen.findByText('Work')).closest('tr')!;
    expect(within(row).getByText('ringing')).toBeTruthy();
    fireEvent.click(within(row).getByRole('button', { name: 'Snooze' }));
    await waitFor(() => expect(mocks.snoozeAlarm).toHaveBeenCalledWith('work'));
    expect(await within(row).findByText(/snoozed until 10:09/)).toBeTruthy();
    expect(within(row).queryByRole('button', { name: 'Snooze' })).toBeNull();
    fireEvent.click(within(row).getByRole('button', { name: 'Dismiss' }));
    await waitFor(() => expect(mocks.dismissAlarm).toHaveBeenCalledWith('work'));
    await waitFor(() => expect(within(row).queryByRole('button', { name: 'Dismiss' })).toBeNull());
  });

  it('turns off, skips the next one and deletes from the row’s menu, deleting only once confirmed', async () => {
    render(<Alarms />);
    const row = () => screen.getByText('Work').closest('tr')!;
    await screen.findByText('Work');
    choose(row(), 'Turn off');
    await waitFor(() => expect(mocks.updateAlarm).toHaveBeenCalledWith('work', { enabled: false }));
    choose(row(), 'Skip the next one');
    await waitFor(() => expect(mocks.toggleSkipNext).toHaveBeenCalledWith('work'));
    mocks.confirmDialog.mockResolvedValueOnce(false);
    choose(row(), 'Delete');
    await waitFor(() => expect(mocks.confirmDialog).toHaveBeenCalled());
    expect(mocks.deleteAlarm).not.toHaveBeenCalled();
    choose(row(), 'Delete');
    await waitFor(() => expect(mocks.deleteAlarm).toHaveBeenCalledWith('work'));
  });

  it('says what the server refused and keeps the form open', async () => {
    mocks.createAlarm.mockRejectedValue(new Error('panels: unknown panel'));
    render(<Alarms />);
    await screen.findByText('Work');
    await waitFor(() => expect(mocks.listPanels).toHaveBeenCalled());
    fireEvent.click(screen.getByRole('button', { name: 'Add an alarm' }));
    await waitFor(() => expect(within(form()).getByLabelText('Kitchen')).toBeTruthy());
    fireEvent.click(within(form()).getByLabelText('Kitchen'));
    fireEvent.click(screen.getByRole('button', { name: 'Add' }));
    expect(await screen.findByText('panels: unknown panel')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Add' })).toBeTruthy();
  });

  it('shows the error when the alarms cannot be read', async () => {
    mocks.alarms.mockRejectedValue(new Error('Server unavailable'));
    render(<Alarms />);
    expect(await screen.findByText('Server unavailable')).toBeTruthy();
    expect(screen.getByText('No alarms yet')).toBeTruthy();
  });

  it('shows an empty list as an empty state whose action opens the new alarm form', async () => {
    mocks.alarms.mockResolvedValue(state({ alarms: [] }));
    const { container } = render(<Alarms />);
    await screen.findByText('No alarms yet');
    const empty = container.querySelector('[data-empty-state]') as HTMLElement;
    expect(empty).toBeTruthy();
    fireEvent.click(within(empty).getByRole('button', { name: 'Add an alarm' }));
    expect(await screen.findByRole('heading', { name: 'A new alarm' })).toBeTruthy();
  });
});
