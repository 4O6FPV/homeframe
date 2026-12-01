/**
 * The guided setup — the contracts a first-run flow gets wrong.
 *
 * It resumes where the server says it was; Home Assistant's Next stays off
 * until a connection has passed its test and been saved, while Skip on an
 * optional step works even after a failed test; starting over clears the
 * place and nothing else; and every way an HA test fails is said in words,
 * never as the exception text behind it.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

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
      getSetupProgress: vi.fn(),
      saveSetupProgress: vi.fn(),
      resetSetupProgress: vi.fn(),
      getRoomImport: vi.fn(),
      saveRoomImport: vi.fn(),
      makeStarterBoards: vi.fn(),
      getHave: vi.fn(),
      saveHave: vi.fn(),
      haStatus: vi.fn(),
      getHaConnection: vi.fn(),
      discoverHa: vi.fn(),
      testHa: vi.fn(),
      saveHa: vi.fn(),
      forgetHa: vi.fn(),
      getFrigate: vi.fn(),
      saveFrigate: vi.fn(),
      forgetFrigate: vi.fn(),
      listCameras: vi.fn(),
      getImmich: vi.fn(),
      saveImmich: vi.fn(),
      forgetImmich: vi.fn(),
      getOverseerr: vi.fn(),
      getMusic: vi.fn(),
      getMqtt: vi.fn(),
      forgetMqtt: vi.fn(),
      getMealie: vi.fn(),
      listRooms: vi.fn(),
      listPeople: vi.fn(),
      listUsers: vi.fn(),
      me: vi.fn(),
      standalone: vi.fn(),
      setStandaloneMode: vi.fn(),
    },
  };
});

// The Pictures step is the Pictures page, which reads albums from the TV hub.
vi.mock('../tvhub', () => ({
  tvHub: {
    listAlbums: vi.fn(async () => []),
    immichStatus: vi.fn(async () => ({ configured: false })),
    immichAlbums: vi.fn(async () => []),
    getSeasons: vi.fn(async () => ({ plex: { configured: false, has_token: false, base_url: '' }, library: { items: 0, movies: 0, scanned_at: null, error: null } })),
  },
}));

vi.mock('qrcode', () => ({ default: { toCanvas: vi.fn(async () => undefined) } }));

import { api, ApiError, type SetupProgress } from '../api';
import { registerCatalog } from '../../src/core/i18n.js';
import adminWords from '../../src/i18n/en/admin.json';
import { haProblem } from './Connections';
import { plainError, SetupGuide } from './SetupGuide';

const mocked = api as unknown as Record<keyof typeof api, ReturnType<typeof vi.fn>>;
registerCatalog('en', adminWords);

const HAVE = {
  items: [
    { id: 'cameras', detected: true, chosen: true, features: ['cameras'], steps: ['frigate'] },
    { id: 'plex', detected: false, chosen: false, features: ['watch_on_tv'], steps: ['media'] },
    { id: 'music', detected: false, chosen: false, features: ['music'], steps: ['music'] },
    { id: 'photos', detected: false, chosen: false, features: [], steps: ['immich'] },
    { id: 'recipes', detected: false, chosen: false, features: ['recipes'], steps: ['mealie'] },
  ],
  basics: [{ id: 'lights', count: 12 }],
  saved: false,
  steps: ['frigate'],
};

/** The standalone record (backend api/standalone.py) in a given mode. */
function SOLO(mode: 'unset' | 'standalone' | 'full') {
  return {
    mode, effective_mode: mode === 'standalone' ? 'standalone' : 'full', ha_configured: false,
    calendars: [], weather: null, countdowns: [],
    lists: [{ id: 'shopping', name: 'Shopping', kind: 'shopping', entity_id: 'todo.homeframe_shopping', open: 0 }],
  };
}

function progress(patch: Partial<SetupProgress> = {}): SetupProgress {
  return { current_step: 'welcome', steps: {}, started_at: null, updated_at: null, finished_at: null, ...patch };
}

