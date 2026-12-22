import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  espScreens: vi.fn(),
  listRooms: vi.fn(),
  addEspScreen: vi.fn(),
  deleteEspScreen: vi.fn(),
  newEspKey: vi.fn(),
  espConfig: vi.fn(),
  patchEspScreen: vi.fn(),
  getAppearance: vi.fn(),
}));
vi.mock('../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});
vi.mock('./ui/confirm', () => ({ confirmDialog: vi.fn(async () => true) }));

import { Esp, summaryLines } from './Esp';
import type { EspKeyed, EspListing, EspScreen, EspSummary } from '../api/esp';
import { statusScreen, WithHouseStatus } from '../lib/houseStatus.testutil';

const BOARDS = [
  { id: 'guition_4848s040', name: 'Guition ESP32-S3-4848S040 (4", 480x480)', width: 480, height: 480,
    rotations: [0, 180], note: 'Sold with or without a relay module; the relays are not in this config.',
    sources: [{ title: 'ESPHome device database: Guition ESP32-S3-4848S040', url: 'https://devices.esphome.io/devices/Guition-ESP32-S3-4848S040' }] },
  { id: 'sunton_8048s043c', name: 'Sunton ESP32-8048S043C (4.3", 800x480, capacitive)', width: 800, height: 480,
    rotations: [0, 180], note: '', sources: [{ title: 'ESPHome device database: Sunton-ESP32-8048S043C', url: 'https://devices.esphome.io/devices/Sunton-ESP32-8048S043C' }] },
];

function remote(overrides: Partial<EspScreen> = {}): EspScreen {
  return {
    id: 'kitchen-remote', name: 'Kitchen remote', kind: 'esp', model: 'guition_4848s040',
    model_name: BOARDS[0]!.name, width: 480, height: 480, room_id: 'kitchen', board_id: null, locale: null, rotation: 0,
    has_key: true, last_seen: new Date().toISOString(), firmware: 'ESPHome 2026.12.2', rssi: -58,
    ...overrides,
  };
}

const LISTING: EspListing = { screens: [remote()], boards: BOARDS, home_assistant: true, esphome_version: '2026.12.2' };
const ROOMS = [{ id: 'kitchen', name: 'Kitchen', occupancy_sources: [] }];
const SUMMARY: EspSummary = {
  home_assistant: true, controls: true, lights: 2, light_tiles: ['Ceiling', 'Counter'], scenes: ['Cooking'],
  climate: 'Heat', media: 'Speaker',
};
const KEYED: EspKeyed = {
  screen: remote({ id: 'den-remote', name: 'Den remote', last_seen: null }),
  key: 'hfs_secret',
  secrets: 'homeframe_screen_key_den_remote: "hfs_secret"\nhomeframe_screen_api_den_remote: "QUJD"\n',
  yaml: 'substitutions:\n  name: homeframe-den-remote\n',
  summary: SUMMARY,
};

function page(listing: EspListing = LISTING, focus?: string) {
  mocks.espScreens.mockResolvedValue(listing);
  return render(
    <WithHouseStatus screens={[statusScreen({ id: 'kitchen-remote', source: 'esp', kind: 'touch', state: 'working', detail: 'Checking in every minute.' })]}>
      <Esp focus={focus} />
    </WithHouseStatus>,
  );
}

describe('Screens → Small touchscreens', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.listRooms.mockResolvedValue({ rooms: ROOMS });
    mocks.addEspScreen.mockResolvedValue(KEYED);
    mocks.newEspKey.mockResolvedValue(KEYED);
    mocks.deleteEspScreen.mockResolvedValue({ deleted: 'kitchen-remote' });
    mocks.patchEspScreen.mockResolvedValue({ screen: remote() });
    mocks.getAppearance.mockResolvedValue({ locale: 'en-US' });
    mocks.espConfig.mockResolvedValue('substitutions:\n  name: homeframe-kitchen-remote\n');
  });

  it('lists each screen with its board, room and health line, and says it is beta and has one layout', async () => {
    page();
    const row = await screen.findByRole('listitem', { name: 'Kitchen remote' });
    expect((row)?.textContent).toContain('Guition ESP32-S3-4848S040');
    expect((row)?.textContent).toContain('Kitchen');
    expect((row)?.textContent).toContain('Wi-Fi -58 dBm');
    expect((row.querySelector('[data-esp-health]'))?.textContent).toContain('Checking in every minute.');
    expect(screen.getByText(/has been reported working/).textContent).toContain('ESPHome 2026.12.2');
    expect(screen.getByText(/one fixed layout/)).toBeTruthy();
    const download = within(row).getByRole('link', { name: 'Download config' });
    expect(download.getAttribute('href')).toContain('/api/esp/screens/kitchen-remote/config.yaml?server=');
  });

  it('adds a screen: the board, the room, then the keys once with what to do in Home Assistant', async () => {
    page();
    await screen.findByRole('listitem', { name: 'Kitchen remote' });
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Den remote' } });
    fireEvent.change(screen.getByLabelText(/^Board/), { target: { value: 'sunton_8048s043c' } });
    // Where the chosen board's pins came from is a link.
    expect(screen.getByRole('link', { name: /Sunton-ESP32-8048S043C/ }).getAttribute('href')).toBe(BOARDS[1]!.sources[0]!.url);
    fireEvent.change(screen.getByLabelText(/^Room/), { target: { value: 'kitchen' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add and write its config' }));
    await waitFor(() => expect(mocks.addEspScreen).toHaveBeenCalledWith(expect.objectContaining({
      name: 'Den remote', model: 'sunton_8048s043c', room_id: 'kitchen',
    })));
    expect(await screen.findByRole('heading', { name: /Den remote: its config/ })).toBeTruthy();
    expect((screen.getByLabelText("1. Add to ESPHome's secrets") as HTMLTextAreaElement).value).toBe(KEYED.secrets);
    expect((screen.getByLabelText(/^2\. Paste as a new device/) as HTMLTextAreaElement).value).toBe(KEYED.yaml);
    expect(screen.getByText(/Allow the device to perform Home Assistant actions/)).toBeTruthy();
    expect((document.querySelector('[data-esp-summary]'))?.textContent).toContain('Buttons: Ceiling, Counter, Cooking');
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    expect(await screen.findByRole('listitem', { name: 'Kitchen remote' })).toBeTruthy();
  });

  it('says what a house without Home Assistant gets, before anything is added', async () => {
    page({ ...LISTING, screens: [], home_assistant: false });
    expect(await screen.findByText(/has no buttons\. Buttons need Home Assistant/)).toBeTruthy();
    expect(screen.getByText('No small touchscreens yet')).toBeTruthy();
  });

  it('shows the config again, makes a new key, and removes', async () => {
    page();
    const row = await screen.findByRole('listitem', { name: 'Kitchen remote' });
    fireEvent.click(within(row).getByRole('button', { name: 'Config' }));
    expect((await within(row).findByLabelText(/Kitchen remote.*ESPHome config/) as HTMLTextAreaElement).value).toBe('substitutions:\n  name: homeframe-kitchen-remote\n');
    fireEvent.click(within(row).getByRole('button', { name: 'Remove' }));
    await waitFor(() => expect(mocks.deleteEspScreen).toHaveBeenCalledWith('kitchen-remote'));
    fireEvent.click(within(row).getByRole('button', { name: 'New key' }));
    await waitFor(() => expect(mocks.newEspKey).toHaveBeenCalledWith('kitchen-remote', expect.any(String)));
    expect(await screen.findByRole('heading', { name: /its config/ })).toBeTruthy();
  });

  it('changes its room and language afterwards, and says to install the config again', async () => {
    mocks.listRooms.mockResolvedValue({ rooms: [...ROOMS, { id: 'den', name: 'Den', occupancy_sources: [] }] });
    page();
    const row = await screen.findByRole('listitem', { name: 'Kitchen remote' });
    fireEvent.click(within(row).getByRole('button', { name: 'Settings' }));
    const group = within(row).getByRole('group', { name: 'Kitchen remote settings' });
    // Said before saving: the buttons are part of the config.
    expect(within(group).getByText(/download the config again and install it from ESPHome/)).toBeTruthy();
    fireEvent.change(within(group).getByLabelText('Room'), { target: { value: 'den' } });
    fireEvent.change(within(group).getByLabelText('Language on this screen'), { target: { value: 'en-GB' } });
    fireEvent.click(within(group).getByRole('button', { name: 'Save settings' }));
    await waitFor(() => expect(mocks.patchEspScreen).toHaveBeenCalledWith('kitchen-remote', { room_id: 'den', locale: 'en-GB', rotation: 0 }));
    expect((await within(row).findByText(/Now download the config again/)).textContent).toContain('ESPHome');
  });

  it('says a failure where it happened', async () => {
    mocks.espConfig.mockRejectedValue(new Error('Home Assistant is not reachable'));
    page();
    const row = await screen.findByRole('listitem', { name: 'Kitchen remote' });
    fireEvent.click(within(row).getByRole('button', { name: 'Config' }));
    expect((await within(row).findByRole('alert'))?.textContent).toContain('Home Assistant is not reachable');
  });
});

describe('what a config puts on the screen', () => {
  it('is said in sentences', () => {
    const lines = summaryLines(SUMMARY);
    expect(lines[0]).toBe('The time, the date, the weather and the alert of the moment.');
    expect(lines).toContain("A Lights button and brightness for the room's 2 lights.");
    expect(lines.some((line) => line.includes('play/pause for'))).toBe(true);
    expect(lines.some((line) => line.includes('the setpoint, up and down'))).toBe(true);
  });

  it('is plain about a room with no controls, and no Home Assistant', () => {
    expect(summaryLines({ ...SUMMARY, controls: false, lights: 0, light_tiles: [], scenes: [], climate: null, media: null }))
      .toHaveLength(2);
    expect(summaryLines({ ...SUMMARY, home_assistant: false })).toHaveLength(1);
    expect(summaryLines({ ...SUMMARY, lights: 1 })).toContain("A Lights button and brightness for the room's light.");
  });
});
