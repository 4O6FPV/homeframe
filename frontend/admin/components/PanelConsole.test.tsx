import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  panelEvents: vi.fn(),
  requestScreenshot: vi.fn(),
  fetchScreenshot: vi.fn(),
  remoteTap: vi.fn(),
  leaveSafeMode: vi.fn(),
  restartScreen: vi.fn(),
  updatePanel: vi.fn(),
  tabletInstall: vi.fn(),
  tabletUpdateWhenIdle: vi.fn(),
  tabletSwitchBack: vi.fn(),
  tabletApks: vi.fn(),
  tabletExitPin: vi.fn(),
  tabletCamera: vi.fn(),
  screenCamera: vi.fn(),
  tabletDisplay: vi.fn(),
  tabletVoice: vi.fn(),
  tabletSpeaker: vi.fn(),
  tabletBluetoothProxy: vi.fn(),
  tabletVolume: vi.fn(),
  setTabletVolume: vi.fn(),
}));
vi.mock('../api', async (original) => ({ ...(await original<typeof import('../api')>()), api: mocks }));
vi.mock('./EntityPicker', () => ({
  EntityPicker: ({ label, value, onChange }: { label: string; value: string | null; onChange: (id: string | null) => void }) => (
    <input aria-label={label} value={value ?? ''} onChange={(event) => onChange(event.target.value || null)} />
  ),
}));

import { PanelConsole, builtinStatus } from './PanelConsole';
import { registerCatalog } from '../../src/core/i18n.js';
import adminWords from '../../src/i18n/en/admin';
import type { PanelInfo } from '../api';

const PANEL = {
  id: 'kitchen', name: 'Kitchen', dashboard_id: 'kitchen', has_token: true, kind: 'agent',
  health: { safe_mode: true, compositor_fallback: true },
  browser_report: {
    screensaver: 'off', face: 'off', dashboard_id: 'kitchen', page_id: 'home', active: true,
    idle_ms: 0, viewport: { w: 1920, h: 1080, dpr: 1 }, render_errors: 0, reported_at: '',
  },
} as unknown as PanelInfo;

