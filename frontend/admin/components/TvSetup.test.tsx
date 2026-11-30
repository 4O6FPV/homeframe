/**
 * The "Add a TV" guide, against stubbed APIs (no adb, no TV).
 *
 * What it pins: each kind of TV gets its own menus and its own way in (a
 * pairing code for Google TV, none for a Shield); the Connect step says in
 * plain words where the TV stands, asks again every couple of seconds and
 * stops when the TV is ready, when the step goes away, or after a few minutes
 * with a way to try again; installing runs discovery, deploy and make-default
 * in that order and says a failure as what to do; and the guide waits for the
 * TV's first check-in before it says it is done.
 */

import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { ApiError, type RoomInfo } from '../api';
import type { AdbCheck, TvInfo } from '../tvhub';

const mocks = vi.hoisted(() => ({
  createTv: vi.fn(),
  listTvs: vi.fn(),
  adbCheck: vi.fn(),
  adbPair: vi.fn(),
  adbKeepAuthorized: vi.fn(),
  adb: vi.fn(),
  getTv: vi.fn(),
  listRooms: vi.fn(),
}));
vi.mock('../tvhub', async (importOriginal) => {
  const real = await importOriginal<typeof import('../tvhub')>();
  const { listRooms: _rooms, ...hub } = mocks;
  return { ...real, tvHub: { ...real.tvHub, ...hub } };
});
vi.mock('../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../api')>();
  return { ...real, api: { ...real.api, listRooms: mocks.listRooms } };
});

import { AddTv, CHECK_MS, PATIENCE_MS, TvSetup, parseAddress, plainError } from './TvSetup';

const ROOMS: RoomInfo[] = [
  { id: 'office', name: 'Office', occupancy_sources: [] },
  { id: 'bedroom', name: 'The bedroom', occupancy_sources: [] },
];

const NEW_TV: TvInfo = {
  id: 'office',
  room: 'office',
  name: 'Office TV',
  config: { layout: 'classic', theme: 'dark', accent: '#fff' },
  last_seen: 0,
  last_ip: '',
  adb_port: 5555,
  app_version: '',
  state: {},
  apps: [],
  created: 0,
  online: false,
  connected: false,
};
/** Reached once before: the guide resumes at Connect. */
const SHIELD: TvInfo = { ...NEW_TV, last_ip: '10.0.0.5', adb_port: 5555 };

const READY: AdbCheck = {
  state: 'ready', target: '10.0.0.5:5555', model: 'SHIELD Android TV', android: '11', keeps_authorization: false,
};

const next = () => fireEvent.click(screen.getByRole('button', { name: 'Next' }));
const flush = () => act(async () => { await vi.advanceTimersByTimeAsync(0); });
const wait = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.clear();
  mocks.listRooms.mockResolvedValue({ rooms: ROOMS });
  mocks.createTv.mockResolvedValue({ id: 'office', token: 'not-shown' });
  mocks.listTvs.mockResolvedValue([]);
});

afterEach(() => {
  vi.useRealTimers();
});

describe('the pieces', () => {
  it('reads an address with or without its port', () => {
    expect(parseAddress('192.0.2.120', 5555)).toEqual({ ip: '192.0.2.120', port: 5555 });
    expect(parseAddress(' 192.0.2.120:37123 ', null)).toEqual({ ip: '192.0.2.120', port: 37123 });
    // A Google TV's port is not guessable: without it, it is not an address yet.
    expect(parseAddress('192.0.2.120', null)).toBeNull();
    expect(parseAddress('192.0.2.120:99999', null)).toBeNull();
    expect(parseAddress('http://tv', 5555)).toBeNull();
  });

  it('says failures as what to do', () => {
    expect(plainError('no APK uploaded')).toMatch(/Upload APK/);
    expect(plainError('[Errno 2] No such file: /data/tv/ha-tv-token')).toMatch(/Home Assistant token/);
    expect(plainError('10.0.0.5:5555 is unauthorized: press Allow on the TV, then retry')).toMatch(/accept on the TV/);
    expect(plainError('The TV did not answer: adb shell timed out')).toMatch(/stopped answering/);
    expect(plainError('pairing failed: Wrong password')).toMatch(/did not accept that code/);
  });
});