beforeEach(() => {
  mocked.makeStarterBoards.mockResolvedValue({ made: [], skipped: [] });
  mocked.getHave.mockResolvedValue(HAVE);
  mocked.saveHave.mockResolvedValue({ chosen: ['cameras'], turned_on: ['cameras'], steps: ['frigate'] });
  mocked.getSetupProgress.mockResolvedValue(progress());
  mocked.saveSetupProgress.mockImplementation(async (patch: { current_step?: string }) =>
    progress({ current_step: (patch.current_step ?? 'welcome') as SetupProgress['current_step'] }));
  mocked.resetSetupProgress.mockResolvedValue(progress());
  mocked.haStatus.mockResolvedValue({ configured: false, connected: false, state: 'idle', ha_version: null });
  mocked.standalone.mockResolvedValue(SOLO('unset'));
  mocked.setStandaloneMode.mockImplementation(async (mode: 'standalone' | 'full') => SOLO(mode));
  mocked.getHaConnection.mockResolvedValue({ configured: false, base_url: null, token_set: false, verified: false });
  mocked.getFrigate.mockResolvedValue({ configured: false, base_url: null, credentials_set: false, verified: false });
  mocked.getImmich.mockResolvedValue({ configured: false, base_url: '', verified: false, has_api_key: false });
  mocked.getOverseerr.mockResolvedValue({ configured: false, base_url: '', has_api_key: false, verified: false });
  mocked.getMusic.mockResolvedValue({ configured: false, base_url: '', verified: false, has_token: false });
  mocked.getMqtt.mockResolvedValue({ configured: false, connected: false, connection: null });
  mocked.getMealie.mockResolvedValue({ configured: false, base_url: '', has_token: false });
  mocked.listRooms.mockResolvedValue({ rooms: [] });
});

afterEach(() => {
  vi.restoreAllMocks();
  for (const fn of Object.values(mocked)) fn.mockReset();
});

const heading = () => screen.getByRole('heading', { level: 3 });
const button = (name: string | RegExp) => screen.getByRole('button', { name }) as HTMLButtonElement;
const haSection = () => screen.getByRole('region', { name: 'Home Assistant' });

async function fillHa(url = 'http://ha.local:8123', token = 'tok') {
  await waitFor(() => expect(mocked.getHaConnection).toHaveBeenCalled());
  fireEvent.change(within(haSection()).getByLabelText(/Address/), { target: { value: url } });
  // The token is the fallback to signing in with Home Assistant.
  fireEvent.click(within(haSection()).getByRole('button', { name: 'Use a long-lived token instead' }));
  fireEvent.change(within(haSection()).getByLabelText(/Long-lived access token/), { target: { value: token } });
}

describe('resuming', () => {
  it('opens on the step the server saved, not on Welcome', async () => {
    mocked.getSetupProgress.mockResolvedValue(progress({
      current_step: 'immich',
      started_at: '2026-10-30T10:00:00+00:00',
      steps: { welcome: { state: 'done', at: 'x' }, ha: { state: 'done', at: 'x' }, frigate: { state: 'skipped', at: 'x' } },
    }));
    render(<SetupGuide />);
    await waitFor(() => expect(heading().textContent).toMatch(/^Immich/));
    // The Immich section is the Connections page's own.
    expect(screen.getByRole('region', { name: 'Immich' })).toBeTruthy();
    // The step list says where this is.
    const current = screen.getByRole('button', { name: /Connections/ });
    expect(current.getAttribute('aria-current')).toBe('step');
    expect(heading().textContent).toMatch(/2 of 6/);
  });

  it('still opens, from the top, when the saved place cannot be read', async () => {
    mocked.getSetupProgress.mockRejectedValue(new ApiError('boom', 500));
    render(<SetupGuide />);
    await waitFor(() => expect(heading().textContent).toBe('Welcome'));
    expect(screen.getByText(/Could not load your saved place/).textContent).toMatch(/server ran into a problem/);
  });

  it('saves the place on every move, marking the step being left', async () => {
    render(<SetupGuide />);
    await waitFor(() => expect(heading().textContent).toBe('Welcome'));
    fireEvent.click(button('Start'));
    await waitFor(() => expect(heading().textContent).toBe('Home Assistant'));
    expect(mocked.saveSetupProgress).toHaveBeenCalledWith({ current_step: 'ha', steps: { welcome: 'done' } });
  });
});