describe('the panel console', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    // jsdom has no object URLs.
    URL.revokeObjectURL = vi.fn();
    mocks.panelEvents.mockResolvedValue({ events: [
      { at: '2026-10-27T20:00:00+00:00', kind: 'directive', type: 'reload', delivered: 1 },
      { at: '2026-10-27T19:00:00+00:00', kind: 'safe_mode', on: true },
    ] });
    mocks.requestScreenshot.mockResolvedValue({ ready: false });
    mocks.tabletVolume.mockResolvedValue({
      percent: null, levels: { replies: null, announcements: null, calls: null, alarms: null },
    });
    mocks.fetchScreenshot.mockResolvedValue({ url: 'blob:shot', takenAt: '2026-10-27T20:01:00+00:00' });
  });

  it('shows the glass, the history and the safe-mode way out', async () => {
    render(<PanelConsole panel={PANEL} onClose={() => {}} />);
    expect(await screen.findByAltText('What Kitchen is showing')).toBeTruthy();
    await waitFor(() => expect(screen.getByText(/directive — type reload, delivered 1/)).toBeTruthy());
    expect(screen.getByText('Safe mode')).toBeTruthy();
    expect(screen.getByText('Runs under cage (fallback)')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Leave safe mode' })).toBeTruthy();
    expect(mocks.requestScreenshot).toHaveBeenCalledWith('kitchen');
  });

  it('turns this screen\'s message chime off and on', async () => {
    mocks.updatePanel.mockResolvedValue({});
    render(<PanelConsole panel={PANEL} onClose={() => {}} />);
    const box = await screen.findByRole('checkbox', { name: 'Chime when a message arrives' });
    expect((box as HTMLInputElement).checked).toBe(true);
    fireEvent.click(box);
    await waitFor(() => expect(mocks.updatePanel).toHaveBeenCalledWith('kitchen', { message_chime: false }));
    expect(await screen.findByText('Messages arrive here without a chime.')).toBeTruthy();
  });

  it('restarts a Pi panel\'s screen, and offers no such thing on a tablet', async () => {
    mocks.restartScreen.mockResolvedValue({ delivered: 1 });
    mocks.updatePanel.mockResolvedValue({});
    const { unmount } = render(<PanelConsole panel={PANEL} onClose={() => {}} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Set up Restart screen' }));
    fireEvent.change(screen.getByPlaceholderText('1-1.2'), { target: { value: '1-1.2' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.updatePanel).toHaveBeenCalledWith('kitchen', { screen_usb_port: '1-1.2' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Restart screen' }));
    await waitFor(() => expect(mocks.restartScreen).toHaveBeenCalledWith('kitchen'));
    expect(await screen.findByText(/goes dark for a few seconds/)).toBeTruthy();
    unmount();

    render(<PanelConsole panel={{ ...PANEL, kind: 'fully' } as PanelInfo} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');
    expect(screen.queryByRole('button', { name: /Restart screen/ })).toBeNull();
  });

  it('shows a tablet\'s camera in calls only once turned on, off as it comes (#242)', async () => {
    mocks.updatePanel.mockResolvedValue({});
    const tablet = { ...PANEL, platform: 'android', health: { agent_version: '0.24.0' }, android: {} } as unknown as PanelInfo;
    render(<PanelConsole panel={tablet} onClose={() => {}} />);
    const box = await screen.findByRole('checkbox', { name: 'Show this tablet’s camera in calls' });
    expect((box as HTMLInputElement).checked).toBe(false);
    fireEvent.click(box);
    await waitFor(() => expect(mocks.updatePanel).toHaveBeenCalledWith('kitchen', { intercom_camera: true }));
    expect(await screen.findByText('The camera is shown while a call is live.')).toBeTruthy();
    expect(screen.getByText(/never while it rings/)).toBeTruthy();
  });

  it('says why a tablet\'s camera is not in calls: an app too old, or no front camera (#242)', async () => {
    mocks.updatePanel.mockResolvedValue({});
    const old = {
      ...PANEL, platform: 'android', health: { agent_version: '0.23.3' }, android: {}, intercom_camera: false,
      call_camera: { state: 'app_too_old', needs: '0.24.0', paused_stream: false },
    } as unknown as PanelInfo;
    const { unmount } = render(<PanelConsole panel={old} onClose={() => {}} />);
    const why = await screen.findByRole('note', { name: 'Camera in calls' });
    expect(why.textContent).toBe('This tablet’s app is 0.23.3. Showing its camera in calls needs 0.24.0 or newer, so its calls are sound only until the app is updated.');
    // Turning it on is kept, and is not said to be working.
    fireEvent.click(screen.getByRole('checkbox', { name: 'Show this tablet’s camera in calls' }));
    expect(await screen.findByText('Saved. This tablet cannot show its camera yet; the reason is below.')).toBeTruthy();
    unmount();

    const blind = {
      ...PANEL, platform: 'android', health: { agent_version: '0.24.0' }, android: {},
      call_camera: { state: 'no_camera', needs: '0.24.0', paused_stream: false },
    } as unknown as PanelInfo;
    const second = render(<PanelConsole panel={blind} onClose={() => {}} />);
    expect((await screen.findByRole('note', { name: 'Camera in calls' })).textContent)
      .toBe('This tablet says it has no front camera, so its calls are sound only.');
    second.unmount();

    // Able, or not known: nothing is claimed.
    for (const state of ['ready', 'unknown']) {
      const fine = {
        ...PANEL, platform: 'android', health: { agent_version: '0.24.0' }, android: {},
        call_camera: { state, needs: '0.24.0', paused_stream: false },
      } as unknown as PanelInfo;
      const third = render(<PanelConsole panel={fine} onClose={() => {}} />);
      await screen.findByRole('checkbox', { name: 'Show this tablet’s camera in calls' });
      expect(screen.queryByRole('note', { name: 'Camera in calls' })).toBeNull();
      third.unmount();
    }
  });

  it('says a tablet\'s security stream is paused for a call, not broken (#242)', async () => {
    const tablet = {
      ...PANEL, platform: 'android', health: { agent_version: '0.24.0' },
      android: { camera_streaming: false, camera_error: 'paused for a call' },
      call_camera: { state: 'ready', needs: '0.24.0', paused_stream: true },
      camera_stream: { enabled: true, mode: 'always', only_when_plugged: true, resolution: '1280x720', fps: 5, bitrate_kbps: 1200, url: 'rtsp://192.0.2.10:8554/hall_tablet', has_url: true },
    } as unknown as PanelInfo;
    render(<PanelConsole panel={tablet} onClose={() => {}} />);
    const chips = await screen.findByRole('list', { name: 'Tablet' });
    const chip = [...chips.querySelectorAll('li')].find((li) => li.textContent?.includes('Camera'));
    expect(chip?.textContent).toBe('Camera paused for a call');
    expect(chip?.className).not.toContain('hda-chip--warn');
    expect(screen.getByRole('note', { name: 'Stream paused' }).textContent)
      .toBe('Paused: a call on this tablet is using the camera. The stream starts again when the call ends.');
  });

  it('shows a tablet app panel its battery and lockdown, and no Pi controls', async () => {
    mocks.tabletInstall.mockResolvedValue({ ok: true, apk: 'homeframe-tablet-1.apk' });
    mocks.tabletUpdateWhenIdle.mockResolvedValue({ queued: ['kitchen'] });
    const tablet = {
      ...PANEL,
      platform: 'android',
      health: { agent_version: '0.1.0' },
      android: { battery: 63, plugged: true, battery_temp_c: 31.5, battery_health: 'good', lockdown: 'home_app' },
    } as unknown as PanelInfo;
    render(<PanelConsole panel={tablet} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');
    const facts = screen.getByRole('list', { name: 'Tablet' });
    for (const said of ['Battery 63%', 'Plugged in', '88.7 °F', 'Health good', 'Home app', 'App 0.1.0']) {
      expect(facts.textContent).toContain(said);
    }
    expect(screen.queryByRole('button', { name: /Restart screen/ })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Update app' }));
    await waitFor(() => expect(mocks.tabletInstall).toHaveBeenCalledWith('kitchen'));
    expect(await screen.findByText('Installed homeframe-tablet-1.apk.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Update when idle' }));
    await waitFor(() => expect(mocks.tabletUpdateWhenIdle).toHaveBeenCalledWith(['kitchen']));
    expect(screen.getByRole('button', { name: 'Reinstall' })).toBeTruthy();
    // Not from Fully: nothing to switch back to.
    expect(screen.queryByRole('button', { name: 'Switch back to Fully' })).toBeNull();
  });

  it('keeps a tablet battery between its band on a smart plug', async () => {
    mocks.updatePanel.mockResolvedValue({});
    const tablet = { ...PANEL, platform: 'android', android: { battery: 50 } } as unknown as PanelInfo;
    render(<PanelConsole panel={tablet} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');
    // The built-in limit is the default, and has no plug to ask for.
    const care = screen.getByRole('group', { name: 'How the battery is cared for' });
    expect(within(care).getByRole('button', { name: 'Built-in limit (recommended)' }).getAttribute('aria-pressed')).toBe('true');
    expect(screen.queryByLabelText('Charger plug')).toBeNull();
    fireEvent.click(within(care).getByRole('button', { name: 'Smart plug' }));
    expect((screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText('Charger plug'), { target: { value: 'light.lamp' } });
    expect((screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText('Charger plug'), { target: { value: 'switch.tablet_charger' } });
    fireEvent.change(screen.getByLabelText('On at %'), { target: { value: '35' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.updatePanel).toHaveBeenCalledWith('kitchen', {
      battery_care: 'smart_plug', charger_switch: 'switch.tablet_charger', charge_low: 35, charge_high: 80,
    }));
  });

  it('a tablet that already had a plug is in smart plug mode, and can move to the built-in limit', async () => {
    mocks.updatePanel.mockResolvedValue({});
    const tablet = {
      ...PANEL, platform: 'android', charger_switch: 'switch.tablet_charger', android: { battery: 50 },
    } as unknown as PanelInfo;
    render(<PanelConsole panel={tablet} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');
    const care = screen.getByRole('group', { name: 'How the battery is cared for' });
    expect(within(care).getByRole('button', { name: 'Smart plug' }).getAttribute('aria-pressed')).toBe('true');
    expect((screen.getByLabelText('Charger plug') as HTMLInputElement).value).toBe('switch.tablet_charger');
    fireEvent.click(within(care).getByRole('button', { name: 'Built-in limit (recommended)' }));
    expect(screen.queryByLabelText('Charger plug')).toBeNull();
    expect(screen.getByText(/Not applied yet/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.updatePanel).toHaveBeenCalledWith('kitchen', { battery_care: 'builtin' }));
    fireEvent.click(within(care).getByRole('button', { name: 'Off' }));
    expect(screen.getByText(/Nothing stops this tablet charging to 100%/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.updatePanel).toHaveBeenLastCalledWith('kitchen', { battery_care: 'off' }));
  });

  it('says what the built-in limit is doing, in plain words', async () => {
    const tablet = (android: Record<string, unknown>) => ({
      ...PANEL, platform: 'android', battery_care: 'builtin', charge_limit_percent: 80, android,
    }) as unknown as PanelInfo;
    const said = (android: Record<string, unknown>) => builtinStatus(tablet(android));
    expect(said({ charge_limit: 'on', battery: 81, plugged: true, charging: false })).toEqual({ text: 'Holding at 81%', warn: false });
    expect(said({ charge_limit: 'on', battery: 77, plugged: true })).toEqual({ text: 'Holding at 77%', warn: false });
    expect(said({ charge_limit: 'on', battery: 52, plugged: true, charging: true }).text).toBe('Charging to 80%');
    expect(said({ charge_limit: 'on', battery: 52, plugged: true }).text).toBe('Charging to 80%');
    expect(said({ charge_limit: 'on', battery: 52, plugged: true, charging: false }).warn).toBe(true);
    expect(said({ charge_limit: 'on', battery: 52, plugged: false }).text).toMatch(/^On battery/);
    expect(said({ charge_limit: 'unsupported', manufacturer: 'otherbrand' })).toEqual({
      text: 'Limit not supported on this tablet — use a smart plug.', warn: true,
    });
    expect(said({ charge_limit: 'error' }).warn).toBe(true);
    expect(said({}).text).toMatch(/^Not applied yet/);

    render(<PanelConsole panel={tablet({ charge_limit: 'on', battery: 80, plugged: true, charging: false })} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');
    expect(screen.getByText('Holding at 80%')).toBeTruthy();
  });

  it('offers a Fully tablet the switch to the app, on the same screen', async () => {
    render(<PanelConsole panel={{ ...PANEL, kind: 'fully', platform: null } as unknown as PanelInfo} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');
    fireEvent.click(screen.getByRole('button', { name: 'Switch to the Homeframe app' }));
    expect(await screen.findByText('Switch Kitchen to the Homeframe app')).toBeTruthy();
    expect(screen.getByText(/keeps its name, room and board/)).toBeTruthy();
  });

  it('sets a tablet exit PIN without ever showing it', async () => {
    mocks.tabletExitPin.mockResolvedValue({ has_exit_pin: true });
    const tablet = { ...PANEL, platform: 'android', android: {}, has_exit_pin: false } as unknown as PanelInfo;
    render(<PanelConsole panel={tablet} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');
    const field = screen.getByPlaceholderText('4 to 12 digits') as HTMLInputElement;
    expect(field.type).toBe('password');
    fireEvent.change(field, { target: { value: '12a34' } });
    fireEvent.click(screen.getByRole('button', { name: 'Set PIN' }));
    await waitFor(() => expect(mocks.tabletExitPin).toHaveBeenCalledWith('kitchen', '1234'));
    expect(await screen.findByText('Exit PIN set.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Clear PIN' }));
    await waitFor(() => expect(mocks.tabletExitPin).toHaveBeenCalledWith('kitchen', null));
  });

  it('sets up the security camera, never showing the stream URL in full', async () => {
    const masked = 'rtsp://***@192.0.2.10:8554/hall_tablet';
    mocks.tabletCamera.mockResolvedValue({
      enabled: true, only_when_plugged: true, resolution: '1280x720', fps: 5, bitrate_kbps: 1200, url: masked, has_url: true,
    });
    const tablet = {
      ...PANEL, platform: 'android', android: { camera_streaming: false, camera_error: 'too hot' },
      camera_stream: { enabled: false, only_when_plugged: true, resolution: '1280x720', fps: 5, bitrate_kbps: 1200, url: null, has_url: false },
    } as unknown as PanelInfo;
    render(<PanelConsole panel={tablet} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');
    const section = screen.getByRole('region', { name: 'Security camera' });
    expect(section.textContent).toContain('Frigate must then be given the stream as a camera');
    expect(screen.getByRole('list', { name: 'Tablet' }).textContent).toContain('Camera not streaming: too hot');

    // On without a URL: nothing to push to.
    fireEvent.click(screen.getByRole('button', { name: 'Always' }));
    const save = screen.getByRole('button', { name: 'Save camera' }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    const field = screen.getByPlaceholderText('rtsp://192.0.2.10:8554/hall_tablet') as HTMLInputElement;
    fireEvent.change(field, { target: { value: 'http://192.0.2.10/x' } });
    expect(save.disabled).toBe(true);
    fireEvent.change(field, { target: { value: 'rtsp://hall:pw@192.0.2.10:8554/hall_tablet' } });
    fireEvent.change(screen.getByLabelText('Frames/s'), { target: { value: '8' } });
    expect(save.disabled).toBe(false);
    fireEvent.click(save);
    await waitFor(() => expect(mocks.tabletCamera).toHaveBeenCalledWith('kitchen', {
      mode: 'always', motion_sensor: false, only_when_plugged: true, resolution: '1280x720', fps: 8, bitrate_kbps: 1200,
      url: 'rtsp://hall:pw@192.0.2.10:8554/hall_tablet',
    }));
    expect(await screen.findByText(`Streaming to ${masked}.`)).toBeTruthy();
    // The typed URL is gone from the page; only the masked one is shown.
    expect(document.body.innerHTML).not.toContain('hall:pw');
    expect((screen.getByPlaceholderText(`${masked} — type to change`) as HTMLInputElement).value).toBe('');

    // A save without a new URL keeps the stored one (no url key sent).
    fireEvent.click(screen.getByLabelText('Only while plugged in'));
    fireEvent.click(screen.getByRole('button', { name: 'Save camera' }));
    await waitFor(() => expect(mocks.tabletCamera).toHaveBeenLastCalledWith('kitchen', {
      mode: 'always', motion_sensor: false, only_when_plugged: false, resolution: '1280x720', fps: 8, bitrate_kbps: 1200,
    }));

    mocks.tabletCamera.mockResolvedValue({
      enabled: false, only_when_plugged: false, resolution: '1280x720', fps: 8, bitrate_kbps: 1200, url: null, has_url: false,
    });
    fireEvent.click(screen.getByRole('button', { name: 'Clear URL' }));
    await waitFor(() => expect(mocks.tabletCamera).toHaveBeenLastCalledWith('kitchen', { mode: 'off', url: null }));
    expect(await screen.findByText('Stream URL cleared; camera off.')).toBeTruthy();
  });

  it('streams only when nobody is home, and says why it waits', async () => {
    const url = 'rtsp://192.0.2.10:8554/hall_tablet';
    const camera = {
      enabled: true, mode: 'away', motion_sensor: false, only_when_plugged: true, resolution: '1280x720', fps: 5,
      bitrate_kbps: 1200, url, has_url: true,
    };
    mocks.tabletCamera.mockResolvedValue({ ...camera, motion_sensor: true });
    const tablet = {
      ...PANEL, platform: 'android',
      android: { camera_streaming: false, camera_error: 'waiting: someone is home', motion: true, motion_source: 'face_wake' },
      camera_stream: { ...camera, presence: { house_empty: false, reason: 'someone is home' } },
    } as unknown as PanelInfo;
    const { unmount } = render(<PanelConsole panel={tablet} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');

    const modes = screen.getByRole('group', { name: 'When to stream' });
    expect(modes.querySelector('[aria-pressed="true"]')?.textContent).toBe('Only when nobody is home');
    expect(screen.getByLabelText('House').textContent).toContain('The camera waits: someone is home.');
    // Waiting for an empty house is the setting working, not a fault.
    const chip = screen.getByText('Camera not streaming: waiting: someone is home');
    expect(chip.className).not.toContain('hda-chip--warn');
    expect(screen.getByRole('list', { name: 'Tablet' }).textContent).toContain('Motion (face wake)');

    fireEvent.click(screen.getByLabelText('Motion sensor'));
    fireEvent.click(screen.getByRole('button', { name: 'Save camera' }));
    await waitFor(() => expect(mocks.tabletCamera).toHaveBeenLastCalledWith('kitchen', {
      mode: 'away', motion_sensor: true, only_when_plugged: true, resolution: '1280x720', fps: 5, bitrate_kbps: 1200,
    }));
    expect(await screen.findByText(`Streaming to ${url} only when nobody is home.`)).toBeTruthy();

    // Always hides the house; unknown presence says the camera stays off.
    fireEvent.click(screen.getByRole('button', { name: 'Always' }));
    expect(screen.queryByLabelText('House')).toBeNull();
    unmount();
    const unknown = {
      ...tablet, android: { motion: false },
      camera_stream: { ...camera, presence: { house_empty: null, reason: "a household member's presence is unknown" } },
    } as unknown as PanelInfo;
    render(<PanelConsole panel={unknown} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');
    expect(screen.getByLabelText('House').textContent).toContain(
      "The camera stays off: a household member's presence is unknown.",
    );
    expect(screen.getByRole('list', { name: 'Tablet' }).textContent).toContain('No motion');
  });

  it('shows a streaming camera, and no camera section on a Pi', async () => {
    const tablet = {
      ...PANEL, platform: 'android', android: { camera_streaming: true },
      camera_stream: { enabled: true, only_when_plugged: true, resolution: '1280x720', fps: 5, bitrate_kbps: 1200, url: 'rtsp://192.0.2.10:8554/hall_tablet', has_url: true },
    } as unknown as PanelInfo;
    const { unmount } = render(<PanelConsole panel={tablet} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');
    expect(screen.getByRole('list', { name: 'Tablet' }).textContent).toContain('Camera streaming');
    unmount();
    render(<PanelConsole panel={PANEL} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');
    expect(screen.queryByRole('region', { name: 'Security camera' })).toBeNull();
  });

  it('offers a wall screen its camera as a house camera only when it reports one', async () => {
    registerCatalog('en', adminWords);
    // No camera reported, nothing set up: not offered (the last assertion of the test above, too).
    const { unmount } = render(<PanelConsole panel={PANEL} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');
    expect(screen.queryByRole('region', { name: 'Security camera' })).toBeNull();
    unmount();

    const masked = 'rtsp://***@192.0.2.10:8554/kitchen_screen';
    mocks.screenCamera.mockResolvedValue({
      enabled: true, mode: 'always', only_when_plugged: true, resolution: '1280x720', fps: 5, bitrate_kbps: 1200,
      url: masked, has_url: true, status: { state: 'starting' },
    });
    const wall = { ...PANEL, has_camera: true } as unknown as PanelInfo;
    render(<PanelConsole panel={wall} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');
    const section = screen.getByRole('region', { name: 'Security camera' });
    // The wall's own words, and nothing that only a tablet has.
    expect(section.textContent).toContain('Sends this screen’s camera to your go2rtc server');
    expect(section.textContent).toContain('a small green dot');
    expect(within(section).queryByLabelText('Only while plugged in')).toBeNull();
    expect(within(section).queryByLabelText('Motion sensor')).toBeNull();
    expect(within(section).queryByRole('status', { name: 'Camera stream' })).toBeNull();

    fireEvent.click(within(section).getByRole('button', { name: 'Always' }));
    const save = within(section).getByRole('button', { name: 'Save camera' }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    const field = within(section).getByPlaceholderText('rtsp://192.0.2.10:8554/hall_tablet') as HTMLInputElement;
    fireEvent.change(field, { target: { value: 'rtsp://cam:pw@192.0.2.10:8554/kitchen_screen' } });
    expect(save.disabled).toBe(false);
    fireEvent.click(save);
    // The wall's route, and no battery or motion sensor setting in it.
    await waitFor(() => expect(mocks.screenCamera).toHaveBeenCalledWith('kitchen', {
      mode: 'always', upside_down: false, sharpness: null, mains_hz: null, resolution: '1280x720', fps: 5, bitrate_kbps: 1200,
      url: 'rtsp://cam:pw@192.0.2.10:8554/kitchen_screen',
    }));
    expect(mocks.tabletCamera).not.toHaveBeenCalled();
    expect(await screen.findByText(`Streaming to ${masked}.`)).toBeTruthy();
    expect(document.body.innerHTML).not.toContain('cam:pw');
    expect(within(section).getByRole('status', { name: 'Camera stream' }).textContent).toBe('Starting the stream…');
  });

  it('says what a wall screen’s house camera is doing, and why it is not live', async () => {
    registerCatalog('en', adminWords);
    const stream = {
      enabled: true, mode: 'always', only_when_plugged: true, resolution: '1280x720', fps: 5, bitrate_kbps: 1200,
      url: 'rtsp://192.0.2.10:8554/kitchen_screen', has_url: true,
    };
    const shown = async (status: unknown, has_camera = true) => {
      const wall = { ...PANEL, has_camera, camera_stream: { ...stream, status } } as unknown as PanelInfo;
      const { unmount } = render(<PanelConsole panel={wall} onClose={() => {}} />);
      await screen.findByAltText('What Kitchen is showing');
      const text = screen.getByRole('status', { name: 'Camera stream' }).textContent;
      unmount();
      return text;
    };
    expect(await shown({ state: 'live', encoder: 'h264_vaapi', size: '1280x720' })).toBe('Streaming now (1280x720).');
    expect(await shown({ state: 'waiting', why: 'someone_home' })).toContain('someone is home');
    expect(await shown({ state: 'in_use', why: 'camera_busy' })).toContain('in use by something else');
    expect(await shown({ state: 'failed', why: 'refused' })).toContain('refused the user and password');
    // A code from a newer screen is still a sentence; and a stream that is set up stays in
    // view with the camera unplugged, so it can be turned off.
    expect(await shown({ state: 'failed', why: 'something_new' }, false)).toBe('Not streaming. The screen tries again on its own.');
  });

  it('sets display care, and shows face wake and the room light', async () => {
    mocks.tabletDisplay.mockResolvedValue({});
    const tablet = {
      ...PANEL, platform: 'android',
      android: { face_wake: 'watching_stream', light_lux: 41.6, glass_brightness: 55 },
    } as unknown as PanelInfo;
    const { unmount } = render(<PanelConsole panel={tablet} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');
    const facts = screen.getByRole('list', { name: 'Tablet' }).textContent;
    expect(facts).toContain('Watching for a face (camera stream)');
    expect(facts).toContain('Room 42 lux, screen at 55%');
    // A server too old to say: everything shows on, as the app runs it.
    expect((screen.getByLabelText('Wake on a face') as HTMLInputElement).checked).toBe(true);
    fireEvent.click(screen.getByLabelText('Wake on a face'));
    fireEvent.change(screen.getByLabelText('Up to (px)'), { target: { value: '13' } });
    const save = screen.getByRole('button', { name: 'Save display care' }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText('Up to (px)'), { target: { value: '2' } });
    fireEvent.click(save);
    await waitFor(() => expect(mocks.tabletDisplay).toHaveBeenCalledWith('kitchen', {
      // Which way up is the Overview's Rotation row now (screen/RotationRow.tsx).
      face_wake: false, auto_brightness: true, burn_in_shift: true, burn_in_minutes: 3, burn_in_px: 2,
    }));
    expect(await screen.findByText('Saved. The tablet picks it up at once.')).toBeTruthy();
    unmount();
    // Why it cannot look is a warning; a Pi has no display care.
    const blocked = { ...tablet, android: { face_wake: 'no camera permission' } } as unknown as PanelInfo;
    const second = render(<PanelConsole panel={blocked} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');
    expect(screen.getByText('Face wake: no camera permission').className).toContain('hda-chip--warn');
    second.unmount();
    render(<PanelConsole panel={PANEL} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');
    expect(screen.queryByRole('region', { name: 'Display care' })).toBeNull();
  });
  it('sets the voice satellite, off by default, and never two of the same wake word', async () => {
    mocks.tabletVoice.mockResolvedValue({});
    const tablet = { ...PANEL, id: 'guest_room', platform: 'android' } as unknown as PanelInfo;
    const { unmount } = render(<PanelConsole panel={tablet} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');
    const voice = screen.getByRole('region', { name: 'Voice satellite' });
    // A server too old to say: off, Okay Nabu and Hey Jarvis, the default name.
    const on = within(voice).getByLabelText('On') as HTMLInputElement;
    expect(on.checked).toBe(false);
    expect((within(voice).getByLabelText('Wake word') as HTMLSelectElement).value).toBe('okay_nabu');
    expect((within(voice).getByLabelText('Second wake word') as HTMLSelectElement).value).toBe('hey_jarvis');
    const name = within(voice).getByLabelText('Device name') as HTMLInputElement;
    expect(name.placeholder).toBe('homeframe-guest-room');
    expect(voice.textContent).toContain('homeframe-guest-room');
    const save = within(voice).getByRole('button', { name: 'Save voice satellite' }) as HTMLButtonElement;
    fireEvent.change(within(voice).getByLabelText('Wake word'), { target: { value: 'hey_jarvis' } });
    expect(save.disabled).toBe(true);
    fireEvent.change(within(voice).getByLabelText('Second wake word'), { target: { value: '' } });
    expect(save.disabled).toBe(false);
    fireEvent.change(name, { target: { value: 'Bad_Name' } });
    expect(save.disabled).toBe(true);
    fireEvent.change(name, { target: { value: 'guest-voice' } });
    // The wake sensitivity (#275): standard until chosen.
    const sensitivity = within(voice).getByLabelText('Wake word sensitivity') as HTMLSelectElement;
    expect(sensitivity.value).toBe('');
    fireEvent.change(sensitivity, { target: { value: 'more' } });
    fireEvent.click(on);
    fireEvent.click(save);
    await waitFor(() => expect(mocks.tabletVoice).toHaveBeenCalledWith('guest_room', {
      enabled: true, wake_word: 'hey_jarvis', second_wake_word: null, name: 'guest-voice', sensitivity: 'more',
    }));
    expect(await within(voice).findByText('Saved. The tablet picks it up at once.')).toBeTruthy();
    unmount();
    // A Pi is no voice satellite.
    render(<PanelConsole panel={PANEL} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');
    expect(screen.queryByRole('region', { name: 'Voice satellite' })).toBeNull();
  });

  it('offers the voice satellite to the iPhone and iPad app as a room\'s screen, with the tablet\'s wake words', async () => {
    registerCatalog('en', adminWords);
    mocks.tabletVoice.mockResolvedValue({});
    const ipad = { ...PANEL, id: 'bedside', platform: 'ios', use: 'room' } as unknown as PanelInfo;
    const { unmount } = render(<PanelConsole panel={ipad} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');
    const voice = screen.getByRole('region', { name: 'Voice satellite' });
    // The app runs the tablet's wake word detector, in front only.
    expect((within(voice).getByLabelText('Wake word') as HTMLSelectElement).value).toBe('okay_nabu');
    expect((within(voice).getByLabelText('Second wake word') as HTMLSelectElement).value).toBe('hey_jarvis');
    expect(voice.textContent).toContain('listens for the wake word on the device itself');
    expect(voice.textContent).toContain('cannot listen from behind another app');
    expect(voice.textContent).toContain('homeframe-bedside');
    fireEvent.click(within(voice).getByLabelText('On'));
    fireEvent.change(within(voice).getByLabelText('Second wake word'), { target: { value: '' } });
    // The same wake sensitivity as a tablet's (#275), applied by the app at once.
    fireEvent.change(within(voice).getByLabelText('Wake word sensitivity'), { target: { value: 'most' } });
    expect(voice.textContent).toContain('The app picks up a change at once.');
    fireEvent.click(within(voice).getByRole('button', { name: 'Save voice satellite' }));
    await waitFor(() => expect(mocks.tabletVoice).toHaveBeenCalledWith('bedside', {
      enabled: true, wake_word: 'okay_nabu', second_wake_word: null, name: '', sensitivity: 'most',
    }));
    unmount();
    // Someone's own app is no satellite: a phone in a pocket has no room.
    render(<PanelConsole panel={{ ...ipad, use: 'personal' } as PanelInfo} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');
    expect(screen.queryByRole('region', { name: 'Voice satellite' })).toBeNull();
  });

  it('offers the iPhone and iPad app its camera in calls as a room\'s screen only', async () => {
    registerCatalog('en', adminWords);
    mocks.updatePanel.mockResolvedValue({});
    const ipad = {
      ...PANEL, id: 'bedside', platform: 'ios', use: 'room',
      call_camera: { state: 'no_camera', needs: '0.24.0', paused_stream: false },
    } as unknown as PanelInfo;
    const { unmount } = render(<PanelConsole panel={ipad} onClose={() => {}} />);
    const box = await screen.findByRole('checkbox', { name: 'Show this device’s camera in calls' });
    expect(screen.getByRole('note').textContent).toBe('This device says it has no front camera, so its calls are sound only.');
    fireEvent.click(box);
    await waitFor(() => expect(mocks.updatePanel).toHaveBeenCalledWith('bedside', { intercom_camera: true }));
    expect(await screen.findByText('Saved. This device cannot show its camera yet; the reason is below.')).toBeTruthy();
    // Not the tablet's switch, whose words are a tablet's.
    expect(screen.queryByRole('checkbox', { name: 'Show this tablet’s camera in calls' })).toBeNull();
    unmount();
    render(<PanelConsole panel={{ ...ipad, use: 'personal' } as PanelInfo} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');
    expect(screen.queryByRole('checkbox', { name: 'Show this device’s camera in calls' })).toBeNull();
  });

  it('keeps a Kid or Guest tablet\'s voice assistant off, and says why (docs/PERMISSIONS.md)', async () => {
    registerCatalog('en', adminWords);
    mocks.tabletVoice.mockResolvedValue({});
    const tablet = {
      ...PANEL, id: 'playroom', platform: 'android', voice_held_by: 'kid',
      tablet_voice: { enabled: true, wake_word: 'okay_nabu', second_wake_word: null, name: null },
    } as unknown as PanelInfo;
    render(<PanelConsole panel={tablet} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');
    const voice = screen.getByRole('region', { name: 'Voice satellite' });
    const on = within(voice).getByLabelText('On') as HTMLInputElement;
    expect(on.checked).toBe(false);
    expect(on.disabled).toBe(true);
    expect(voice.textContent).toContain('the Kid profile');
    fireEvent.click(within(voice).getByRole('button', { name: 'Save voice satellite' }));
    await waitFor(() => expect(mocks.tabletVoice).toHaveBeenCalled());
    expect(mocks.tabletVoice.mock.lastCall?.[1]).not.toHaveProperty('enabled');
  });

  it('lets a Kid tablet waiting for Home Assistant still save its switch, and says a scoped one is limited (#68)', async () => {
    registerCatalog('en', adminWords);
    mocks.tabletVoice.mockResolvedValue({});
    const waiting = {
      ...PANEL, id: 'playroom', platform: 'android', voice_held_by: 'guest', voice_held_why: 'routing',
      tablet_voice: { enabled: false, wake_word: 'okay_nabu', second_wake_word: null, name: null },
    } as unknown as PanelInfo;
    const { unmount } = render(<PanelConsole panel={waiting} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');
    let voice = screen.getByRole('region', { name: 'Voice satellite' });
    const on = within(voice).getByLabelText('On') as HTMLInputElement;
    expect(on.disabled).toBe(false);
    expect(voice.textContent).toContain('scoped assistant');
    fireEvent.click(on);
    fireEvent.click(within(voice).getByRole('button', { name: 'Save voice satellite' }));
    await waitFor(() => expect(mocks.tabletVoice).toHaveBeenCalled());
    expect(mocks.tabletVoice.mock.lastCall?.[1]).toMatchObject({ enabled: true });
    unmount();

    const scoped = {
      ...PANEL, id: 'playroom', platform: 'android', voice_scoped: 'kid',
      tablet_voice: { enabled: true, wake_word: 'okay_nabu', second_wake_word: null, name: null },
    } as unknown as PanelInfo;
    render(<PanelConsole panel={scoped} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');
    voice = screen.getByRole('region', { name: 'Voice satellite' });
    expect((within(voice).getByLabelText('On') as HTMLInputElement).checked).toBe(true);
    expect(voice.textContent).toContain('does only what that profile allows');
  });

  it('turns the tablet into a speaker, off by default, with an optional address (#85)', async () => {
    registerCatalog('en', adminWords);
    mocks.tabletSpeaker.mockResolvedValue({});
    const tablet = { ...PANEL, id: 'living_room', platform: 'android' } as unknown as PanelInfo;
    render(<PanelConsole panel={tablet} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');
    const speaker = screen.getByRole('region', { name: 'Speaker' });
    expect(speaker.textContent).toContain('“Kitchen”');
    expect(speaker.textContent).toContain('homeframe-living-room');
    const on = within(speaker).getByLabelText('Use as a speaker') as HTMLInputElement;
    expect(on.checked).toBe(false);
    const address = within(speaker).getByLabelText('Music Assistant address (optional)') as HTMLInputElement;
    fireEvent.change(address, { target: { value: 'http://nope' } });
    const save = within(speaker).getByRole('button', { name: 'Save speaker' }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.change(address, { target: { value: '' } });
    fireEvent.click(on);
    fireEvent.click(save);
    await waitFor(() => expect(mocks.tabletSpeaker).toHaveBeenCalledWith('living_room', { enabled: true, server_url: '' }));
  });

  it('says what the speaker is doing, once it is on (#112)', async () => {
    registerCatalog('en', adminWords);
    const tablet = { ...PANEL, id: 'living_room', platform: 'android' } as unknown as PanelInfo;
    const on = { enabled: true, server_url: null, duck: true };
    const cases: Array<[PanelInfo['speaker_status'], string]> = [
      [null, 'Nothing from the tablet yet.'],
      [{ state: 'connecting', server: null, error: null, at: '' }, 'Looking for Music Assistant…'],
      [{ state: 'connecting', server: null, error: 'timeout', at: '' }, 'Can’t reach Music Assistant yet: timeout'],
      [{ state: 'connected', server: 'Home music', error: null, at: '' }, 'Connected to Home music. Nothing is playing.'],
      [{ state: 'playing', server: null, error: null, at: '' }, 'Playing music from Music Assistant.'],
    ];
    for (const [speaker_status, words] of cases) {
      const view = render(<PanelConsole panel={{ ...tablet, tablet_speaker: on, speaker_status }} onClose={() => {}} />);
      await screen.findByAltText('What Kitchen is showing');
      const speaker = screen.getByRole('region', { name: 'Speaker' });
      expect(speaker.textContent).toContain(words);
      view.unmount();
    }
    // Off: no line about what it is doing.
    render(<PanelConsole panel={{ ...tablet, speaker_status: null }} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');
    expect(screen.getByRole('region', { name: 'Speaker' }).textContent).not.toContain('Nothing from the tablet yet.');
  });

  it('turns the tablet into a Bluetooth proxy, off by default, and says what it is doing (#241)', async () => {
    registerCatalog('en', adminWords);
    mocks.tabletBluetoothProxy.mockResolvedValue({ enabled: true });
    const tablet = { ...PANEL, id: 'living_room', platform: 'android' } as unknown as PanelInfo;
    const view = render(<PanelConsole panel={tablet} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');
    const proxy = screen.getByRole('region', { name: 'Bluetooth proxy' });
    expect(proxy.textContent).toContain('homeframe-living-room');
    expect(proxy.textContent).toContain('not yet tried on a real tablet');
    const on = within(proxy).getByLabelText('Use as a Bluetooth proxy') as HTMLInputElement;
    expect(on.checked).toBe(false);
    fireEvent.click(on);
    await waitFor(() => expect(mocks.tabletBluetoothProxy).toHaveBeenCalledWith('living_room', { enabled: true }));
    await within(proxy).findByText(/Home Assistant sees it when it reconnects/);
    view.unmount();
    const cases: Array<[PanelInfo['bluetooth_proxy_status'], string]> = [
      [null, 'Nothing from the tablet yet.'],
      [{ state: 'scanning', at: '' }, 'Listening for Bluetooth'],
      [{ state: 'no_permission', at: '' }, '“Nearby devices”'],
      [{ state: 'bluetooth_off', at: '' }, 'Bluetooth is off on the tablet.'],
    ];
    for (const [bluetooth_proxy_status, words] of cases) {
      const shown = render(<PanelConsole panel={{ ...tablet, tablet_bluetooth_proxy: { enabled: true }, bluetooth_proxy_status }} onClose={() => {}} />);
      await screen.findByAltText('What Kitchen is showing');
      expect(screen.getByRole('region', { name: 'Bluetooth proxy' }).textContent).toContain(words);
      shown.unmount();
    }
  });

  it('shows no speaker on a screen that is not a tablet', async () => {
    registerCatalog('en', adminWords);
    render(<PanelConsole panel={PANEL} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');
    expect(screen.queryByRole('region', { name: 'Speaker' })).toBeNull();
    expect(screen.queryByRole('region', { name: 'Bluetooth proxy' })).toBeNull();
  });

  it('shows and sets the tablet\'s sound levels, sending only what changed', async () => {
    mocks.tabletVolume.mockResolvedValue({
      percent: 40, levels: { replies: 30, announcements: 40, calls: 70, alarms: 80 },
    });
    mocks.setTabletVolume.mockResolvedValue({});
    const tablet = {
      ...PANEL, id: 'bedside', platform: 'android',
      tablet_volume: { replies: 30, announcements: null, calls: null, alarms: null },
    } as unknown as PanelInfo;
    const { unmount } = render(<PanelConsole panel={tablet} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');
    const levels = screen.getByRole('region', { name: 'Sound levels' });
    const field = (name: string) => within(levels).getByLabelText(name) as HTMLInputElement;
    expect(field('Voice replies').value).toBe('30');
    // The rest as the server shows them (the tablet's streams, the house's alarm level).
    await waitFor(() => expect(field('Alarms').value).toBe('80'));
    expect(field('Announcements & messages').value).toBe('40');
    expect(field('Intercom calls').value).toBe('70');
    const save = within(levels).getByRole('button', { name: 'Save sound levels' }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.change(field('Intercom calls'), { target: { value: '101' } });
    expect(save.disabled).toBe(true);
    fireEvent.change(field('Intercom calls'), { target: { value: '55' } });
    fireEvent.change(field('Alarms'), { target: { value: '25' } });
    fireEvent.click(save);
    await waitFor(() => expect(mocks.setTabletVolume).toHaveBeenCalledWith('bedside', { calls: 55, alarms: 25 }));
    expect(await within(levels).findByText('Saved. The tablet picks it up at once.')).toBeTruthy();
    unmount();
    render(<PanelConsole panel={PANEL} onClose={() => {}} />);
    await screen.findByAltText('What Kitchen is showing');
    expect(screen.queryByRole('region', { name: 'Sound levels' })).toBeNull();
  });
});
