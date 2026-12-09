/**
 * A screen's own Now Playing switch on its page (NowPlayingRow, #202): on
 * unless it was turned off, and saved as the screen's `now_playing`.
 */

import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import type { PanelInfo } from '../../api';
import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin';

import { NowPlayingRow } from './NowPlayingRow';

registerCatalog('en', adminWords);

const hall = (over: Partial<PanelInfo> = {}): PanelInfo => ({
  id: 'hall', name: 'Hallway', kind: 'agent', dashboard_id: null, has_token: true, last_seen: null,
  revision: 4, ...over,
} as PanelInfo);

describe('NowPlayingRow', () => {
  it('is on for a screen that never set it, and off only when turned off', () => {
    for (const [panel, checked] of [[hall(), 'true'], [hall({ now_playing: true }), 'true'], [hall({ now_playing: false }), 'false']] as const) {
      const view = render(<NowPlayingRow panel={panel} onSave={async () => undefined} />);
      expect(screen.getByRole('switch', { name: 'Show Now Playing on this screen' }).getAttribute('aria-checked')).toBe(checked);
      view.unmount();
    }
  });

  it('saves the switch as the screen’s own, and says what changed in words', () => {
    const onSave = vi.fn(async () => undefined);
    render(<NowPlayingRow panel={hall()} onSave={onSave} />);
    fireEvent.click(screen.getByRole('switch', { name: 'Show Now Playing on this screen' }));
    expect(onSave).toHaveBeenCalledTimes(1);
    const [patch, said, before] = onSave.mock.calls[0] as unknown as [Partial<PanelInfo>, (next: PanelInfo) => string, Partial<PanelInfo>];
    expect(patch).toEqual({ now_playing: false });
    expect(before).toEqual({ now_playing: true });
    expect(said(hall({ now_playing: false }))).toContain('Hallway no longer shows Now Playing.');
    expect(said(hall({ now_playing: true }))).toContain('Hallway shows Now Playing again.');
  });
});
