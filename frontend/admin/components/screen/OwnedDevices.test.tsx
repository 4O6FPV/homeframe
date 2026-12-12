import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ ownedDevices: vi.fn(), updatePanel: vi.fn(), standalone: vi.fn() }));
const picker = vi.hoisted(() => ({ last: null as null | { label: string; domains?: string[]; value: string[]; onChange: (ids: string[]) => void } }));
vi.mock('../EntityPicker', () => ({
  EntityListPicker: (props: { label: string; domains?: string[]; value: string[]; onChange: (ids: string[]) => void }) => {
    picker.last = props;
    return <p>{props.label} picker: {props.value.join(' ')}</p>;
  },
}));
vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});

import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin';
import type { PanelInfo } from '../../api';
import type { OwnedDevice, OwnedDevices as Catalog } from '../../api/panels';
import { OWN_DOMAINS, OwnDevice } from './OwnDevice';
import { OwnedDevices } from './OwnedDevices';

registerCatalog('en', adminWords);

function device(over: Partial<OwnedDevice>): OwnedDevice {
  return {
    id: 'shelly_wall_display_xl', name: 'Shelly Wall Display XL', group: 'wall_panel', android: 'Android 11',
    way: 'app', frame: false, width: 1280, height: 752, inches: 10.1, ppi: 147, tier: 'standard', level: 'beta',
    limits: ['Never make Homeframe the home app.'], steps: ['Turn on ADB over Wi-Fi.', 'Set it up as a tablet.'],
    entities: 'The relay as a switch, each button as an event entity.',
    sources: [{ label: 'Shelly: Wall Display XL', url: 'https://kb.shelly.cloud/knowledge-base/shelly-wall-display-xl' }],
    read_on: '2026-12-12',
    ...over,
  };
}

const CATALOG: Catalog = {
  devices: [
    device({}),
    device({ id: 'nspanel_pro', name: 'Sonoff NSPanel Pro (86 type)', android: 'Android 8.1', way: 'browser', tier: 'low',
      width: 480, height: 480, inches: 3.95, ppi: 172, limits: ['It runs Android 8.1: it is a browser screen.'] }),
    device({ id: 'shelly_wall_display', name: 'Shelly Wall Display (first model) and X2', way: 'none',
      width: null, height: null, inches: null, ppi: null, limits: ['It cannot be a Homeframe screen.'], steps: ['Keep it as it is.'] }),
    device({ id: 'frameo_11', name: 'Frameo photo frame, Android 11 or later', group: 'photo_frame', frame: true,
      width: null, height: null, inches: null, ppi: null, tier: 'low' }),
  ],
  readers: [{ client: 'kindle', name: 'TRMNL for Kindle', url: 'https://github.com/usetrmnl/trmnl-kindle',
    needs: 'A jailbroken Kindle with KUAL.', models: ['Kindle Paperwhite'] }],
  min_android: 'Android 11', min_webview: 93, read_on: '2026-12-12',
};

beforeEach(() => {
  mocks.ownedDevices.mockReset().mockResolvedValue(CATALOG);
  mocks.standalone.mockReset().mockResolvedValue({ ha_configured: true });
  picker.last = null;
  mocks.updatePanel.mockReset();
});

describe('Add a screen: a device you already own', () => {
  it('says what a device cannot do before anything is started, and where it was read', async () => {
    render(<OwnedDevices />);
    const pick = await screen.findByLabelText('Your device');
    // Nothing is chosen for anybody.
    expect(document.querySelector('[data-owned-device]')).toBeNull();
    expect(within(pick).getByRole('group', { name: 'Wall displays' })).toBeTruthy();
    expect(within(pick).getByRole('group', { name: 'Photo frames' })).toBeTruthy();

    fireEvent.change(pick, { target: { value: 'shelly_wall_display_xl' } });
    const shown = document.querySelector<HTMLElement>('[data-owned-device="shelly_wall_display_xl"]')!;
    expect(within(shown).getByText('Not yet run on a real device')).toBeTruthy();
    expect(within(shown).getByText('Never make Homeframe the home app.')).toBeTruthy();
    expect(shown.textContent).toContain('1,280 × 752 pixels, 10.1 inches, about 147 pixels an inch.');
    // The limits come before the steps.
    const limits = shown.querySelector('[data-owned-limits]')!;
    const steps = shown.querySelector('[data-owned-steps]')!;
    expect(limits.compareDocumentPosition(steps) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(shown).getByRole('link', { name: 'Set it up as a tablet' }).getAttribute('href')).toBe('#/screens/add/tablet');
    expect(within(shown).getByRole('link', { name: 'Shelly: Wall Display XL' }).getAttribute('href')).toContain('kb.shelly.cloud');
    expect(shown.textContent).toContain('Read on 2026-12-12:');
    expect(within(shown).getByRole('link', { name: 'File a device report' })).toBeTruthy();
  });

  it('sends an older device to a browser, and one that cannot be a screen nowhere', async () => {
    render(<OwnedDevices />);
    const pick = await screen.findByLabelText('Your device');
    fireEvent.change(pick, { target: { value: 'nspanel_pro' } });
    expect(screen.getByRole('link', { name: 'Pair it by its code' }).getAttribute('href')).toBe('#/screens/add/browser');
    expect(screen.getByRole('link', { name: 'Or adopt its kiosk app' }).getAttribute('href')).toBe('#/screens/add/kiosk');
    expect(screen.queryByRole('link', { name: 'Set it up as a tablet' })).toBeNull();

    fireEvent.change(pick, { target: { value: 'shelly_wall_display' } });
    expect(screen.getByText('Cannot be a Homeframe screen')).toBeTruthy();
    expect(screen.getByText('What to do instead')).toBeTruthy();
    expect(screen.queryByRole('link', { name: 'Pair it by its code' })).toBeNull();
    expect(screen.queryByRole('link', { name: 'Set it up as a tablet' })).toBeNull();
  });

  it('points e-readers at the E-ink page', async () => {
    render(<OwnedDevices />);
    const readers = await screen.findByRole('region', { name: 'Kindle and Kobo e-readers' });
    expect(within(readers).getByRole('link', { name: 'TRMNL for Kindle' })).toBeTruthy();
    expect(within(readers).getByRole('link', { name: 'Add an e-reader' }).getAttribute('href')).toBe('#/screens/eink');
  });

  it('says when the list could not be read, with a way to ask again', async () => {
    mocks.ownedDevices.mockRejectedValueOnce(new Error('offline'));
    render(<OwnedDevices />);
    expect((await screen.findByRole('alert')).textContent).toContain('Could not read the devices');
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByLabelText('Your device')).toBeTruthy();
  });
});