describe('as a Home Assistant add-on', () => {
  beforeEach(() => {
    mocked.getHaConnection.mockResolvedValue({ configured: true, base_url: 'http://supervisor', token_set: true, verified: true, via: 'addon' });
    mocked.haStatus.mockResolvedValue({ configured: true, connected: true, state: 'connected', ha_version: '2026.10.1' });
    // The server marks the step done itself.
    mocked.getSetupProgress.mockResolvedValue(progress({ steps: { ha: { state: 'done', at: 'x' } } }));
    mocked.getRoomImport.mockResolvedValue({ areas: [], registry_synced: true });
  });

  it('Start passes over Home Assistant to Rooms, which shows as done', async () => {
    render(<SetupGuide />);
    await waitFor(() => expect(mocked.getHaConnection).toHaveBeenCalled());
    expect(screen.getByRole('button', { name: /Home Assistant/ }).textContent).toMatch(/\(done\)/);
    fireEvent.click(button('Start'));
    await waitFor(() => expect(heading().textContent).toBe('Rooms'));
    expect(mocked.saveSetupProgress).toHaveBeenCalledWith({ current_step: 'rooms', steps: { welcome: 'done' } });
  });

  it('still opens from the step list, with nothing to fill in', async () => {
    render(<SetupGuide />);
    await waitFor(() => expect(heading().textContent).toBe('Welcome'));
    fireEvent.click(screen.getByRole('button', { name: /Home Assistant/ }));
    await waitFor(() => expect(heading().textContent).toBe('Home Assistant'));
    await waitFor(() => expect(haSection().textContent).toMatch(/Connected through the Home Assistant add-on/));
    expect(screen.queryByText(/long-lived access token/)).toBeNull();
    expect(button('Next').disabled).toBe(false);
  });
});

describe('the Home Assistant step', () => {
  beforeEach(() => {
    mocked.getSetupProgress.mockResolvedValue(progress({ current_step: 'ha' }));
  });

  it('keeps Next off until the connection has passed its test and been saved', async () => {
    mocked.testHa.mockResolvedValue({ ok: true, ha_version: '2026.10.1', areas: 14, people: 2 });
    mocked.saveHa.mockResolvedValue({ ok: true, ha_version: '2026.10.1' });
    mocked.getRoomImport.mockResolvedValue({ areas: [], registry_synced: true });
    render(<SetupGuide />);
    await waitFor(() => expect(heading().textContent).toBe('Home Assistant'));
    expect(button('Next').disabled).toBe(true);
    // Home Assistant is the one step without a Skip.
    expect(screen.queryByRole('button', { name: 'Skip' })).toBeNull();

    await fillHa();
    expect(button('Next').disabled).toBe(true);
    fireEvent.click(within(haSection()).getByRole('button', { name: 'Test' }));
    await waitFor(() => expect(within(haSection()).getByRole('status').textContent)
      .toBe('Connected to Home Assistant 2026.10.1, 14 areas, 2 people. Save to keep it.'));
    expect(button('Next').disabled).toBe(true);

    fireEvent.click(within(haSection()).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(button('Next').disabled).toBe(false));
    expect(mocked.saveHa).toHaveBeenCalledWith('http://ha.local:8123', 'tok');
    fireEvent.click(button('Next'));
    await waitFor(() => expect(heading().textContent).toBe('Rooms'));
  });

  it('lets an already-connected house straight through', async () => {
    mocked.haStatus.mockResolvedValue({ configured: true, connected: true, state: 'connected', ha_version: '2026.10.1' });
    render(<SetupGuide />);
    await waitFor(() => expect(button('Next').disabled).toBe(false));
  });

  it('stays shut after a failed test', async () => {
    mocked.testHa.mockResolvedValue({ ok: false, reason: 'auth', error: 'Invalid access token' });
    render(<SetupGuide />);
    await fillHa();
    fireEvent.click(within(haSection()).getByRole('button', { name: 'Test' }));
    await waitFor(() => expect(within(haSection()).getByRole('alert').textContent).toMatch(/turned the token down/));
    expect(button('Next').disabled).toBe(true);
    expect((within(haSection()).getByRole('button', { name: 'Save' }) as HTMLButtonElement).disabled).toBe(true);
  });

  const RAW = 'Could not reach Home Assistant: [Errno 111] Connect call failed (\'10.0.0.2\', 8123)';
  it.each([
    ['invalid_url', /does not look right/],
    ['not_ha', /not Home Assistant/],
    ['unreachable', /Could not reach Home Assistant at that address/],
    ['timeout', /did not answer in time/],
    ['ssl', /secure \(https\) connection failed/],
    ['auth', /turned the token down/],
    ['unknown', /Could not connect to Home Assistant/],
  ] as const)('says a %s failure in plain words, never the raw error', async (reason, words) => {
    mocked.testHa.mockResolvedValue({ ok: false, reason, error: RAW });
    render(<SetupGuide />);
    await fillHa();
    fireEvent.click(within(haSection()).getByRole('button', { name: 'Test' }));
    const line = await within(haSection()).findByRole('alert');
    await waitFor(() => expect(line.textContent).toMatch(words));
    expect(line.textContent).not.toMatch(/Errno|Connect call failed/);
    expect(haProblem({ reason })).toMatch(words);
  });
});

