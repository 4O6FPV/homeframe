/**
 * "Watch on this screen" on a screen's Device tab (WallWatch, #234): offered
 * only where the hardware can, with a plain reason where it cannot; off by
 * default; YouTube its own switch, which says that it contacts YouTube.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { PanelInfo } from '../../api';
import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin';

const mocks = vi.hoisted(() => ({ updatePanel: vi.fn(), sendToScreen: vi.fn(), watchCommand: vi.fn() }));

vi.mock('../../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api')>()),
  api: mocks,
}));

import { WallWatch } from './WallWatch';

registerCatalog('en', adminWords);

const kitchen = (over: Partial<PanelInfo> = {}): PanelInfo => ({
  id: 'kitchen', name: 'Kitchen', kind: 'agent', dashboard_id: null, has_token: true, last_seen: null,
  revision: 7, watch_capable: true, watch_why_not: null, watch_now: null,
  wall_watch: { enabled: false, youtube: false, volume: 40 }, ...over,
} as PanelInfo);

describe('WallWatch', () => {
  beforeEach(() => {
    for (const mock of Object.values(mocks)) mock.mockReset();
  });

  it('is not offered where the hardware cannot, and says why in plain words', () => {
    render(<WallWatch panel={kitchen({ watch_capable: false, watch_why_not: 'no-video-decode' })} onChanged={() => undefined} />);
    expect(screen.queryByRole('switch')).toBeNull();
    expect(screen.getByText('Not available on this screen.')).toBeTruthy();
    expect(screen.getByText(/not decoding video on the graphics card/)).toBeTruthy();
  });

  it('has a sentence for every reason the server gives', () => {
    for (const why of ['not-a-pc', 'not-measured', 'graphics-driver', 'slow-cpu', 'few-cores', 'low-memory',
      'no-gpu-compositing', 'no-video-decode', 'tier-pinned']) {
      expect(adminWords[`admin.watch.why.${why}`], why).toBeTruthy();
    }
  });

  it('is off by default, and shows nothing more until it is on', () => {
    render(<WallWatch panel={kitchen()} onChanged={() => undefined} />);
    expect(screen.getByRole('switch', { name: 'Play video on this screen itself' }).getAttribute('aria-checked')).toBe('false');
    expect(screen.queryByRole('switch', { name: 'Allow YouTube videos' })).toBeNull();
  });

  it('turns on with the rest of the setting kept', async () => {
    const onChanged = vi.fn();
    mocks.updatePanel.mockResolvedValue(kitchen({ wall_watch: { enabled: true, youtube: false, volume: 40 } }));
    render(<WallWatch panel={kitchen()} onChanged={onChanged} />);
    fireEvent.click(screen.getByRole('switch', { name: 'Play video on this screen itself' }));
    await waitFor(() => expect(mocks.updatePanel).toHaveBeenCalledWith(
      'kitchen', { wall_watch: { enabled: true, youtube: false, volume: 40 } }, 7));
    expect(await screen.findByText('Kitchen can play video itself now.')).toBeTruthy();
    expect(onChanged).toHaveBeenCalled();
  });

  it('says that YouTube is contacted, and only then offers the link box', async () => {
    const on = kitchen({ wall_watch: { enabled: true, youtube: false, volume: 40 } });
    const view = render(<WallWatch panel={on} onChanged={() => undefined} />);
    expect(screen.getByText(/this screen connects to YouTube/)).toBeTruthy();
    expect(screen.queryByLabelText('YouTube link')).toBeNull();
    view.unmount();

    mocks.sendToScreen.mockResolvedValue({ ok: true });
    render(<WallWatch panel={kitchen({ wall_watch: { enabled: true, youtube: true, volume: 40 } })} onChanged={() => undefined} />);
    fireEvent.change(screen.getByLabelText('YouTube link'), { target: { value: ' https://youtu.be/dQw4w9WgXcQ ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Play on this screen' }));
    await waitFor(() => expect(mocks.sendToScreen).toHaveBeenCalledWith('kitchen', 'https://youtu.be/dQw4w9WgXcQ'));
    expect(await screen.findByText('Playing on Kitchen.')).toBeTruthy();
  });

  it('asks for a starting volume only where the screen’s speaker has no level of its own', () => {
    const on = { enabled: true, youtube: false, volume: 40 };
    const view = render(<WallWatch panel={kitchen({ wall_watch: on })} onChanged={() => undefined} />);
    expect(screen.getByLabelText('Starting volume')).toBeTruthy();
    view.unmount();

    render(<WallWatch panel={kitchen({ wall_watch: on, watch_own_volume: true })} onChanged={() => undefined} />);
    expect(screen.queryByLabelText('Starting volume')).toBeNull();
    expect(screen.getByText(/plays at this screen’s speaker volume/)).toBeTruthy();
  });

  it('shows what is playing with a Stop', async () => {
    mocks.watchCommand.mockResolvedValue({ ok: true });
    render(<WallWatch
      panel={kitchen({
        wall_watch: { enabled: true, youtube: true, volume: 40 },
        watch_now: { kind: 'plex', state: 'playing', title: 'A Film', position_s: 1, duration_s: 2, volume: 40, muted: false },
      })}
      onChanged={() => undefined}
    />);
    expect(screen.getByText(/A Film/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Stop' }));
    await waitFor(() => expect(mocks.watchCommand).toHaveBeenCalledWith('kitchen', 'stop'));
  });
});