describe('a screen: its device and its own controls', () => {
  const panel = (over: Partial<PanelInfo> = {}) => ({
    id: 'hall', name: 'Hall', revision: 4, device_model: null, own_entities: [], ...over,
  }) as unknown as PanelInfo;

  it('offers only devices that can be a screen, and saves the one chosen', async () => {
    const changed = vi.fn();
    mocks.updatePanel.mockResolvedValue(panel({ device_model: 'nspanel_pro' }));
    render(<OwnDevice panel={panel()} onChanged={changed} />);
    const pick = await screen.findByLabelText('Device');
    await waitFor(() => expect(within(pick).getAllByRole('option').length).toBe(4));
    expect(within(pick).queryByRole('option', { name: /first model/ })).toBeNull();
    fireEvent.change(pick, { target: { value: 'nspanel_pro' } });
    await waitFor(() => expect(mocks.updatePanel).toHaveBeenCalledWith('hall', { device_model: 'nspanel_pro' }, 4));
    await waitFor(() => expect(changed).toHaveBeenCalled());
  });

  it('keeps the device\'s limits beside a screen that is one', async () => {
    render(<OwnDevice panel={panel({ device_model: 'shelly_wall_display_xl' })} onChanged={() => undefined} />);
    expect(await screen.findByText('Never make Homeframe the home app.')).toBeTruthy();
    expect(screen.getByText(/Not yet run on a real device/)).toBeTruthy();
    expect(screen.getByText('The relay as a switch, each button as an event entity.')).toBeTruthy();
  });

  it('picks its relays and buttons from Home Assistant, never typed', async () => {
    mocks.updatePanel.mockResolvedValue(panel({ own_entities: ['switch.hall_display', 'event.hall_display_button_1'] }));
    render(<OwnDevice panel={panel({ own_entities: ['switch.hall_display'] })} onChanged={() => undefined} />);
    const field = document.querySelector('[data-own-entities]') as HTMLElement;
    // No box to type ids into.
    expect(field.querySelector('textarea')).toBeNull();
    expect(picker.last?.label).toBe('Its relays, buttons and sensors');
    expect(picker.last?.domains).toEqual(OWN_DOMAINS);
    expect(picker.last?.value).toEqual(['switch.hall_display']);
    const save = screen.getByRole('button', { name: 'Save its controls' }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);

    act(() => picker.last!.onChange(['switch.hall_display', 'event.hall_display_button_1']));
    expect(save.disabled).toBe(false);
    fireEvent.click(save);
    await waitFor(() => expect(mocks.updatePanel).toHaveBeenCalledWith(
      'hall', { own_entities: ['switch.hall_display', 'event.hall_display_button_1'] }, 4,
    ));
    expect(await screen.findByText('Saved. 2 entities are linked.')).toBeTruthy();
  });

  it('holds a screen to twelve', () => {
    render(<OwnDevice panel={panel()} onChanged={() => undefined} />);
    act(() => picker.last!.onChange(Array.from({ length: 13 }, (_, n) => `switch.relay_${n}`)));
    expect(screen.getByRole('alert').textContent).toContain('At most 12');
    expect((screen.getByRole('button', { name: 'Save its controls' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('says why there is nothing to pick in a house without Home Assistant', async () => {
    mocks.standalone.mockResolvedValue({ ha_configured: false });
    render(<OwnDevice panel={panel()} onChanged={() => undefined} />);
    expect(await screen.findByText(/this house is not connected to one/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Save its controls' })).toBeNull();
    // The device itself can still be chosen.
    expect(screen.getByLabelText('Device')).toBeTruthy();
  });
});
