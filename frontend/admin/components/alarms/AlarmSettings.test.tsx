/**
 * Alarms > Defaults and Alarms > Sounds — what a bedside screen's alarms start
 * from, and the library they ring with. A made-up house: Alex and Sam, a
 * bedside screen and a kitchen wall, three shipped sounds and one of theirs.
 */

import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  uploadAlarmSound: vi.fn(),
  changeAlarmSound: vi.fn(),
  deleteAlarmSound: vi.fn(),
  confirmDialog: vi.fn(async () => true),
}));

vi.mock('../../api/alarms', () => ({ alarmsApi: mocks }));
vi.mock('../ui/confirm', () => ({ confirmDialog: mocks.confirmDialog }));
vi.mock('../EntityPicker', () => ({
  EntityPicker: ({ label, onChange }: { label: string; onChange: (id: string | null) => void }) => (
    <input aria-label={label} onKeyDown={(e) => { if (e.key === 'Enter') onChange((e.target as HTMLInputElement).value); }} />
  ),
}));

import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin';
import type { AlarmDefaults as Defaults, SoundInfo } from '../../api/alarms';
import { choose } from '../menu.testutil';
import { AlarmDefaults } from './AlarmDefaults';
import { AlarmSounds } from './AlarmSounds';
import { lengthWords, riseWords } from './fields';

// The admin's words, as the Shell registers them in the app.
registerCatalog('en', adminWords);

const sound = (id: string, name: string, extra: Partial<SoundInfo> = {}): SoundInfo => ({
  id, name, description: '', kind: 'alarm', source: 'builtin', seconds: 32, credit: null, url: `/api/alarms/sounds/${id}/file`, ...extra,
});
const SOUNDS: SoundInfo[] = [
  sound('gentle', 'Gentle', { description: 'Four soft notes rising' }),
  sound('birdsong', 'Birdsong', { source: 'recorded', credit: 'A. Recordist (CC0)', seconds: 95 }),
  sound('piano', 'Piano'),
  sound('rain', 'Rain', { kind: 'sleep', source: 'recorded', credit: 'B. Field (CC-BY 4.0)' }),
  sound('u-1a2b3c4d5e', 'Our song', { source: 'upload', seconds: null }),
];
const wake = { lights: [], brightness: 80, lead_minutes: 0, covers: [] };
const DEFAULTS: Defaults = {
  sound: 'gentle', sounds: [], rise_seconds: 60, volume: 80, snooze_minutes: 9, skip_when_away: true,
  wake, speakers: [], person_by_panel: { bedside: 'person_alex' },
};
const PANELS = [{ id: 'bedside', name: 'Bedside' }, { id: 'kitchen', name: 'Kitchen' }];
const PEOPLE = [{ id: 'person_alex', name: 'Alex' }, { id: 'person_sam', name: 'Sam' }];

beforeEach(() => {
  vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue(undefined);
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {});
});
afterEach(() => {
  for (const mock of Object.values(mocks)) mock.mockReset();
  mocks.confirmDialog.mockResolvedValue(true);
  vi.restoreAllMocks();
});

describe('alarm words', () => {
  it('says rise times and lengths the way a person reads them', () => {
    expect(riseWords(0)).toBe('Off');
    expect(riseWords(30)).toBe('30 s');
    expect(riseWords(60)).toBe('1 min');
    expect(riseWords(90)).toBe('1 min 30 s');
    expect(riseWords(900)).toBe('15 min');
    expect(lengthWords(32)).toBe('32 s');
    expect(lengthWords(95)).toBe('1:35');
    expect(lengthWords(null)).toBe('—');
  });
});

