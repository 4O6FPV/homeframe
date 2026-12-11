/**
 * A screen's page (ScreenPage): the one place a wall, tablet or browser screen
 * is changed. What it pins: a room move says where it went and can be undone;
 * the board picker never offers what would blank a wall; the token is shown
 * once; Identify says whether the screen heard; the apply line only says
 * "Applied" after the screen has said so.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { PanelInfo } from '../../api';

const mocks = vi.hoisted(() => ({
  getPanel: vi.fn(),
  updatePanel: vi.fn(),
  rotatePanelToken: vi.fn(),
  revokePanelToken: vi.fn(),
  deletePanel: vi.fn(),
  identifyPanel: vi.fn(),
  reloadPanel: vi.fn(),
  screenSoftware: vi.fn(async () => ({ shipped: null, screens: [] })),
  panelLive: vi.fn(),
  screenNow: vi.fn(async () => ({ target: 'awake', night: false, held_until: null })),
  confirmDialog: vi.fn(),
  listRooms: vi.fn(async () => ({ rooms: [
    { id: 'kitchen', name: 'The kitchen', occupancy_sources: [], board_id: 'kitchen' },
    { id: 'hall', name: 'Hall', occupancy_sources: [], board_id: null },
  ] })),
  listThemes: vi.fn(async () => ({
    themes: [
      { id: 'artifact', name: 'Artifact', description: '', shipped: true, from: null, swatch: {}, attrs: {}, notes: {} },
      { id: 'linen', name: 'Linen', description: '', shipped: true, from: null, swatch: {}, attrs: {}, notes: {} },
    ],
    assignments: { house: 'artifact', rooms: { kitchen: 'linen' }, screens: {}, can_revert: [] },
  })),
  assignTheme: vi.fn(),
  revertThemeAssignment: vi.fn(),
  getAppearance: vi.fn(async () => ({ hour12: null, show_seconds: false, accent_light: '#c97a10', accent_dark: '#eda63f',
    night_ink: '#b9ab95', night_hide_cameras: true, home_stay_open: ['kitchen', 'music-mode'] })),
  saveAppearance: vi.fn(),
  listScreensavers: vi.fn(async () => [
    { id: 'default', name: 'Walls', enabled: true, used_by: [] },
    { id: 'trips', name: 'Trips', enabled: true, used_by: [] },
  ]),
}));

vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});
vi.mock('../ui/confirm', () => ({ confirmDialog: mocks.confirmDialog }));
// The console and the set-up guides have their own tests; here they only need to be there.
vi.mock('../PanelConsole', () => ({ PanelConsole: () => <p>the console</p> }));

import { ScreenPage } from './ScreenPage';
import { choose } from '../menu.testutil';
import { statusScreen, WithHouseStatus } from '../../lib/houseStatus.testutil';

const KITCHEN: PanelInfo = {
  id: 'kitchen', revision: 5, name: 'Kitchen', kind: 'agent', dashboard_id: null, room_id: 'kitchen',
  has_token: true, health: { agent_version: '0.2.0', fps: 59.6 },
  screen: {
    idle_seconds: 900, idle_mode: 'ambient', idle_appearance: 'dark', night_start: null, night_end: null,
    night_mode: 'off', night_brightness: 12, night_idle_seconds: 60, wake_on: [], wake_on_during_night: false,
    stay_awake_while_present: false,
  },
} as unknown as PanelInfo;

const DASHBOARDS = [
  { id: 'kitchen', name: 'Kitchen board', profile_id: 'pi', type: 'panel', version: 1, updated_at: '', published: true, widget_count: 3, kind: 'window' as const },
  { id: 'draft', name: 'Draft board', profile_id: 'pi', type: 'panel', version: 1, updated_at: '', published: false, widget_count: 0, kind: 'window' as const },
];

function page(go = vi.fn(), tab = '') {
  render(
    <WithHouseStatus screens={[statusScreen({ id: 'kitchen', state: 'working' })]}>
      <ScreenPage id="kitchen" tab={tab} dashboards={DASHBOARDS} go={go} />
    </WithHouseStatus>,
  );
  return go;
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.getPanel.mockResolvedValue(KITCHEN);
  mocks.confirmDialog.mockResolvedValue(true);
  mocks.panelLive.mockResolvedValue({ connected: true, showing: ['kitchen'] });
});
afterEach(() => { window.location.hash = ''; });

describe('a screen’s page', () => {
  it('heads with its name, its status word and what it is, and previews what it shows', async () => {
    page();
    expect(await screen.findByRole('heading', { level: 1, name: /Kitchen/ })).toBeTruthy();
    expect(screen.getByText('Working')).toBeTruthy();
    const preview = screen.getByRole('complementary', { name: 'Preview' });
    // It wears the theme the screen wears: here its room's.
    await waitFor(() => expect(within(preview).getByTitle('Kitchen, showing Kitchen board').getAttribute('src'))
      .toBe('/dashboards/kitchen?phase=day&theme=linen&device=wall'));
    expect(within(preview).getByRole('button', { name: 'Resting' })).toBeTruthy();
  });

  it('wears its room’s theme until it picks its own, with Undo and a way back', async () => {
    mocks.assignTheme.mockResolvedValue({
      house: 'artifact', rooms: { kitchen: 'linen' }, screens: { kitchen: 'artifact' },
      can_revert: [{ scope: 'screen', target: 'kitchen', previous: null, at: 1 }], panels_reloaded: 1,
    });
    mocks.revertThemeAssignment.mockResolvedValue({ house: 'artifact', rooms: { kitchen: 'linen' }, screens: {}, can_revert: [], panels_reloaded: 1 });
    page();
    const pick = await screen.findByLabelText('Theme') as HTMLSelectElement;
    expect(pick.value).toBe('');
    expect(within(pick).getByRole('option', { name: 'The room’s theme (Linen)' })).toBeTruthy();
    expect(screen.getByText('From its room.')).toBeTruthy();
    fireEvent.change(pick, { target: { value: 'artifact' } });
    await waitFor(() => expect(mocks.assignTheme).toHaveBeenCalledWith('screen', 'kitchen', 'artifact'));
    const back = await screen.findByRole('button', { name: 'Back to its room’s theme' });
    fireEvent.click(back);
    await waitFor(() => expect(mocks.revertThemeAssignment).toHaveBeenCalledWith('screen', 'kitchen'));
  });

  it('moves to another room, says where it went, applies, and undoes', async () => {
    // The server moves the revision on with each save; Undo must send the new one.
    let revision = 5;
    mocks.updatePanel.mockImplementation(async (_id: string, patch: Partial<PanelInfo>) => ({ ...KITCHEN, ...patch, revision: ++revision }));
    mocks.panelLive.mockResolvedValue({ connected: true, showing: [] });
    page();
    fireEvent.change(await screen.findByLabelText('Room'), { target: { value: 'hall' } });
    await waitFor(() => expect(mocks.updatePanel).toHaveBeenCalledWith('kitchen', { room_id: 'hall' }, 5));
    expect(await screen.findByText('Kitchen is in Hall now.')).toBeTruthy();
    // No board to wait for in a room without one: applied once it is connected.
    expect(await screen.findByText(/Applied on Kitchen/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(mocks.updatePanel).toHaveBeenLastCalledWith('kitchen', { room_id: 'kitchen' }, 6));
  });

  it('goes back home after two minutes unless told otherwise, and says what it will do', async () => {
    let revision = 5;
    mocks.updatePanel.mockImplementation(async (_id: string, patch: Partial<PanelInfo>) => ({ ...KITCHEN, ...patch, revision: ++revision }));
    page();
    const pick = await screen.findByLabelText('Go back home') as HTMLSelectElement;
    // A record from before the setting reads as the server's default.
    expect(pick.value).toBe('120');
    expect(within(pick).getByRole('option', { name: 'Never' })).toBeTruthy();
    expect(within(pick).getByRole('option', { name: 'After 1 minute' })).toBeTruthy();
    fireEvent.change(pick, { target: { value: '300' } });
    await waitFor(() => expect(mocks.updatePanel).toHaveBeenCalledWith('kitchen', { home_after_s: 300 }, 5));
    expect(await screen.findByText(/Kitchen goes back home after 5 minutes without a touch now\./)).toBeTruthy();
    fireEvent.change(pick, { target: { value: '0' } });
    await waitFor(() => expect(mocks.updatePanel).toHaveBeenLastCalledWith('kitchen', { home_after_s: 0 }, 6));
    expect(await screen.findByText(/stays where it was left now\./)).toBeTruthy();
  });

  it('keeps recipes and music mode open by the house’s choice, and saves a screen’s own', async () => {
    let revision = 5;
    mocks.updatePanel.mockImplementation(async (_id: string, patch: Partial<PanelInfo>) => ({ ...KITCHEN, ...patch, revision: ++revision }));
    page();
    const group = await screen.findByRole('group', { name: 'Stay open while showing' });
    await waitFor(() => expect((within(group).getByLabelText('Recipes and cooking') as HTMLInputElement).checked).toBe(true));
    expect((within(group).getByLabelText('Music mode') as HTMLInputElement).checked).toBe(true);
    expect((within(group).getByLabelText('Cameras') as HTMLInputElement).checked).toBe(false);
    expect(screen.getByText(/The house’s choice\./)).toBeTruthy();
    fireEvent.click(within(group).getByLabelText('Cameras'));
    await waitFor(() => expect(mocks.updatePanel).toHaveBeenCalledWith(
      'kitchen', { home_stay_open: ['kitchen', 'music-mode', 'cameras'] }, 5));
    expect(await screen.findByText(/This screen’s own choice\./)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Use the house’s choice' }));
    await waitFor(() => expect(mocks.updatePanel).toHaveBeenLastCalledWith('kitchen', { home_stay_open: null }, 6));
  });

  it('never says Applied before the screen does, and waits out a reload', async () => {
    mocks.updatePanel.mockImplementation(async (_id: string, patch: Partial<PanelInfo>) => ({ ...KITCHEN, ...patch }));
    mocks.panelLive.mockResolvedValue({ connected: false, showing: [] });
    page();
    fireEvent.change(await screen.findByLabelText('Shows'), { target: { value: 'kitchen' } });
    expect(await screen.findByText('Kitchen is not connected. It gets this when it is back.', {}, { timeout: 4000 })).toBeTruthy();
    expect(mocks.panelLive.mock.calls.length).toBeGreaterThanOrEqual(3);
    expect(screen.queryByText(/Applied on/)).toBeNull();
  });

  it('lists an unpublished board but will not let it be picked', async () => {
    page();
    const option = (await screen.findByRole('option', { name: /Draft board/ })) as HTMLOptionElement;
    expect(option.disabled).toBe(true);
    expect(screen.getByText(/From the room/)).toBeTruthy();
  });

  it('chooses the screen’s own language, says so, and goes back to the house’s', async () => {
    let revision = 5;
    mocks.updatePanel.mockImplementation(async (_id: string, patch: Partial<PanelInfo>) => ({ ...KITCHEN, ...patch, revision: ++revision }));
    mocks.panelLive.mockResolvedValue({ connected: true, showing: [] });
    page();
    const pick = (await screen.findByLabelText('Language on this screen')) as HTMLSelectElement;
    // The default names what the house says now.
    expect(await screen.findByRole('option', { name: 'Use the house’s · English (US) · Monday, December 1, 3:30 PM' })).toBeTruthy();
    expect(pick.value).toBe('');
    // Every catalog language, and Arabic's own digits as a second entry.
    const values = within(pick).getAllByRole('option').map((option) => (option as HTMLOptionElement).value);
    expect(values).toEqual(expect.arrayContaining(['', 'en-US', 'en-GB', 'ar', 'ar-u-nu-arab']));
    expect(pick.getAttribute('aria-describedby')).toContain('screen-language-hint');

    fireEvent.change(pick, { target: { value: 'ar' } });
    await waitFor(() => expect(mocks.updatePanel).toHaveBeenCalledWith('kitchen', { locale: 'ar' }, 5));
    // The language's name holds Arabic letters, so it is isolated in the sentence.
    expect(await screen.findByText(/^Kitchen says its words in .*Arabic.* now\.$/)).toBeTruthy();
    // Right to left, said beside the choice and read with it.
    expect(screen.getByText(/Written right to left/)).toBeTruthy();
    expect((screen.getByLabelText('Language on this screen') as HTMLSelectElement).getAttribute('aria-describedby')).toContain('screen-language-rtl');

    fireEvent.change(screen.getByLabelText('Language on this screen'), { target: { value: '' } });
    await waitFor(() => expect(mocks.updatePanel).toHaveBeenLastCalledWith('kitchen', { locale: null }, 6));
    expect(await screen.findByText('Kitchen uses the house’s language now.')).toBeTruthy();
  });

  it('renames in place, with Undo', async () => {
    mocks.updatePanel.mockImplementation(async (_id: string, patch: Partial<PanelInfo>) => ({ ...KITCHEN, ...patch }));
    page();
    fireEvent.click(await screen.findByRole('button', { name: 'Rename Kitchen' }));
    const input = screen.getByLabelText('Name of Kitchen');
    fireEvent.change(input, { target: { value: 'Kitchen wall' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    fireEvent.blur(input);
    await waitFor(() => expect(mocks.updatePanel).toHaveBeenCalledWith('kitchen', { name: 'Kitchen wall' }, 5));
    expect(await screen.findByText('Renamed to Kitchen wall.')).toBeTruthy();
  });

  it('identifies itself, and says when it could not', async () => {
    mocks.identifyPanel.mockResolvedValueOnce({ delivered: 1 }).mockResolvedValueOnce({ delivered: 0 });
    page();
    fireEvent.click(await screen.findByRole('button', { name: 'Identify' }));
    expect(await screen.findByText('Kitchen is showing its name now.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Identify' }));
    expect(await screen.findByText(/Kitchen is not connected right now/)).toBeTruthy();
  });

  it('reloads its page from the menu, and says when it could not', async () => {
    mocks.reloadPanel.mockResolvedValueOnce({ delivered: 1 }).mockResolvedValueOnce({ delivered: 0 });
    page();
    const head = (await screen.findByRole('heading', { level: 1 })).closest('header')!;
    choose(head, 'Reload page');
    expect(await screen.findByText('Kitchen is reloading its page.')).toBeTruthy();
    expect(mocks.reloadPanel).toHaveBeenCalledWith('kitchen');
    choose(head, 'Reload page');
    expect(await screen.findByText(/Kitchen is not connected right now, so it cannot reload/)).toBeTruthy();
  });

  it('removes after asking, and goes back to the list', async () => {
    mocks.deletePanel.mockResolvedValue({ ok: true });
    const go = page();
    const head = (await screen.findByRole('heading', { level: 1 })).closest('header')!;
    choose(head, 'Remove Kitchen');
    await waitFor(() => expect(mocks.deletePanel).toHaveBeenCalledWith('kitchen'));
    expect(mocks.confirmDialog).toHaveBeenCalledWith(expect.objectContaining({ action: 'Remove screen' }));
    await waitFor(() => expect(go).toHaveBeenCalledWith(''));
  });

  it('saves night and waking from its one form', async () => {
    mocks.updatePanel.mockResolvedValue(KITCHEN);
    page();
    const editor = await screen.findByTestId('screen-policy-editor');
    fireEvent.click(within(within(editor).getByRole('group', { name: 'At night' })).getByRole('button', { name: 'Dimmed' }));
    fireEvent.click(within(editor).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.updatePanel).toHaveBeenCalled());
    const [, patch] = mocks.updatePanel.mock.calls[0] as [string, Partial<PanelInfo>];
    expect(patch.screen).toMatchObject({ night_mode: 'dim' });
  });

  it('keeps the entity its brightness follows, and saves the limits (#85)', async () => {
    mocks.getPanel.mockResolvedValue({
      ...KITCHEN,
      screen: { ...KITCHEN.screen, brightness_follows: 'sensor.hall_lux', brightness_min: 10, brightness_max: 100 },
    });
    mocks.updatePanel.mockResolvedValue(KITCHEN);
    page();
    const editor = await screen.findByTestId('screen-policy-editor');
    fireEvent.change(within(editor).getByLabelText('Brightest %'), { target: { value: '80' } });
    fireEvent.change(within(editor).getByLabelText('Dimmest %'), { target: { value: '15' } });
    fireEvent.click(within(editor).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.updatePanel).toHaveBeenCalled());
    const [, patch] = mocks.updatePanel.mock.calls[0] as [string, Partial<PanelInfo>];
    expect(patch.screen).toMatchObject({ brightness_follows: 'sensor.hall_lux', brightness_min: 15, brightness_max: 80 });
  });

  it('wakes for severe weather only when asked, and offers the night only then (#240)', async () => {
    mocks.updatePanel.mockResolvedValue(KITCHEN);
    page();
    const editor = await screen.findByTestId('screen-policy-editor');
    const wake = within(editor).getByLabelText('Wake this screen for a Severe or Extreme alert') as HTMLInputElement;
    const night = 'Also at night or while the room is asleep, for Extreme alerts only';
    expect(wake.checked).toBe(false);
    expect(within(editor).queryByLabelText(night)).toBeNull();
    fireEvent.click(wake);
    expect((within(editor).getByLabelText(night) as HTMLInputElement).checked).toBe(false);
    fireEvent.click(within(editor).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.updatePanel).toHaveBeenCalled());
    const [, patch] = mocks.updatePanel.mock.calls[0] as [string, Partial<PanelInfo>];
    expect(patch.screen).toMatchObject({ wake_for_weather: true, wake_for_weather_at_night: false });
  });

  it('offers an OK-to-wake clock, off until asked, and holds the save until it has a start (#136)', async () => {
    mocks.updatePanel.mockResolvedValue(KITCHEN);
    page();
    const editor = await screen.findByTestId('screen-policy-editor');
    const on = within(editor).getByLabelText('Show an OK-to-wake clock on this screen') as HTMLInputElement;
    expect(on.checked).toBe(false);
    expect(within(editor).queryByLabelText('School days (Mon to Fri)')).toBeNull();
    fireEvent.click(on);
    // This screen has no night of its own to start the moon with.
    expect(within(editor).getByText('Give a time, or set this screen’s night above.')).toBeTruthy();
    expect((within(editor).getByRole('button', { name: 'Save' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(within(editor).getByLabelText(/^Moon from/), { target: { value: '19:00' } });
    fireEvent.change(within(editor).getByLabelText('School days (Mon to Fri)'), { target: { value: '06:45' } });
    fireEvent.change(within(editor).getByLabelText(/^Almost time, minutes before/), { target: { value: '90' } });
    // No light is touched unless one is picked: its levels are not offered.
    expect(within(editor).queryByLabelText('OK to get up %')).toBeNull();
    fireEvent.click(within(editor).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.updatePanel).toHaveBeenCalled());
    const [, patch] = mocks.updatePanel.mock.calls[0] as [string, Partial<PanelInfo>];
    expect(patch.screen?.ok_to_wake).toEqual({
      enabled: true, weekday_time: '06:45', weekend_time: '07:30', start: '19:00',
      almost_minutes: 60, ok_minutes: 30, brightness: 5,
      light: null, light_night: 0, light_almost: 10, light_ok: 40,
    });
  });

  it('leaves the OK-to-wake clock off when nobody touches it (#136)', async () => {
    mocks.updatePanel.mockResolvedValue(KITCHEN);
    page();
    const editor = await screen.findByTestId('screen-policy-editor');
    fireEvent.click(within(editor).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.updatePanel).toHaveBeenCalled());
    const [, patch] = mocks.updatePanel.mock.calls[0] as [string, Partial<PanelInfo>];
    expect(patch.screen?.ok_to_wake?.enabled).toBe(false);
  });

  it('offers no limits until an entity is followed', async () => {
    page();
    const editor = await screen.findByTestId('screen-policy-editor');
    expect(within(editor).getByText('Brightness follows')).toBeTruthy();
    expect(within(editor).queryByLabelText('Brightest %')).toBeNull();
  });
});

describe('its device', () => {
  it('says its disk and clock once they are off', async () => {
    mocks.getPanel.mockResolvedValue({ ...KITCHEN, health: { ...KITCHEN.health, disk_free_mb: 90 }, browser_clock_skew_s: 420 });
    page(vi.fn(), 'device');
    expect(await screen.findByText('Almost full: 90 MB free')).toBeTruthy();
    expect(screen.getByText('7 min ahead of the server')).toBeTruthy();
  });
});

describe('its diagnostics', () => {
  it('shows the token once after asking, and revokes after asking', async () => {
    mocks.rotatePanelToken.mockResolvedValue({ token: 'tok-2', kiosk_url: 'http://server/panel?token=tok-2' });
    mocks.revokePanelToken.mockResolvedValue({ ...KITCHEN, has_token: false });
    page(vi.fn(), 'diagnostics');
    fireEvent.click(await screen.findByRole('button', { name: 'New token' }));
    await waitFor(() => expect(mocks.rotatePanelToken).toHaveBeenCalledWith('kitchen'));
    expect((await screen.findByTestId('kiosk-url')).textContent).toContain('token=tok-2');
    fireEvent.click(screen.getByRole('button', { name: 'Revoke token' }));
    await waitFor(() => expect(mocks.revokePanelToken).toHaveBeenCalledWith('kitchen'));
  });

  it('does not rotate when the dialog is declined', async () => {
    mocks.confirmDialog.mockResolvedValue(false);
    page(vi.fn(), 'diagnostics');
    fireEvent.click(await screen.findByRole('button', { name: 'New token' }));
    await waitFor(() => expect(mocks.confirmDialog).toHaveBeenCalled());
    expect(mocks.rotatePanelToken).not.toHaveBeenCalled();
  });

  it('says a missing screen is gone, with the way back', async () => {
    const { ApiError } = await import('../../api');
    mocks.getPanel.mockRejectedValue(new ApiError('not found', 404));
    page();
    expect(await screen.findByText(/There is no screen here/)).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Screens' })).toBeTruthy();
  });
});
