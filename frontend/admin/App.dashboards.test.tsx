/**
 * The dashboards list as the bench (design.md § Workbench).
 *
 * What a row owes the person scanning it: the board's name as the way in, the
 * profile it is built for, its pages, which panel is showing it and whether
 * that panel is alive, and whether the wall has what the draft has. And only
 * what the server said — a summary without the newer fields gets "Published"
 * and nothing invented beside it.
 */

import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { statusScreen, WithHouseStatus } from './lib/houseStatus.testutil';
import { DashboardList } from './components/Boards';
import type { DashboardSummary, PanelInfo } from './api';
import type { DeviceProfile } from './types';

const PROFILE = {
  id: 'pi-15in-1080p',
  name: 'Pi 15″ 1080p',
  width: 1920,
  height: 1080,
  orientation: 'landscape',
  scale: 1,
  grid: { columns: 8, row_height: 40, gap: 8 },
  safe_area: { top: 0, right: 0, bottom: 0, left: 0 },
  device_class: 'pi-hdmi',
  schema_version: 1,
} as unknown as DeviceProfile;

function summary(overrides: Partial<DashboardSummary> = {}): DashboardSummary {
  return {
    id: 'kitchen',
    name: 'Kitchen',
    profile_id: 'pi-15in-1080p',
    type: 'standard',
    version: 4,
    updated_at: '2026-08-19T08:00:00Z',
    published: true,
    published_version: 3,
    has_unpublished_changes: false,
    widget_count: 12,
    pages: [
      { id: 'home', name: 'Home' },
      { id: 'media', name: 'Media' },
    ],
    ...overrides,
  };
}

function panel(overrides: Partial<PanelInfo> = {}): PanelInfo {
  return {
    id: 'kitchen',
    name: 'Kitchen panel',
    dashboard_id: 'kitchen',
    has_token: true,
    last_seen: new Date(Date.now() - 12_000).toISOString(),
    screen_connected: true,
    ...overrides,
  };
}

function renderList(
  dashboards: DashboardSummary[], panels?: PanelInfo[], onOpen = vi.fn(),
  screens = (panels ?? []).map((p) => statusScreen({ id: p.id, state: 'working' })),
) {
  render(
    <WithHouseStatus screens={screens}>
    <DashboardList
      dashboards={dashboards}
      profiles={[PROFILE]}
      panels={panels}
      error={null}
      onOpen={onOpen}
      onDeleted={vi.fn()}
    />
    </WithHouseStatus>,
  );
  return onOpen;
}

describe('the dashboards list', () => {
  it('reads each board as the glass it drives', () => {
    renderList([summary()], [panel()]);
    const row = screen.getByRole('listitem');
    // Name in display weight, no id (ADMIN-UX-PLAN §10.4), the profile as words.
    expect(within(row).getByRole('button', { name: 'Kitchen' })).toBeTruthy();
    expect(row.querySelector('code')).toBeNull();
    expect(row.textContent).toContain('Pi 15″ 1080p · 1920×1080');
  });

  it('names the screen showing the board, and its verdict from the house status', () => {
    renderList([summary()], [panel()]);
    const panels = within(screen.getByRole('listitem')).getByLabelText('Screens showing this board');
    expect(panels.textContent).toBe('Kitchen panel · Working');
    expect(panels.querySelector('.hda-chip--ok')).toBeTruthy();
  });

  it('says when the screen showing the board has gone quiet, in alert voice', () => {
    const quiet = panel();
    renderList([summary()], [quiet], vi.fn(), [statusScreen({ id: quiet.id, state: 'offline' })]);
    const panels = within(screen.getByRole('listitem')).getByLabelText('Screens showing this board');
    expect(panels.textContent).toBe('Kitchen panel · Offline');
    expect(panels.querySelector('.hda-chip--alert')).toBeTruthy();
  });

  it('says when no panel shows the board, and nothing before the panels have answered', () => {
    renderList([summary()], []);
    expect(screen.getByText('Not on any screen')).toBeTruthy();
  });

  it('holds its tongue about panels until they have been polled', () => {
    renderList([summary()], undefined);
    expect(screen.queryByText('Not on any screen')).toBeNull();
    expect(within(screen.getByRole('listitem')).getByLabelText('Screens showing this board').textContent).toBe('—');
  });

  it('shows the live version, a draft, or that the draft has moved on', () => {
    renderList(
      [
        summary({ id: 'live', name: 'Live' }),
        summary({ id: 'draft', name: 'Draft only', published: false, published_version: null }),
        summary({ id: 'moved', name: 'Moved on', has_unpublished_changes: true }),
      ],
      [],
    );
    const [live, draft, moved] = screen.getAllByRole('listitem');
    expect(within(live!).getByText('Published v3').className).toContain('hda-chip--ok');
    expect(within(draft!).getByText('Draft')).toBeTruthy();
    expect(within(moved!).getByText('Unpublished changes').className).toContain('hda-chip--warn');
  });

  it('invents nothing when the server does not report a version or drift', () => {
    const old = summary();
    delete old.published_version;
    delete old.has_unpublished_changes;
    delete old.pages;
    renderList([old], []);
    expect(screen.getByText('Published')).toBeTruthy();
  });

  it('opens a board from its name and from Open', () => {
    const onOpen = renderList([summary()], []);
    fireEvent.click(screen.getByRole('button', { name: 'Kitchen' }));
    fireEvent.click(screen.getByRole('button', { name: 'Open' }));
    expect(onOpen).toHaveBeenCalledTimes(2);
    expect(onOpen).toHaveBeenCalledWith('kitchen');
  });

  it('offers View as panel only for a board that is on a wall', () => {
    renderList([summary({ id: 'draft', name: 'Draft only', published: false })], []);
    expect(screen.queryByRole('button', { name: 'View as panel' })).toBeNull();
  });

  it('lists a retired grid board to delete, never to open, view or show as live', () => {
    const onOpen = renderList([summary({ kind: 'grid' })], []);
    const row = screen.getByRole('listitem');
    expect(within(row).getByText('Retired grid board')).toBeTruthy();
    expect(within(row).queryByText(/Published/)).toBeNull();
    expect(within(row).queryByRole('button', { name: 'Kitchen' })).toBeNull();
    expect(within(row).queryByRole('button', { name: 'Open' })).toBeNull();
    expect(within(row).queryByRole('button', { name: 'View as panel' })).toBeNull();
    expect(within(row).getByRole('button', { name: 'Delete' })).toBeTruthy();
    expect(onOpen).not.toHaveBeenCalled();
  });

  it('offers no way to make a board from nothing: a window is built for its room', () => {
    renderList([summary({ kind: 'window' })], []);
    expect(screen.queryByRole('button', { name: /New dashboard|New from Home Assistant/ })).toBeNull();
  });

  it('says what a board is and where to build one when there is none', () => {
    renderList([], []);
    expect(screen.getByText('No boards yet')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Build a room’s board' }).getAttribute('href')).toBe('#/rooms');
  });
});