describe('optional steps', () => {
  it('Skip works on an optional step even after its test failed', async () => {
    mocked.getSetupProgress.mockResolvedValue(progress({ current_step: 'frigate' }));
    mocked.saveFrigate.mockResolvedValue({ ok: false, error: 'Connection refused' });
    render(<SetupGuide />);
    await waitFor(() => expect(heading().textContent).toMatch(/^Frigate/));
    const frigate = screen.getByRole('region', { name: 'Frigate' });
    fireEvent.change(within(frigate).getByLabelText(/Address/), { target: { value: 'http://frigate.local:5000' } });
    fireEvent.click(within(frigate).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(within(frigate).getByRole('alert').textContent).toMatch(/Connection refused/));

    fireEvent.click(button('Skip'));
    await waitFor(() => expect(heading().textContent).toMatch(/^Immich/));
    expect(mocked.saveSetupProgress).toHaveBeenCalledWith({ current_step: 'immich', steps: { frigate: 'skipped' } });
  });

  it('every step after Home Assistant but Done offers Skip', async () => {
    for (const step of ['rooms', 'people', 'have', 'frigate', 'immich', 'media', 'music', 'mqtt', 'mealie', 'pictures', 'screen'] as const) {
      mocked.getSetupProgress.mockResolvedValue(progress({ current_step: step }));
      mocked.getRoomImport.mockResolvedValue({ areas: [], registry_synced: true });
      mocked.listPeople.mockResolvedValue({ people: [] });
      mocked.listUsers.mockResolvedValue({ users: [] });
      mocked.me.mockResolvedValue({ user: { id: 'alex', name: 'Alex', role: 'admin', must_change_password: false } });
      const { unmount } = render(<SetupGuide />);
      await waitFor(() => expect(screen.getByRole('button', { name: 'Skip' })).toBeTruthy());
      unmount();
    }
  });

  it('First screen makes no board silently: a room gets its starter when a screen goes in it', async () => {
    mocked.getSetupProgress.mockResolvedValue(progress({ current_step: 'screen' }));
    render(<SetupGuide />);
    expect(await screen.findByText(/shows you a starter board for it/)).toBeTruthy();
    expect(mocked.makeStarterBoards).not.toHaveBeenCalled();
  });

  it('What do you have? ticks what was found, saves on Next and asks only for what was ticked', async () => {
    mocked.getSetupProgress.mockResolvedValue(progress({ current_step: 'have' }));
    render(<SetupGuide />);
    const cameras = await screen.findByRole('checkbox', { name: /Cameras with Frigate/ }) as HTMLInputElement;
    expect(cameras.checked).toBe(true);
    expect((screen.getByRole('checkbox', { name: /Plex/ }) as HTMLInputElement).checked).toBe(false);
    expect(screen.getByText('12 lights')).toBeTruthy();
    fireEvent.click(button('Next'));
    await waitFor(() => expect(mocked.saveHave).toHaveBeenCalledWith(['cameras']));
    await waitFor(() => expect(heading().textContent).toMatch(/^Frigate/));
    // Frigate's Next passes over the connections nobody ticked (and MQTT, which
    // this Home Assistant has no broker for), to Pictures.
    fireEvent.click(button('Next'));
    await waitFor(() => expect(heading().textContent).toMatch(/^Pictures/));
  });

  it('can revisit an earlier step from the step list', async () => {
    mocked.getSetupProgress.mockResolvedValue(progress({ current_step: 'mqtt' }));
    render(<SetupGuide />);
    await waitFor(() => expect(heading().textContent).toMatch(/^MQTT/));
    fireEvent.click(screen.getByRole('button', { name: /Home Assistant/ }));
    await waitFor(() => expect(heading().textContent).toBe('Home Assistant'));
    expect(mocked.saveSetupProgress).toHaveBeenLastCalledWith({ current_step: 'ha' });
  });

  it('Rooms: unticking an area saves at once and says why a room with a screen stays', async () => {
    mocked.getSetupProgress.mockResolvedValue(progress({ current_step: 'rooms' }));
    mocked.getRoomImport.mockResolvedValue({
      areas: [
        { id: 'kitchen', name: 'Kitchen', is_room: true, skipped: false },
        { id: 'office', name: 'Office', is_room: true, skipped: false },
      ],
      registry_synced: true,
    });
    mocked.saveRoomImport.mockResolvedValue({
      areas: [
        { id: 'kitchen', name: 'Kitchen', is_room: true, skipped: false },
        { id: 'office', name: 'Office', is_room: true, skipped: false },
      ],
      added: [], removed: [], kept: [{ id: 'office', name: 'Office', screens: ['Office tablet'] }],
    });
    render(<SetupGuide />);
    const office = await screen.findByLabelText('Office');
    fireEvent.click(office);
    await waitFor(() => expect(mocked.saveRoomImport).toHaveBeenCalledWith(['kitchen']));
    await waitFor(() => expect(screen.getByText(/Office stays: Office tablet is in it\./)).toBeTruthy());
  });
});

