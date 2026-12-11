/**
 * A Kiosk Satellite screen's page (#84): its voice satellite and speaker are
 * shown as Kiosk Satellite's, and its remote admin can be given afterwards.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ kioskRemote: vi.fn(), kioskRest: vi.fn() }));

vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});

import type { PanelInfo } from '../../api';
import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin';
import { HandledByApp, RestBrightnessNote, RestTablet, SatelliteRemote, isRestTablet } from './AdoptedExtras';

registerCatalog('en', adminWords);

function panel(extra: Partial<PanelInfo> = {}): PanelInfo {
  return {
    id: 'kitchen', name: 'Kitchen', kind: 'kiosk', kiosk_app: 'kiosk_satellite', kiosk_ref: 'dev1',
    kiosk_health: {
      voice_entity: 'assist_satellite.ks_kitchen_assist_satellite',
      speaker_entity: null,
      sets_page: false,
    },
    ...extra,
  } as PanelInfo;
}

describe('a Kiosk Satellite screen', () => {
  beforeEach(() => vi.clearAllMocks());

  it('shows its voice satellite and speaker as handled by Kiosk Satellite', () => {
    render(<HandledByApp panel={panel()} />);
    const handled = screen.getByLabelText('Handled by Kiosk Satellite');
    expect(handled.textContent).toContain('Voice assistant');
    expect(handled.textContent).toContain('assist_satellite.ks_kitchen_assist_satellite');
    expect(handled.textContent).toContain('Speaker');
    expect(screen.getAllByText(/handled by Kiosk Satellite/)).toHaveLength(2);
  });

  it('shows nothing for an app that leaves voice and speaker alone', () => {
    const { container } = render(<HandledByApp panel={panel({ kiosk_app: 'freekiosk' })} />);
    expect(container.textContent).toBe('');
  });

  it('takes its remote admin password and says what happened', async () => {
    mocks.kioskRemote.mockResolvedValue({
      ok: true, device_configured: true, device_error: null, note: 'Kiosk Satellite has been sent this screen’s page.',
    });
    render(<SatelliteRemote panel={panel()} />);
    expect(screen.getByText(/cannot send Kiosk Satellite this screen’s page yet/)).toBeTruthy();
    const connect = screen.getByRole('button', { name: 'Connect remote admin' }) as HTMLButtonElement;
    expect(connect.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText('Remote admin password'), { target: { value: 'secret' } });
    fireEvent.click(connect);
    await waitFor(() => expect(mocks.kioskRemote).toHaveBeenCalledWith('kitchen', { password: 'secret' }));
    expect(await screen.findByText('Kiosk Satellite has been sent this screen’s page.')).toBeTruthy();
    expect((screen.getByLabelText('Remote admin password') as HTMLInputElement).value).toBe('');
  });
});

describe('a FreeKiosk reached through its REST API (#263)', () => {
  beforeEach(() => vi.clearAllMocks());
  const tablet = () => panel({ kiosk_app: 'freekiosk', kiosk_ref: 'rest:192.0.2.40:8080', kiosk_health: null });

  it('is told apart from a FreeKiosk on the broker', () => {
    expect(isRestTablet(tablet())).toBe(true);
    expect(isRestTablet(panel({ kiosk_app: 'freekiosk', kiosk_ref: 'freekiosk/lobby' }))).toBe(false);
    expect(isRestTablet(panel())).toBe(false);
  });

  it('sends only what was typed, then empties the key field', async () => {
    mocks.kioskRest.mockResolvedValue({ ok: true, device_configured: true, device_error: null, note: 'FreeKiosk answered.' });
    const onChanged = vi.fn();
    render(<RestTablet panel={tablet()} onChanged={onChanged} />);
    const save = screen.getByRole('button', { name: 'Test and save' }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    expect((screen.getByLabelText('New address') as HTMLInputElement).placeholder).toBe('192.0.2.40:8080');
    const key = screen.getByLabelText('New API key') as HTMLInputElement;
    expect(key.type).toBe('password');
    expect(key.value).toBe('');
    fireEvent.change(key, { target: { value: 'new-key' } });
    fireEvent.click(save);
    await waitFor(() => expect(mocks.kioskRest).toHaveBeenCalledWith('kitchen', { api_key: 'new-key' }));
    expect(await screen.findByText('FreeKiosk answered.')).toBeTruthy();
    expect(key.value).toBe('');
    expect(onChanged).toHaveBeenCalled();
  });

  it('can say the tablet has no key now, and move it', async () => {
    mocks.kioskRest.mockResolvedValue({ ok: true, device_configured: true, device_error: null, note: 'ok' });
    render(<RestTablet panel={tablet()} />);
    fireEvent.change(screen.getByLabelText('New address'), { target: { value: ' 192.0.2.41 ' } });
    fireEvent.click(screen.getByLabelText('FreeKiosk has no API key now'));
    fireEvent.click(screen.getByRole('button', { name: 'Test and save' }));
    await waitFor(() => expect(mocks.kioskRest).toHaveBeenCalledWith('kitchen', { address: '192.0.2.41', api_key: '' }));
  });

  it('says why when FreeKiosk does not answer, and keeps what was typed', async () => {
    mocks.kioskRest.mockRejectedValue(new Error('FreeKiosk refused the API key.'));
    render(<RestTablet panel={tablet()} />);
    fireEvent.change(screen.getByLabelText('New API key'), { target: { value: 'typo' } });
    fireEvent.click(screen.getByRole('button', { name: 'Test and save' }));
    expect(await screen.findByText('FreeKiosk refused the API key.')).toBeTruthy();
    expect((screen.getByLabelText('New API key') as HTMLInputElement).value).toBe('typo');
  });
});

describe('the brightness note of a REST FreeKiosk (#263)', () => {
  it('stands on a REST tablet and nowhere else', () => {
    const rest = render(<RestBrightnessNote panel={panel({ kiosk_app: 'freekiosk', kiosk_ref: 'rest:192.0.2.40:8080' })} />);
    expect(rest.container.textContent).toContain('App Brightness Control');
    rest.unmount();
    const mqtt = render(<RestBrightnessNote panel={panel({ kiosk_app: 'freekiosk', kiosk_ref: 'freekiosk/lobby' })} />);
    expect(mqtt.container.textContent).toBe('');
  });
});
