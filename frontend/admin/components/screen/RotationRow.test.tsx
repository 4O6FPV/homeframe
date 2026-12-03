/**
 * A screen's Rotation row (RotationRow): the turn and the mirror save as one
 * transform; "not set" shows what the agent read back and changes nothing;
 * each kind of screen says who turns it; a tablet gets Android's orientations
 * and no Flip.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { PanelInfo } from '../../api';
import adminWords from '../../../src/i18n/en/admin.json';
import { registerCatalog } from '../../../src/core/i18n.js';

registerCatalog('en', adminWords);

const mocks = vi.hoisted(() => ({ tabletDisplay: vi.fn() }));
vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});

import { RotationRow, partsOf, rotationWords, transformFor } from './RotationRow';

const PI: PanelInfo = {
  id: 'frame', name: 'Hall frame', kind: 'agent', platform: 'pi', dashboard_id: null, has_token: true,
  rotation: null, rotation_by: 'agent',
  health: { agent_version: '0.5.0', display_transform: '90', rotate_ok: true, touch_follows: null },
} as unknown as PanelInfo;

function row(panel: PanelInfo) {
  const onSave = vi.fn(async () => undefined);
  const onChanged = vi.fn();
  render(<RotationRow panel={panel} onSave={onSave} onChanged={onChanged} />);
  return { onSave, onChanged };
}

beforeEach(() => {
  mocks.tabletDisplay.mockReset();
});

describe('the names', () => {
  it('turns a quarter and a mirror into wlroots transforms and back', () => {
    expect(transformFor(0, false)).toBe('normal');
    expect(transformFor(270, false)).toBe('270');
    expect(transformFor(0, true)).toBe('flipped');
    expect(transformFor(90, true)).toBe('flipped-90');
    expect(partsOf('flipped-180')).toEqual([180, true]);
    expect(partsOf('normal')).toEqual([0, false]);
    expect(partsOf(null)).toEqual([0, false]);
  });

  it('says where the top of the picture ends up', () => {
    expect(rotationWords('90')).toBe('Turned 90° clockwise: the top of the picture is at the screen’s right edge.');
    expect(rotationWords('flipped')).toContain('Not turned and mirrored left to right');
  });
});

describe('a Pi with the agent', () => {
  it('shows the turn the agent read back while nothing is set here, and changes nothing', () => {
    const { onSave } = row(PI);
    const turns = screen.getByRole('group', { name: 'Rotation, clockwise' });
    expect(turns.querySelector('[aria-pressed="true"]')?.textContent).toBe('90°');
    expect(screen.getByText(/Not set here yet/)).toBeTruthy();
    expect(screen.getByRole('img', { name: /Turned 90° clockwise/ })).toBeTruthy();
    expect(onSave).not.toHaveBeenCalled();
    // Picking one sets it here; Undo goes back to the turn it had, not to "not set".
    fireEvent.click(screen.getByRole('button', { name: '180°' }));
    expect(onSave).toHaveBeenLastCalledWith({ rotation: '180' }, expect.any(Function), { rotation: '90' });
  });

  it('saves a turn, and Flip keeps the turn and mirrors it', () => {
    const { onSave } = row({ ...PI, rotation: '90' } as PanelInfo);
    fireEvent.click(screen.getByRole('button', { name: '180°' }));
    expect(onSave).toHaveBeenLastCalledWith({ rotation: '180' }, expect.any(Function), { rotation: '90' });
    fireEvent.click(screen.getByLabelText('Flip (mirror)'));
    expect(onSave).toHaveBeenLastCalledWith({ rotation: 'flipped-90' }, expect.any(Function), { rotation: '90' });
  });

  it('picking the turn it already has saves nothing', () => {
    const { onSave } = row({ ...PI, rotation: '90' } as PanelInfo);
    fireEvent.click(screen.getByRole('button', { name: '90°' }));
    expect(onSave).not.toHaveBeenCalled();
  });

  it('says when touch does not follow yet, and when the agent is too old', () => {
    row({ ...PI, rotation: '270', health: { ...PI.health, touch_follows: false } } as PanelInfo);
    expect(screen.getByText(/Taps on this touchscreen do not turn with it yet/)).toBeTruthy();
  });

  it('says an older agent applies it once it updates', () => {
    row({ ...PI, health: { agent_version: '0.4.3' } } as PanelInfo);
    expect(screen.getByText(/too old to turn it from here/)).toBeTruthy();
  });

  it('says why the agent cannot turn it', () => {
    row({ ...PI, health: { ...PI.health, rotate_ok: false, rotate_why_not: 'no-wlr-randr' } } as PanelInfo);
    expect(screen.getByText(/missing wlr-randr/)).toBeTruthy();
  });
});

describe('a screen turned by its page', () => {
  it('is labeled the fallback, with its limits', () => {
    row({ ...PI, kind: 'kiosk', platform: null, rotation: 'flipped-270', rotation_by: 'browser', health: {} } as unknown as PanelInfo);
    expect(screen.getByText(/Fallback: this screen’s page turns itself in the browser/)).toBeTruthy();
    expect(screen.getByText(/system keyboard stay as they are/)).toBeTruthy();
    expect((screen.getByLabelText('Flip (mirror)') as HTMLInputElement).checked).toBe(true);
  });
});

describe('the tablet app', () => {
  it('offers Android’s orientations, no Flip, and saves the tablet’s own setting', async () => {
    mocks.tabletDisplay.mockResolvedValue({});
    const tablet = {
      ...PI, platform: 'android', rotation_by: 'android', tablet_display: { orientation: 'auto' },
    } as unknown as PanelInfo;
    const { onSave, onChanged } = row(tablet);
    expect(screen.queryByLabelText('Flip (mirror)')).toBeNull();
    expect(screen.getByText(/Android cannot mirror the picture/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Portrait, upside down' }));
    await waitFor(() => expect(mocks.tabletDisplay).toHaveBeenCalledWith('frame', { orientation: 'portrait_reverse' }));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
    expect(onSave).not.toHaveBeenCalled();
  });
});