describe('starting over', () => {
  it('clears the place, keeps every connection, and asks first', async () => {
    mocked.getSetupProgress.mockResolvedValue(progress({
      current_step: 'pictures', started_at: 'x',
      steps: { ha: { state: 'done', at: 'x' }, frigate: { state: 'skipped', at: 'x' } },
    }));
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    render(<SetupGuide />);
    await waitFor(() => expect(heading().textContent).toBe('Pictures'));

    fireEvent.click(button('Start setup over'));
    await waitFor(() => expect(confirm).toHaveBeenCalled());
    expect(confirm.mock.calls[0]![0]).toMatch(/stays exactly as it is/);
    expect(mocked.resetSetupProgress).not.toHaveBeenCalled();

    confirm.mockReturnValue(true);
    fireEvent.click(button('Start setup over'));
    await waitFor(() => expect(heading().textContent).toBe('Welcome'));
    expect(mocked.resetSetupProgress).toHaveBeenCalledTimes(1);
    for (const forget of ['forgetHa', 'forgetFrigate', 'forgetImmich', 'forgetMqtt'] as const) {
      expect(mocked[forget]).not.toHaveBeenCalled();
    }
    expect(screen.getByText(/saved connections are untouched/)).toBeTruthy();
  });
});

describe('the summary', () => {
  it('says what is connected from the live records, and links what was skipped', async () => {
    mocked.getSetupProgress.mockResolvedValue(progress({
      current_step: 'done', started_at: 'x', finished_at: 'y',
      steps: { frigate: { state: 'skipped', at: 'x' }, immich: { state: 'done', at: 'x' }, rooms: { state: 'done', at: 'x' } },
    }));
    mocked.haStatus.mockResolvedValue({ configured: true, connected: true, state: 'connected', ha_version: '2026.10.1' });
    mocked.getMqtt.mockResolvedValue({ configured: true, connected: true, connection: null });
    render(<SetupGuide />);
    const summary = await screen.findByRole('list', { name: 'Setup summary' });
    const row = (label: string) => within(summary).getByText(label).closest('li')!;
    expect(row('Home Assistant').textContent).toMatch(/Connected/);
    expect(row('MQTT').textContent).toMatch(/Connected/);
    expect(row('Frigate').textContent).toMatch(/Skipped/);
    expect(within(row('Frigate')).getByRole('link', { name: 'Set up later' }).getAttribute('href')).toBe('#/settings');
    // Marked done but never connected: passed over, so not "Connected".
    expect(row('Immich').textContent).toMatch(/Not set up/);
    expect(row('Rooms').textContent).toMatch(/Done/);
  });
});