describe('AlarmDefaults', () => {
  function renderDefaults(onSave = vi.fn(async (next: Defaults) => next)) {
    render(<AlarmDefaults defaults={DEFAULTS} sounds={SOUNDS} panels={PANELS} people={PEOPLE} onSave={onSave} />);
    return onSave;
  }

  it('turns on a sleep sound at bedtime, off until ticked', async () => {
    const onSave = renderDefaults();
    const pick = screen.getByLabelText('Bedtime sleep sound') as HTMLSelectElement;
    expect(pick.disabled).toBe(true);
    fireEvent.click(screen.getByLabelText('Start a sleep sound when getting into bed'));
    expect(pick.disabled).toBe(false);
    fireEvent.change(screen.getByLabelText(/^Bedtime volume/), { target: { value: '20' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save defaults' }));
    await waitFor(() => expect(onSave).toHaveBeenCalled());
    expect(onSave.mock.calls[0]![0].bedtime_sound).toEqual({ enabled: true, sound: 'rain-light', volume: 20, minutes: 60 });
  });

  it('saves every default, with whose alarms each screen sets', async () => {
    const onSave = renderDefaults();
    const save = screen.getByRole('button', { name: 'Save defaults' }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    expect((screen.getByLabelText('Whose alarms Bedside sets') as HTMLSelectElement).value).toBe('person_alex');
    fireEvent.change(screen.getByLabelText('Sound'), { target: { value: 'birdsong' } });
    expect(screen.getByRole('button', { name: 'Play Birdsong' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Piano' }));
    fireEvent.click(screen.getByRole('button', { name: 'Gentle' }));
    expect(screen.getByText(/A different one each day: Piano, Gentle/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText(/^Gets louder over/), { target: { value: '600' } });
    fireEvent.change(screen.getByLabelText(/^Volume/), { target: { value: '55' } });
    expect(screen.getByText('55 %')).toBeTruthy();
    fireEvent.change(screen.getByLabelText(/^Snooze/), { target: { value: '12' } });
    fireEvent.click(screen.getByLabelText(/^Skip while its person is away/));
    const light = screen.getByLabelText('Add a light');
    (light as HTMLInputElement).value = 'light.bedroom';
    fireEvent.keyDown(light, { key: 'Enter' });
    fireEvent.change(screen.getByLabelText(/^Start the lights/), { target: { value: '15' } });
    const cover = screen.getByLabelText('Add a cover');
    (cover as HTMLInputElement).value = 'cover.bedroom';
    fireEvent.keyDown(cover, { key: 'Enter' });
    const speaker = screen.getByLabelText('Add a speaker');
    (speaker as HTMLInputElement).value = 'media_player.bedroom';
    fireEvent.keyDown(speaker, { key: 'Enter' });
    expect(screen.getByText(/rises on them as on the screen/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Whose alarms Bedside sets'), { target: { value: '' } });
    fireEvent.change(screen.getByLabelText('Whose alarms Kitchen sets'), { target: { value: 'person_sam' } });
    expect(save.disabled).toBe(false);
    fireEvent.click(save);
    await waitFor(() => expect(onSave).toHaveBeenCalled());
    expect(onSave).toHaveBeenCalledWith({
      sound: 'birdsong', sounds: ['piano', 'gentle'], rise_seconds: 600, volume: 55, snooze_minutes: 12, skip_when_away: false,
      wake: { lights: ['light.bedroom'], brightness: 80, lead_minutes: 15, covers: ['cover.bedroom'] },
      speakers: ['media_player.bedroom'], person_by_panel: { kitchen: 'person_sam' },
    });
    expect(await screen.findByText(/^Saved\. New alarms set on a screen start from these/)).toBeTruthy();
  });

  it('makes the alarm’s own screens a wake light', async () => {
    const onSave = renderDefaults();
    fireEvent.click(screen.getByLabelText('Brighten the alarm’s screens too'));
    fireEvent.change(screen.getByLabelText(/^Start the lights/), { target: { value: '20' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save defaults' }));
    await waitFor(() => expect(onSave).toHaveBeenCalled());
    expect(onSave.mock.calls[0]![0].wake).toEqual({ ...wake, lead_minutes: 20, screen: true });
  });

  it('says what the server refused and keeps the changes', async () => {
    renderDefaults(vi.fn(async () => { throw new Error('No such sound: u-gone'); }));
    fireEvent.change(screen.getByLabelText(/^Volume/), { target: { value: '30' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save defaults' }));
    expect(await screen.findByText('No such sound: u-gone')).toBeTruthy();
    expect(screen.getByText('30 %')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Undo changes' }));
    expect(screen.getByText('80 %')).toBeTruthy();
  });

  it('offers a rise time the server holds that is not one of the usual ones', () => {
    render(<AlarmDefaults defaults={{ ...DEFAULTS, rise_seconds: 90 }} sounds={SOUNDS} panels={PANELS} people={PEOPLE} onSave={vi.fn()} />);
    const rise = screen.getByLabelText(/^Gets louder over/) as HTMLSelectElement;
    expect(rise.value).toBe('90');
    expect(within(rise).getByRole('option', { name: '1 min 30 s' })).toBeTruthy();
  });
});

describe('AlarmSounds', () => {
  function renderSounds(onChanged = vi.fn(async () => {})) {
    render(<AlarmSounds sounds={SOUNDS} loaded onChanged={onChanged} />);
    return onChanged;
  }
  const rowOf = (name: string) => screen.getByText(name).closest('tr')!;

  it('lists the library by kind: where each came from, its length and credit', () => {
    renderSounds();
    const [alarm, sleep] = screen.getAllByRole('table');
    expect(within(alarm!).getByText('Gentle')).toBeTruthy();
    expect(within(alarm!).getByText('Our song')).toBeTruthy();
    expect(within(sleep!).getByText('Rain')).toBeTruthy();
    expect(within(sleep!).queryByText('Gentle')).toBeNull();
    expect(rowOf('Gentle').textContent).toContain('Built in');
    expect(rowOf('Gentle').textContent).toContain('Four soft notes rising');
    expect(rowOf('Birdsong').textContent).toContain('Recorded');
    expect(rowOf('Birdsong').textContent).toContain('A. Recordist (CC0)');
    expect(rowOf('Birdsong').textContent).toContain('1:35');
    expect(rowOf('Our song').textContent).toContain('Yours');
    expect(rowOf('Our song').textContent).toContain('—');
    // Only the household's own can be renamed or deleted.
    expect(within(rowOf('Gentle')).queryByRole('button', { name: /^More for/ })).toBeNull();
    expect(within(rowOf('Our song')).getByRole('button', { name: 'More for Our song' })).toBeTruthy();
  });

  it('plays one preview at a time and stops it on unmount', () => {
    const play = vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue(undefined);
    const pause = vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {});
    const { unmount } = render(<AlarmSounds sounds={SOUNDS} loaded onChanged={vi.fn(async () => {})} />);
    fireEvent.click(screen.getByRole('button', { name: 'Play Gentle' }));
    expect(play).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('button', { name: 'Play Rain' }));
    expect(screen.getByRole('button', { name: 'Play Gentle' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Stop Rain' })).toBeTruthy();
    expect((play.mock.contexts.at(-1) as HTMLAudioElement).src).toContain('/api/alarms/sounds/rain/file');
    fireEvent.click(screen.getByRole('button', { name: 'Stop Rain' }));
    expect(screen.getByRole('button', { name: 'Play Rain' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Play Piano' }));
    pause.mockClear();
    unmount();
    expect(pause).toHaveBeenCalled();
  });

  it('uploads a file with its name and kind, showing how far it has got', async () => {
    let report: (fraction: number) => void = () => {};
    let finish: (value: SoundInfo) => void = () => {};
    mocks.uploadAlarmSound.mockImplementation((_file, _name, _kind, onProgress) => {
      report = onProgress;
      return new Promise((resolve) => { finish = resolve; });
    });
    const onChanged = renderSounds();
    const upload = screen.getByRole('button', { name: 'Upload' }) as HTMLButtonElement;
    expect(upload.disabled).toBe(true);
    const file = new File([new Uint8Array([0x49, 0x44, 0x33])], 'Dawn birds.mp3', { type: 'audio/mpeg' });
    fireEvent.change(screen.getByLabelText('Choose a sound file'), { target: { files: [file] } });
    expect(screen.getByText(/Dawn birds\.mp3 · 0\.0 MB/)).toBeTruthy();
    fireEvent.click(within(screen.getByRole('group', { name: 'Kind' })).getByRole('button', { name: 'Sleep' }));
    fireEvent.click(upload);
    expect(mocks.uploadAlarmSound).toHaveBeenCalledWith(file, 'Dawn birds', 'sleep', expect.any(Function));
    act(() => report(0.4));
    expect((screen.getByRole('progressbar', { name: 'Upload progress' }) as HTMLProgressElement).value).toBe(0.4);
    expect(screen.getByText('40 %')).toBeTruthy();
    await act(async () => finish(sound('u-new', 'Dawn birds', { source: 'upload', kind: 'sleep' })));
    expect(await screen.findByText('Added Dawn birds.')).toBeTruthy();
    expect(onChanged).toHaveBeenCalled();
    expect(screen.queryByRole('progressbar')).toBeNull();
  });

  it('says why an upload was refused, and refuses a file over 25 MB before sending it', async () => {
    mocks.uploadAlarmSound.mockRejectedValue(new Error('That does not look like a MP3 file'));
    renderSounds();
    const big = new File(['x'], 'huge.wav');
    Object.defineProperty(big, 'size', { value: 26 * 1024 * 1024 });
    fireEvent.change(screen.getByLabelText('Choose a sound file'), { target: { files: [big] } });
    expect(screen.getByText('huge.wav is larger than 25 MB.')).toBeTruthy();
    expect((screen.getByRole('button', { name: 'Upload' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText('Choose a sound file'), { target: { files: [new File(['x'], 'fake.mp3')] } });
    fireEvent.change(screen.getByLabelText(/^Name/), { target: { value: 'Not a song' } });
    fireEvent.click(screen.getByRole('button', { name: 'Upload' }));
    expect(await screen.findByText('That does not look like a MP3 file')).toBeTruthy();
    expect(mocks.uploadAlarmSound).toHaveBeenCalledWith(expect.any(File), 'Not a song', 'alarm', expect.any(Function));
  });

  it('renames, moves and deletes the household’s own, and says which alarms still ring with one', async () => {
    mocks.changeAlarmSound.mockImplementation(async (id: string, patch: { name?: string }) => sound(id, patch.name ?? 'Our song', { source: 'upload' }));
    const onChanged = renderSounds();
    choose(rowOf('Our song'), 'Rename');
    const input = screen.getByLabelText('New name for Our song');
    fireEvent.change(input, { target: { value: ' First dance ' } });
    fireEvent.click(within(input.closest('tr')!).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.changeAlarmSound).toHaveBeenCalledWith('u-1a2b3c4d5e', { name: 'First dance' }));
    expect(await screen.findByText('Renamed to First dance.')).toBeTruthy();
    expect(onChanged).toHaveBeenCalledTimes(1);

    choose(rowOf('Our song'), 'Make it a sleep sound');
    await waitFor(() => expect(mocks.changeAlarmSound).toHaveBeenCalledWith('u-1a2b3c4d5e', { kind: 'sleep' }));

    mocks.deleteAlarmSound.mockRejectedValueOnce(new Error('Rung by: Work, 07:00'));
    choose(rowOf('Our song'), 'Delete');
    expect(await screen.findByText('Our song is still in use. Rung by: Work, 07:00.')).toBeTruthy();
    mocks.confirmDialog.mockResolvedValueOnce(false);
    choose(rowOf('Our song'), 'Delete');
    await waitFor(() => expect(mocks.confirmDialog).toHaveBeenCalledTimes(2));
    expect(mocks.deleteAlarmSound).toHaveBeenCalledTimes(1);
    mocks.deleteAlarmSound.mockResolvedValueOnce({ ok: true });
    choose(rowOf('Our song'), 'Delete');
    expect(await screen.findByText('Deleted Our song.')).toBeTruthy();
    expect(mocks.deleteAlarmSound).toHaveBeenLastCalledWith('u-1a2b3c4d5e');
  });
});
