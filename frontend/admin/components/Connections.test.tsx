/**
 * Connections — the contracts a settings page gets wrong.
 *
 * Nothing is saved until it has been tested; a secret never comes back out;
 * forgetting a connection asks first and then really calls the server. The
 * chip in each section's head is the one place the state is said, so it is
 * pinned too.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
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
      getHaConnection: vi.fn(),
      startHaSignIn: vi.fn(),
      haStatus: vi.fn(),
      discoverHa: vi.fn(),
      testHa: vi.fn(),
      saveHa: vi.fn(),
      forgetHa: vi.fn(),
      getFrigate: vi.fn(),
      saveFrigate: vi.fn(),
      forgetFrigate: vi.fn(),
      listCameras: vi.fn(),
      getMqtt: vi.fn(),
      saveMqtt: vi.fn(),
      forgetMqtt: vi.fn(),
      getMusic: vi.fn(),
      saveMusic: vi.fn(),
      musicStatus: vi.fn(),
      forgetMusic: vi.fn(),
      getOverseerr: vi.fn(),
      saveOverseerr: vi.fn(),
      forgetOverseerr: vi.fn(),
      getWatchTargets: vi.fn(),
    },
  };
});

import { api } from '../api';
import { Frigate, HomeAssistant, Mqtt, MusicAssistant, Overseerr, WatchTargets } from './Connections';

const mocked = api as unknown as Record<keyof typeof api, ReturnType<typeof vi.fn>>;

beforeEach(() => {
  mocked.getHaConnection.mockResolvedValue({ configured: false, base_url: null, token_set: false, verified: false });
  mocked.haStatus.mockResolvedValue({ configured: false, connected: false, state: 'idle', ha_version: null });
  mocked.getFrigate.mockResolvedValue({ configured: false, base_url: null, credentials_set: false, verified: false });
  mocked.getMqtt.mockResolvedValue({ configured: false, connected: false, connection: null });
  mocked.getMusic.mockResolvedValue({ configured: false, base_url: null, verified: false });
  mocked.getOverseerr.mockResolvedValue({ configured: false, base_url: '', has_api_key: false, verified: false });
  mocked.getWatchTargets.mockResolvedValue({ targets: [] });
});

afterEach(() => {
  vi.restoreAllMocks();
  for (const fn of Object.values(mocked)) fn.mockReset();
});

const section = (title: string) =>
  screen.getByRole('region', { name: title });

describe('Home Assistant', () => {
  it('signs in with Home Assistant by default, and comes back to say how it went', async () => {
    mocked.startHaSignIn.mockResolvedValue({ authorize_url: 'http://ha.local:8123/auth/authorize?state=s' });
    const assign = vi.fn();
    vi.spyOn(window, 'location', 'get').mockReturnValue({ ...window.location, assign, search: '', hash: '', pathname: '/admin' } as Location);
    render(<HomeAssistant />);
    await waitFor(() => expect(mocked.getHaConnection).toHaveBeenCalled());
    fireEvent.change(screen.getByLabelText(/Address/), { target: { value: 'http://ha.local:8123' } });
    fireEvent.click(screen.getByRole('button', { name: 'Sign in with Home Assistant' }));
    await waitFor(() => expect(mocked.startHaSignIn).toHaveBeenCalledWith('http://ha.local:8123', 'settings'));
    await waitFor(() => expect(assign).toHaveBeenCalledWith('http://ha.local:8123/auth/authorize?state=s'));
  });

  it('says a sign-in that came back refused, in words', async () => {
    window.history.replaceState(null, '', '/admin?ha=not_admin#/settings');
    render(<HomeAssistant />);
    expect(await screen.findByText(/That Home Assistant user is not an administrator/)).toBeTruthy();
    // Read once, then gone from the address.
    expect(window.location.search).toBe('');
    window.history.replaceState(null, '', '/');
  });

  it('keeps Save quiet until the address and token in the fields have passed a test', async () => {
    mocked.testHa.mockResolvedValue({ ok: true, ha_version: '2026.8.1' });
    render(<HomeAssistant />);
    await waitFor(() => expect(mocked.getHaConnection).toHaveBeenCalled());
    // Signing in is the default; the token is the fallback, one press away.
    expect(screen.queryByLabelText(/Long-lived access token/)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Use a long-lived token instead' }));
    const save = screen.getByRole('button', { name: 'Save' });
    const test = screen.getByRole('button', { name: 'Test' });
    expect((save as HTMLButtonElement).disabled).toBe(true);
    expect((test as HTMLButtonElement).disabled).toBe(true);

    fireEvent.change(screen.getByLabelText(/Address/), { target: { value: 'http://ha.local:8123' } });
    fireEvent.change(screen.getByLabelText(/Long-lived access token/), { target: { value: 'tok' } });
    expect((test as HTMLButtonElement).disabled).toBe(false);
    expect((save as HTMLButtonElement).disabled).toBe(true);

    fireEvent.click(test);
    await waitFor(() => expect(screen.getByRole('status').textContent).toMatch(/2026\.8\.1/));
    expect(mocked.testHa).toHaveBeenCalledWith('http://ha.local:8123', 'tok');
    expect((save as HTMLButtonElement).disabled).toBe(false);

    // Editing the token after the test makes the evidence stale.
    fireEvent.change(screen.getByLabelText(/Long-lived access token/), { target: { value: 'tok2' } });
    expect((save as HTMLButtonElement).disabled).toBe(true);
  });

  it('says the state in a chip and never renders the stored token', async () => {
    mocked.getHaConnection.mockResolvedValue({ configured: true, base_url: 'http://ha.local:8123', token_set: true, verified: true, via: 'token' });
    mocked.haStatus.mockResolvedValue({ configured: true, connected: true, state: 'connected', ha_version: '2026.8.1' });
    render(<HomeAssistant />);
    await waitFor(() => expect(section('Home Assistant').textContent).toMatch(/Connected · Home Assistant 2026\.8\.1/));
    const token = (await screen.findByLabelText(/Long-lived access token/)) as HTMLInputElement;
    expect(token.type).toBe('password');
    expect(token.value).toBe('');
    expect(section('Home Assistant').textContent).toMatch(/A token is stored/);
  });

  it('reports a stored but down connection as an alert chip', async () => {
    mocked.getHaConnection.mockResolvedValue({ configured: true, base_url: 'http://ha.local:8123', token_set: true, verified: false });
    mocked.haStatus.mockResolvedValue({ configured: true, connected: false, state: 'down', ha_version: null });
    render(<HomeAssistant />);
    await waitFor(() => expect(section('Home Assistant').textContent).toMatch(/Configured, not connected/));
  });

  it('as an add-on, says it is connected through it and offers only Test', async () => {
    mocked.getHaConnection.mockResolvedValue({ configured: true, base_url: 'http://supervisor', token_set: true, verified: true, via: 'addon' });
    mocked.haStatus.mockResolvedValue({ configured: true, connected: true, state: 'connected', ha_version: '2026.10.1' });
    render(<HomeAssistant />);
    await waitFor(() => expect(section('Home Assistant').textContent).toMatch(/Connected through the Home Assistant add-on — nothing to set up/));
    expect(section('Home Assistant').textContent).toMatch(/Connected · Home Assistant 2026\.10\.1/);
    expect(screen.queryByLabelText(/Address/)).toBeNull();
    expect(screen.queryByLabelText(/Long-lived access token/)).toBeNull();
    for (const name of ['Find it', 'Save', 'Forget']) expect(screen.queryByRole('button', { name })).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Test' }));
    await waitFor(() => expect(section('Home Assistant').textContent).toMatch(/Connected to Home Assistant 2026\.10\.1\./));
    expect(mocked.testHa).not.toHaveBeenCalled();
  });

  it('forgets only after the confirm, and then really calls the server', async () => {
    mocked.getHaConnection.mockResolvedValue({ configured: true, base_url: 'http://ha.local:8123', token_set: true, verified: true });
    mocked.forgetHa.mockResolvedValue({ ok: true });
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    render(<HomeAssistant />);
    const forget = await screen.findByRole('button', { name: 'Forget' });
    fireEvent.click(forget);
    await waitFor(() => expect(confirm).toHaveBeenCalled());
    expect(mocked.forgetHa).not.toHaveBeenCalled();

    confirm.mockReturnValue(true);
    fireEvent.click(forget);
    await waitFor(() => expect(mocked.forgetHa).toHaveBeenCalled());
    await waitFor(() => expect(section('Home Assistant').textContent).toMatch(/Not configured/));
    expect(screen.queryByRole('button', { name: 'Forget' })).toBeNull();
  });

  it('offers every discovered instance as a chip that fills the address', async () => {
    mocked.discoverHa.mockResolvedValue({
      instances: [
        { name: 'Home', host: '10.0.0.2', port: 8123, addresses: [], base_url: 'http://10.0.0.2:8123', version: '2026.8' },
        { name: 'Garage', host: '10.0.0.3', port: 8123, addresses: [], base_url: 'http://10.0.0.3:8123', version: null },
      ],
    });
    render(<HomeAssistant />);
    fireEvent.click(await screen.findByRole('button', { name: 'Find it' }));
    await waitFor(() => expect(screen.getByRole('status').textContent).toMatch(/Found 2 instances/));
    fireEvent.click(screen.getByRole('button', { name: /10\.0\.0\.3/ }));
    expect((screen.getByLabelText(/Address/) as HTMLInputElement).value).toBe('http://10.0.0.3:8123');
  });
});

describe('Frigate', () => {
  it('saving tests, and an unreachable server is an error with the chip still alert', async () => {
    mocked.saveFrigate.mockResolvedValue({ ok: false, error: 'Connection refused' });
    render(<Frigate />);
    await waitFor(() => expect(mocked.getFrigate).toHaveBeenCalled());
    fireEvent.change(screen.getByLabelText(/Address/), { target: { value: 'http://127.0.0.1:9' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(screen.getByRole('alert').textContent).toMatch(/Connection refused/));
    expect(section('Frigate').textContent).toMatch(/Configured, not connected/);
  });

  it('counts the cameras as the evidence that it worked', async () => {
    mocked.saveFrigate.mockResolvedValue({ ok: true });
    mocked.listCameras.mockResolvedValue({ cameras: [{ name: 'a' }, { name: 'b' }, { name: 'c' }] });
    render(<Frigate />);
    await waitFor(() => expect(mocked.getFrigate).toHaveBeenCalled());
    fireEvent.change(screen.getByLabelText(/Address/), { target: { value: 'http://frigate.local:5000' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(screen.getByRole('status').textContent).toMatch(/3 cameras/));
    expect(section('Frigate').textContent).toMatch(/Connected · 3 cameras/);
  });

  it('forgets behind a confirm', async () => {
    mocked.getFrigate.mockResolvedValue({ configured: true, base_url: 'http://frigate.local:5000', credentials_set: true, verified: true });
    mocked.forgetFrigate.mockResolvedValue({ ok: true });
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    render(<Frigate />);
    fireEvent.click(await screen.findByRole('button', { name: 'Forget' }));
    await waitFor(() => expect(mocked.forgetFrigate).toHaveBeenCalled());
    await waitFor(() => expect(section('Frigate').textContent).toMatch(/Not configured/));
  });
});

describe('Frigate: go2rtc RTSP login', () => {
  const rtspPassword = () => screen.getByLabelText(/go2rtc RTSP password/) as HTMLInputElement;
  const rtspUsername = () => screen.getByLabelText(/go2rtc RTSP username/) as HTMLInputElement;

  it('sends nothing for it when untouched, so the stored login is kept', async () => {
    mocked.saveFrigate.mockResolvedValue({ ok: true });
    mocked.listCameras.mockResolvedValue({ cameras: [] });
    render(<Frigate />);
    await waitFor(() => expect(mocked.getFrigate).toHaveBeenCalled());
    fireEvent.change(screen.getByLabelText(/Address/), { target: { value: 'http://frigate.local:5000' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocked.saveFrigate).toHaveBeenCalled());
    const body = mocked.saveFrigate.mock.calls[0]?.[0];
    expect(body).not.toHaveProperty('rtsp_username');
    expect(body).not.toHaveProperty('rtsp_password');
  });

  it('sets a login, and the password field empties after', async () => {
    mocked.saveFrigate.mockResolvedValue({
      ok: true,
      connection: { configured: true, base_url: 'http://frigate.local:5000', credentials_set: false, verified: true, rtsp_auth: true, rtsp_username: 'viewer' },
    });
    mocked.listCameras.mockResolvedValue({ cameras: [] });
    render(<Frigate />);
    await waitFor(() => expect(mocked.getFrigate).toHaveBeenCalled());
    expect(screen.getByText(/go2rtc → rtsp → username\/password in Frigate's config/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText(/Address/), { target: { value: 'http://frigate.local:5000' } });
    fireEvent.change(rtspUsername(), { target: { value: 'viewer' } });
    fireEvent.change(rtspPassword(), { target: { value: 'test-rtsp-value' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocked.saveFrigate).toHaveBeenCalled());
    expect(mocked.saveFrigate.mock.calls[0]?.[0]).toMatchObject({ rtsp_username: 'viewer', rtsp_password: 'test-rtsp-value' });
    await waitFor(() => expect(rtspPassword().value).toBe(''));
    expect(screen.getByLabelText(/RTSP password \(change\)/)).toBeTruthy();
  });

  it('a stored login shows its username, never a password, and emptying both clears it', async () => {
    mocked.getFrigate.mockResolvedValue({
      configured: true, base_url: 'http://frigate.local:5000', credentials_set: false, verified: true, rtsp_auth: true, rtsp_username: 'viewer',
    });
    mocked.saveFrigate.mockResolvedValue({ ok: true });
    mocked.listCameras.mockResolvedValue({ cameras: [] });
    render(<Frigate />);
    await waitFor(() => expect(rtspUsername().value).toBe('viewer'));
    expect(rtspPassword().value).toBe('');
    expect(rtspPassword().placeholder).toBe('••••••••');
    fireEvent.change(rtspUsername(), { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocked.saveFrigate).toHaveBeenCalled());
    expect(mocked.saveFrigate.mock.calls[0]?.[0]).toMatchObject({ rtsp_username: '', rtsp_password: '' });
  });

  it('a password with no username cannot be saved', async () => {
    render(<Frigate />);
    await waitFor(() => expect(mocked.getFrigate).toHaveBeenCalled());
    fireEvent.change(screen.getByLabelText(/Address/), { target: { value: 'http://frigate.local:5000' } });
    fireEvent.change(rtspPassword(), { target: { value: 'test-rtsp-value' } });
    expect((screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/Give both an RTSP username and password/)).toBeTruthy();
  });
});

describe('Overseerr and Music Assistant', () => {
  it('forget calls the right endpoint for each', async () => {
    mocked.getOverseerr.mockResolvedValue({ configured: true, base_url: 'https://r.example', has_api_key: true, verified: true });
    mocked.getMusic.mockResolvedValue({ configured: true, base_url: 'http://music.local:8095', verified: true });
    mocked.forgetOverseerr.mockResolvedValue({ ok: true });
    mocked.forgetMusic.mockResolvedValue({ configured: false, base_url: null, verified: false });
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    render(
      <>
        <Overseerr />
        <MusicAssistant />
      </>,
    );
    const forgets = await screen.findAllByRole('button', { name: 'Forget' });
    expect(forgets).toHaveLength(2);
    fireEvent.click(forgets[0]!);
    await waitFor(() => expect(mocked.forgetOverseerr).toHaveBeenCalled());
    fireEvent.click(forgets[1]!);
    await waitFor(() => expect(mocked.forgetMusic).toHaveBeenCalled());
    expect(mocked.forgetHa).not.toHaveBeenCalled();
  });
});

describe('MQTT', () => {
  it('treats a saved but unanswering broker as an error, not a success', async () => {
    mocked.saveMqtt.mockResolvedValue({ ok: true, connected: false });
    render(<Mqtt />);
    await waitFor(() => expect(mocked.getMqtt).toHaveBeenCalled());
    fireEvent.change(screen.getByLabelText('Host'), { target: { value: '127.0.0.1' } });
    fireEvent.change(screen.getByLabelText('Port'), { target: { value: '9' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(screen.getByRole('alert').textContent).toMatch(/did not answer/));
    expect(mocked.saveMqtt).toHaveBeenCalledWith({
      host: '127.0.0.1', port: 9, username: undefined, password: undefined, tls: false, prefix: 'hadash',
    });
    expect(section('MQTT broker').textContent).toMatch(/Configured, not connected/);
  });

  it('forgets behind a confirm and goes back to not configured', async () => {
    mocked.getMqtt.mockResolvedValue({
      configured: true,
      connected: true,
      connection: { host: 'broker', port: 1883, username: 'u' },
    });
    mocked.forgetMqtt.mockResolvedValue({ ok: true });
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    render(<Mqtt />);
    await waitFor(() => expect(section('MQTT broker').textContent).toMatch(/Connected/));
    fireEvent.click(screen.getByRole('button', { name: 'Forget' }));
    await waitFor(() => expect(mocked.forgetMqtt).toHaveBeenCalled());
    await waitFor(() => expect(section('MQTT broker').textContent).toMatch(/Not configured/));
  });
});

describe('Watch targets', () => {
  it('is read-only and says where a target is authored when there are none', async () => {
    render(<WatchTargets />);
    await waitFor(() => expect(screen.getByText(/\/api\/media\/watch\/targets/)).toBeTruthy());
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('lists configured targets as a table with the player as an identifier', async () => {
    mocked.getWatchTargets.mockResolvedValue({
      targets: [
        { name: 'Office', plex_entity: 'media_player.office_plex', power_activity: 'Watch TV', app_activity: 'Plex', power_remote: 'r', app_remote: 'r', wait_seconds: 5, movie_library: 'Movies', show_library: 'TV' },
      ],
    });
    render(<WatchTargets />);
    expect((await screen.findAllByRole('row')).length).toBe(2);
    expect(screen.getByText('media_player.office_plex').tagName).toBe('CODE');
  });
});

describe('Camera names', () => {
  it('lists the cameras by their house names and saves what was typed', async () => {
    const { CameraNames } = await import('./Connections');
    mocked.listCameras = vi.fn().mockResolvedValue({ configured: true, cameras: [
      { name: 'frontdoor', enabled: true, streams: [], default_stream: null, substream: null, live_height: null, has_audio: false, label: 'Frontdoor' },
    ] });
    mocked.saveCameraNames = vi.fn().mockResolvedValue({ names: { frontdoor: 'Patio' } });
    render(<CameraNames />);
    const input = await screen.findByLabelText('Name for frontdoor');
    fireEvent.change(input, { target: { value: 'Patio' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save names' }));
    await waitFor(() => expect(mocked.saveCameraNames).toHaveBeenCalledWith({ frontdoor: 'Patio' }));
  });
});