describe('plain errors', () => {
  it('passes the server’s own sentences and replaces everything else', () => {
    expect(plainError(new ApiError('Office tablet is in this room. Move it first.', 409)))
      .toBe('Office tablet is in this room. Move it first.');
    expect(plainError(new ApiError('Traceback (most recent call last):\n  File "x.py"', 400))).not.toMatch(/Traceback/);
    expect(plainError(new ApiError('[object Object]', 422))).toMatch(/not accepted/);
    expect(plainError(new ApiError('Internal Server Error', 500))).toMatch(/server ran into a problem/);
    expect(plainError(new ApiError('nope', 401))).toMatch(/signed out/);
    expect(plainError(new TypeError('Failed to fetch'))).toMatch(/Could not reach the server/);
  });
});

describe('without Home Assistant', () => {
  beforeEach(() => {
    mocked.getSetupProgress.mockResolvedValue(progress({ current_step: 'ha' }));
    mocked.listPeople.mockResolvedValue({ people: [] });
  });

  it('No says what is lost, needs no connection, and asks for calendars and weather instead of rooms', async () => {
    render(<SetupGuide />);
    await waitFor(() => expect(heading().textContent).toBe('Home Assistant'));
    expect(button('Next').disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'No, not yet' }));
    await waitFor(() => expect(mocked.setStandaloneMode).toHaveBeenCalledWith('standalone'));
    expect(screen.getByText(/does a lot less/)).toBeTruthy();
    expect(screen.queryByText(/long-lived access token/)).toBeNull();
    await waitFor(() => expect(button('Next').disabled).toBe(false));
    fireEvent.click(button('Next'));
    // Rooms and People come from Home Assistant: passed over.
    await waitFor(() => expect(heading().textContent).toMatch(/What do you have/));
    fireEvent.click(button('Next'));
    await waitFor(() => expect(heading().textContent).toMatch(/^Calendars & weather/));
    expect(await screen.findByRole('textbox', { name: 'Your town' })).toBeTruthy();
  });

  it('a house that already answered No opens on its own steps', async () => {
    mocked.standalone.mockResolvedValue(SOLO('standalone'));
    render(<SetupGuide />);
    await waitFor(() => expect(button('Next').disabled).toBe(false));
    expect(screen.getByRole('button', { name: 'No, not yet' }).getAttribute('aria-pressed')).toBe('true');
    fireEvent.click(screen.getByRole('button', { name: 'Yes, connect it' }));
    await waitFor(() => expect(mocked.setStandaloneMode).toHaveBeenCalledWith('full'));
    expect(button('Next').disabled).toBe(true);
  });
});
