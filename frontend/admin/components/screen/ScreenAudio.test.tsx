import { render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  tabletSpeaker: vi.fn(),
  tabletVolume: vi.fn(),
  setTabletVolume: vi.fn(),
  updatePanel: vi.fn(),
}));
vi.mock('../../api', async (original) => ({ ...(await original<typeof import('../../api')>()), api: mocks }));

import { ScreenAudio, playsOn, quietLine } from './ScreenAudio';
import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin';
import type { PanelInfo } from '../../api';

const base = { id: 'hall', name: 'Hall', has_token: true, kind: 'agent' };
const tablet = { ...base, platform: 'android', screen: { night_start: '22:00', night_end: '07:00' } } as unknown as PanelInfo;
const wall = { ...base, kind: 'kiosk' } as unknown as PanelInfo;

describe('a screen\'s Audio page (#128)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    registerCatalog('en', adminWords);
    mocks.tabletVolume.mockResolvedValue({
      percent: null, levels: { replies: null, announcements: null, calls: null, alarms: null },
    });
  });

  it('says where a screen plays', () => {
    expect(playsOn(tablet)).toBe('tablet');
    expect(playsOn({ ...base, platform: 'linux' } as unknown as PanelInfo)).toBe('itself');
    expect(playsOn(wall)).toBe('room');
  });

  it('puts the speaker, levels, quiet hours, intercom and chime on one page for a tablet', () => {
    render(<ScreenAudio panel={tablet} />);
    for (const name of ['Plays on', 'Speaker', 'Sound levels', 'Quiet hours', 'Intercom', 'Message chime']) {
      expect(screen.getByRole('region', { name })).toBeTruthy();
    }
    const quiet = screen.getByRole('region', { name: 'Quiet hours' });
    expect(quiet.textContent).toContain('Quiet from 22:00 to 07:00.');
    expect(within(quiet).getByRole('link').getAttribute('href')).toBe('#/screens/panel/hall');
    expect(within(screen.getByRole('region', { name: 'Speaker' })).getByLabelText('Lower the music for chimes and messages')).toBeTruthy();
  });

  it('shows a screen that is not a tablet no speaker, levels or intercom', () => {
    render(<ScreenAudio panel={wall} />);
    expect(screen.queryByRole('region', { name: 'Speaker' })).toBeNull();
    expect(screen.queryByRole('region', { name: 'Sound levels' })).toBeNull();
    expect(screen.queryByRole('region', { name: 'Intercom' })).toBeNull();
    expect(screen.getByRole('region', { name: 'Message chime' })).toBeTruthy();
    expect(quietLine(wall)).toBe('No night window is set.');
  });
});
