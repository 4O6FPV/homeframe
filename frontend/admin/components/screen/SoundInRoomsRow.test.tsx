/**
 * A screen's "Sound in other rooms" choice on its page (SoundInRoomsRow,
 * #265): not there until the feature is on and the screen can share its
 * sound; muting the screen for its room's speaker is the default.
 */

import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import type { PanelInfo } from '../../api';
import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin';

import { SoundInRoomsRow } from './SoundInRoomsRow';

registerCatalog('en', adminWords);

const hall = (over: Partial<PanelInfo> = {}): PanelInfo => ({
  id: 'hall', name: 'Hallway', kind: 'agent', dashboard_id: null, has_token: true, last_seen: null,
  revision: 4, ...over,
} as PanelInfo);

const SWITCH = 'Keep this screen’s own speakers';

describe('SoundInRoomsRow', () => {
  it('is not there for a screen the server does not offer it on', () => {
    const view = render(<SoundInRoomsRow panel={hall()} onSave={async () => undefined} />);
    expect(view.container.innerHTML).toBe('');
    view.unmount();
    // A saved choice alone does not show it: the feature may be off again.
    const kept = render(<SoundInRoomsRow panel={hall({ sound_keep_speakers: true })} onSave={async () => undefined} />);
    expect(kept.container.innerHTML).toBe('');
  });

  it('is off by default: the room’s speaker plays and the screen is muted', () => {
    render(<SoundInRoomsRow panel={hall({ sound_rooms: true })} onSave={async () => undefined} />);
    expect(screen.getByRole('switch', { name: SWITCH }).getAttribute('aria-checked')).toBe('false');
    expect(screen.getByText(/run ahead of the other rooms/)).toBeTruthy();
    expect(screen.getByText(/a second or two behind the picture/)).toBeTruthy();
  });

  it('saves the choice as the screen’s own, and says what changed in words', () => {
    const onSave = vi.fn(async () => undefined);
    render(<SoundInRoomsRow panel={hall({ sound_rooms: true })} onSave={onSave} />);
    fireEvent.click(screen.getByRole('switch', { name: SWITCH }));
    expect(onSave).toHaveBeenCalledTimes(1);
    const [patch, said, before] = onSave.mock.calls[0] as unknown as [Partial<PanelInfo>, (next: PanelInfo) => string, Partial<PanelInfo>];
    expect(patch).toEqual({ sound_keep_speakers: true });
    expect(before).toEqual({ sound_keep_speakers: false });
    expect(said(hall({ sound_keep_speakers: true }))).toContain('Hallway keeps its own speakers');
    expect(said(hall({ sound_keep_speakers: false }))).toContain('Hallway mutes its own speakers');
  });
});
