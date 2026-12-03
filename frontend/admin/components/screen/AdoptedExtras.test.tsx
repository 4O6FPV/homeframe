/**
 * A Kiosk Satellite screen's page (#84): its voice satellite and speaker are
 * shown as Kiosk Satellite's, and its remote admin can be given afterwards.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ kioskRemote: vi.fn() }));

vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});

import type { PanelInfo } from '../../api';
import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin.json';
import { HandledByApp, SatelliteRemote } from './AdoptedExtras';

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