describe('adding a TV, a step at a time', () => {
  it('can start as a copy of a TV already set up', async () => {
    mocks.listTvs.mockResolvedValue([{ id: 'office', name: 'Office TV' } as TvInfo]);
    render(<AddTv onAdded={vi.fn()} />);
    const room = screen.getByRole('combobox', { name: 'Room' }) as HTMLSelectElement;
    await waitFor(() => expect(room.value).toBe('office'));
    fireEvent.change(room, { target: { value: 'bedroom' } });
    const from = (await screen.findByRole('combobox', { name: /Start from/ })) as HTMLSelectElement;
    fireEvent.change(from, { target: { value: 'office' } });
    next();
    await waitFor(() =>
      expect(mocks.createTv).toHaveBeenCalledWith({ id: 'bedroom', room: 'bedroom', name: 'The bedroom TV', copy_from: 'office' }),
    );
  });

  it('creates the TV in the picked room, then asks which kind of TV it is', async () => {
    const onAdded = vi.fn();
    render(<AddTv onAdded={onAdded} />);
    const room = screen.getByRole('combobox', { name: 'Room' }) as HTMLSelectElement;
    await waitFor(() => expect(room.value).toBe('office'));
    fireEvent.change(room, { target: { value: 'bedroom' } });
    expect((screen.getByRole('textbox', { name: 'Name' }) as HTMLInputElement).value).toBe('The bedroom TV');
    next();
    await waitFor(() =>
      expect(mocks.createTv).toHaveBeenCalledWith({ id: 'bedroom', room: 'bedroom', name: 'The bedroom TV' }),
    );
    expect(await screen.findByRole('heading', { name: 'Which TV is it?' })).toBeTruthy();
    expect(onAdded).toHaveBeenCalled();
    // The device token is not a thing the guide asks anyone to handle: install hands the TV its own.
    expect(screen.queryByText('not-shown')).toBeNull();
    // Nothing picked, nothing to go on with; and no Back into adding it twice.
    expect((screen.getByRole('button', { name: 'Next' }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.queryByRole('button', { name: 'Back' })).toBeNull();
  });

  it('says plainly when the room already has a TV', async () => {
    mocks.createTv.mockRejectedValue(new ApiError('exists', 409, {}));
    render(<AddTv onAdded={vi.fn()} />);
    await waitFor(() => expect((screen.getByRole('combobox', { name: 'Room' }) as HTMLSelectElement).value).toBe('office'));
    next();
    expect(await screen.findByText(/already a TV in Office/)).toBeTruthy();
  });

  it("walks a Shield through its own menus to Network debugging and its IP address", async () => {
    render(<TvSetup tv={NEW_TV} />);
    fireEvent.click(screen.getByRole('radio', { name: /NVIDIA Shield/ }));
    next();
    expect(screen.getByRole('heading', { name: 'Turn on Developer options' })).toBeTruthy();
    expect(screen.getByText('Settings → Device Preferences → About')).toBeTruthy();
    expect(screen.getByText('Build')).toBeTruthy();
    next();
    expect(screen.getByRole('heading', { name: 'Turn on Network debugging' })).toBeTruthy();
    expect(screen.getByText('Network debugging')).toBeTruthy();
    expect(screen.queryByLabelText('Wi-Fi pairing code')).toBeNull();
    next();
    expect(screen.getByText('Settings → Network & Internet')).toBeTruthy();
    const address = screen.getByRole('textbox', { name: 'IP address' });
    fireEvent.change(address, { target: { value: 'not an address' } });
    expect((screen.getByRole('button', { name: 'Next' }) as HTMLButtonElement).disabled).toBe(true);
    // A Shield's port is always 5555; nobody types it.
    mocks.adbCheck.mockResolvedValue(READY);
    fireEvent.change(address, { target: { value: '10.0.0.5' } });
    next();
    await waitFor(() => expect(mocks.adbCheck).toHaveBeenCalledWith('office', { ip: '10.0.0.5', port: 5555 }));
  });

  it('pairs a Google TV with its code, then connects on the port its Wireless debugging screen shows', async () => {
    mocks.adbPair.mockResolvedValue({ paired: true });
    render(<TvSetup tv={NEW_TV} />);
    fireEvent.click(screen.getByRole('radio', { name: /Google TV/ }));
    next();
    expect(screen.getByText('Settings → System → About')).toBeTruthy();
    expect(screen.getByText('Android TV OS build')).toBeTruthy();
    next();
    expect(screen.getByRole('heading', { name: 'Turn on Wireless debugging and pair' })).toBeTruthy();
    // Not until it is paired.
    expect((screen.getByRole('button', { name: 'Next' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByRole('textbox', { name: 'IP address & Port' }), { target: { value: '10.0.0.7:41234' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Wi-Fi pairing code' }), { target: { value: '12 34 56' } });
    fireEvent.click(screen.getByRole('button', { name: 'Pair' }));
    await waitFor(() =>
      expect(mocks.adbPair).toHaveBeenCalledWith('office', { ip: '10.0.0.7', pair_port: 41234, code: '123456' }),
    );
    expect(await screen.findByText(/Paired\./)).toBeTruthy();
    next();
    expect(screen.getByRole('heading', { name: "Find the TV's IP address & Port" })).toBeTruthy();
    const address = screen.getByRole('textbox', { name: /^IP address & Port/ }) as HTMLInputElement;
    // The pairing's IP is carried over; the connect port is the TV's to say.
    expect(address.value).toBe('10.0.0.7');
    expect((screen.getByRole('button', { name: 'Next' }) as HTMLButtonElement).disabled).toBe(true);
    mocks.adbCheck.mockResolvedValue({ ...READY, target: '10.0.0.7:37123', model: 'Google TV Streamer' });
    fireEvent.change(address, { target: { value: '10.0.0.7:37123' } });
    next();
    expect(await screen.findByText(/Google TV Streamer/)).toBeTruthy();
    expect(mocks.adbCheck).toHaveBeenCalledWith('office', { ip: '10.0.0.7', port: 37123 });
  });

  it('says what the TV did when it refuses the pairing code', async () => {
    mocks.adbPair.mockRejectedValue(new ApiError('pairing with 10.0.0.7:41234 failed: Wrong password', 409, {}));
    render(<TvSetup tv={NEW_TV} />);
    fireEvent.click(screen.getByRole('radio', { name: /Google TV/ }));
    next();
    next();
    fireEvent.change(screen.getByRole('textbox', { name: 'IP address & Port' }), { target: { value: '10.0.0.7:41234' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Wi-Fi pairing code' }), { target: { value: '123456' } });
    fireEvent.click(screen.getByRole('button', { name: 'Pair' }));
    expect(await screen.findByText(/did not accept that code/)).toBeTruthy();
    expect((screen.getByRole('button', { name: 'Next' }) as HTMLButtonElement).disabled).toBe(true);
  });
});

describe('connecting', () => {
  it('says where the TV stands as it changes, and stops asking once it is ready', async () => {
    vi.useFakeTimers();
    mocks.adbCheck
      .mockResolvedValueOnce({ state: 'unreachable', target: '10.0.0.5:5555' })
      .mockResolvedValueOnce({ state: 'unauthorized', target: '10.0.0.5:5555' })
      .mockResolvedValueOnce({ state: 'offline', target: '10.0.0.5:5555' })
      .mockResolvedValue(READY);
    render(<TvSetup tv={SHIELD} />);
    expect(screen.getByRole('heading', { name: 'Connect to the TV' })).toBeTruthy();
    await flush();
    expect(screen.getByText("Can't reach the TV yet.")).toBeTruthy();
    expect(screen.getByText(/Network debugging is still on/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Next' })).toBeNull();

    await wait(CHECK_MS);
    expect(screen.getByText('Waiting for you to accept on the TV.')).toBeTruthy();
    expect(screen.getByText(/Tick "Always allow from this computer", then press OK/)).toBeTruthy();

    await wait(CHECK_MS);
    expect(screen.getByText(/getting ready/)).toBeTruthy();

    await wait(CHECK_MS);
    expect(screen.getByText('Connected')).toBeTruthy();
    expect(screen.getByText(/SHIELD Android TV/)).toBeTruthy();
    expect(mocks.adbCheck).toHaveBeenCalledTimes(4);
    await wait(CHECK_MS * 5);
    expect(mocks.adbCheck).toHaveBeenCalledTimes(4);
    expect((screen.getByRole('button', { name: 'Next' }) as HTMLButtonElement).disabled).toBe(false);
  });

  it('stops asking when the step goes away', async () => {
    vi.useFakeTimers();
    mocks.adbCheck.mockResolvedValue({ state: 'unreachable', target: '10.0.0.5:5555' });
    const { unmount } = render(<TvSetup tv={SHIELD} />);
    await flush();
    await wait(CHECK_MS);
    expect(mocks.adbCheck).toHaveBeenCalledTimes(2);
    unmount();
    await wait(CHECK_MS * 5);
    expect(mocks.adbCheck).toHaveBeenCalledTimes(2);
  });

  it('stops asking on Back, too', async () => {
    vi.useFakeTimers();
    mocks.adbCheck.mockResolvedValue({ state: 'unauthorized', target: '10.0.0.5:5555' });
    render(<TvSetup tv={SHIELD} />);
    await flush();
    fireEvent.click(screen.getByRole('button', { name: 'Back' }));
    const calls = mocks.adbCheck.mock.calls.length;
    await wait(CHECK_MS * 5);
    expect(mocks.adbCheck).toHaveBeenCalledTimes(calls);
  });

  it('gives up politely after a few minutes, and tries again when asked', async () => {
    vi.useFakeTimers();
    mocks.adbCheck.mockResolvedValue({ state: 'unreachable', target: '10.0.0.5:5555' });
    render(<TvSetup tv={SHIELD} />);
    await flush();
    await wait(PATIENCE_MS + CHECK_MS);
    expect(screen.getByText(/did not answer for a few minutes/)).toBeTruthy();
    const calls = mocks.adbCheck.mock.calls.length;
    await wait(CHECK_MS * 5);
    expect(mocks.adbCheck).toHaveBeenCalledTimes(calls);

    mocks.adbCheck.mockResolvedValue(READY);
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    await flush();
    expect(screen.getByText('Connected')).toBeTruthy();
  });

  it('keeps going through a server error and says it plainly', async () => {
    vi.useFakeTimers();
    mocks.adbCheck
      .mockRejectedValueOnce(new ApiError('The TV did not answer: adb shell timed out', 502, {}))
      .mockResolvedValue(READY);
    render(<TvSetup tv={SHIELD} />);
    await flush();
    expect(screen.getByText(/stopped answering/)).toBeTruthy();
    await wait(CHECK_MS);
    expect(screen.getByText('Connected')).toBeTruthy();
  });
});

describe('after connecting', () => {
  const connected = async () => {
    mocks.adbCheck.mockResolvedValue(READY);
    render(<TvSetup tv={SHIELD} />);
    await waitFor(() => expect(screen.getByText('Connected')).toBeTruthy());
    next();
  };

  it('turns the 7-day timeout off from here', async () => {
    mocks.adbKeepAuthorized.mockResolvedValue({ keeps_authorization: true });
    await connected();
    expect(screen.getByRole('heading', { name: 'Keep the connection' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Keep it connected' }));
    expect(await screen.findByText('The TV will remember this computer.')).toBeTruthy();
    expect(mocks.adbKeepAuthorized).toHaveBeenCalledWith('office', { ip: '10.0.0.5', port: 5555 });
  });

  it('says where the setting is when the TV will not take it from here', async () => {
    mocks.adbKeepAuthorized.mockResolvedValue({ keeps_authorization: false });
    await connected();
    fireEvent.click(screen.getByRole('button', { name: 'Keep it connected' }));
    expect(await screen.findByText('Disable adb authorization timeout')).toBeTruthy();
    // Optional: it can be skipped.
    fireEvent.click(screen.getByRole('button', { name: 'Skip' }));
    expect(screen.getByRole('heading', { name: 'Install Homeframe' })).toBeTruthy();
  });

  it('says nothing needs doing when the TV already keeps it', async () => {
    mocks.adbCheck.mockResolvedValue({ ...READY, keeps_authorization: true });
    render(<TvSetup tv={SHIELD} />);
    await waitFor(() => expect(screen.getByText('Connected')).toBeTruthy());
    next();
    expect(screen.getByText('The TV will remember this computer.')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Keep it connected' })).toBeNull();
  });

  it('installs in order, says a failure plainly, and waits for the first check-in', async () => {
    mocks.adbKeepAuthorized.mockResolvedValue({ keeps_authorization: true });
    mocks.adb
      .mockResolvedValueOnce({})
      .mockRejectedValueOnce(new ApiError('no APK uploaded', 400, {}));
    await connected();
    fireEvent.click(screen.getByRole('button', { name: 'Skip' }));
    fireEvent.click(screen.getByRole('button', { name: 'Install' }));
    expect(await screen.findByText(/has not been uploaded to this server yet/)).toBeTruthy();
    expect(mocks.adb.mock.calls.map((call) => call[1])).toEqual(['discover', 'deploy']);

    mocks.adb.mockReset().mockResolvedValue({});
    mocks.getTv
      .mockResolvedValueOnce({ ...SHIELD, online: false })
      .mockResolvedValue({ ...SHIELD, online: true, app_version: '1.5.0' });
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    await waitFor(() =>
      expect(mocks.adb.mock.calls.map((call) => call[1])).toEqual(['discover', 'deploy', 'make-default']),
    );
    expect(mocks.adb).toHaveBeenCalledWith('office', 'deploy', { ip: '10.0.0.5', port: 5555 });
    expect(await screen.findByRole('heading', { name: 'Waiting for the TV to check in' })).toBeTruthy();
    expect(await screen.findByRole('heading', { name: 'Office TV is set up' }, { timeout: 8000 })).toBeTruthy();
    expect(screen.getByText(/Homeframe 1\.5\.0 is running/)).toBeTruthy();
    // Finished: nothing left to resume.
    expect(window.localStorage.getItem('hda-tv-setup:office')).toBeNull();
  });
});

describe('resuming', () => {
  it('picks up where this browser left the TV', () => {
    window.localStorage.setItem('hda-tv-setup:office', JSON.stringify({ step: 'address', device: 'google', address: '10.0.0.7:37123' }));
    render(<TvSetup tv={NEW_TV} />);
    expect(screen.getByRole('heading', { name: "Find the TV's IP address & Port" })).toBeTruthy();
    expect((screen.getByRole('textbox', { name: /^IP address & Port/ }) as HTMLInputElement).value).toBe('10.0.0.7:37123');
  });

  it('starts a TV never reached at the device step, with a way out', () => {
    const onClose = vi.fn();
    render(<TvSetup tv={NEW_TV} onClose={onClose} />);
    expect(screen.getByRole('heading', { name: 'Which TV is it?' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Back' }));
    expect(onClose).toHaveBeenCalled();
  });

  it('remembers the progress as it goes', () => {
    render(<TvSetup tv={NEW_TV} />);
    fireEvent.click(screen.getByRole('radio', { name: /Google TV/ }));
    next();
    expect(JSON.parse(window.localStorage.getItem('hda-tv-setup:office') ?? '{}')).toMatchObject({
      step: 'developer', device: 'google',
    });
  });
});
