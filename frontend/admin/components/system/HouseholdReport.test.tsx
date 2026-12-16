/**
 * Settings → System → Household report (#239), against a stubbed API: off by
 * default and saying nothing is kept, the switch, the two periods, each
 * screen's numbers, features used / not used / not counted with a link to
 * each feature's page, the download, and the delete behind a confirm.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { HouseReport, HouseReportFeature, HouseReportPeriod, HouseReportScreen } from '../../api';
import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin';

registerCatalog('en', adminWords);

const mocks = vi.hoisted(() => ({
  houseReport: vi.fn(),
  setHouseReport: vi.fn(),
  deleteHouseReport: vi.fn(),
  downloadHouseReport: vi.fn(),
  confirm: vi.fn(),
  refreshFeatures: vi.fn(),
}));
vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return {
    ...real,
    api: {
      ...real.api,
      houseReport: mocks.houseReport,
      setHouseReport: mocks.setHouseReport,
      deleteHouseReport: mocks.deleteHouseReport,
      downloadHouseReport: mocks.downloadHouseReport,
    },
  };
});
vi.mock('../ui/confirm', () => ({ confirmDialog: mocks.confirm }));
vi.mock('../features/useFeatures', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../features/useFeatures')>()),
  refreshFeatures: mocks.refreshFeatures,
}));

import { HouseholdReport } from './HouseholdReport';

function row(over: Partial<HouseReportScreen>): HouseReportScreen {
  return {
    key: 'panel:kitchen', source: 'panel', id: 'kitchen', name: 'Kitchen wall', active_days: 7, uptime_percent: 99.2,
    online_minutes: 10_000, self_restarts: 0, watchdog_recoveries: 0, reconnects: 0, asked_restarts: 0,
    updates: { tried: 0, ok: 0 },
    ...over,
  };
}

function feature(over: Partial<HouseReportFeature>): HouseReportFeature {
  return {
    id: 'music_mode', name: 'Whole-home music', enabled: true, help_article: 'music-mode',
    counted: true, used_days: 3, uses: 'few', last_used: '2026-12-10',
    ...over,
  };
}

function period(days: number, over: Partial<HouseReportPeriod> = {}): HouseReportPeriod {
  const screens = [
    row({}),
    row({ key: 'panel:hall', id: 'hall', name: 'Hall tablet', uptime_percent: 91.5, self_restarts: 2, watchdog_recoveries: 1, reconnects: 3, asked_restarts: 1, updates: { tried: 2, ok: 1 } }),
    row({ key: 'tv:3', source: 'tv', id: '3', name: null, active_days: 0, uptime_percent: null }),
  ];
  return {
    days, days_recorded: days === 7 ? 7 : 12, from: '2026-12-01', to: '2026-12-11',
    screens_total: 3, screens_active: 2, screens,
    updates: { tried: 2, ok: 1 },
    features: [
      feature({}),
      feature({ id: 'intercom', name: 'Intercom', help_article: 'intercom', used_days: 0, uses: 'none', last_used: null }),
      feature({ id: 'weather', name: 'Weather', help_article: 'weather', counted: false, used_days: null, uses: null, last_used: null }),
      feature({ id: 'vacuum', name: 'Robot vacuum', enabled: false, used_days: 0, uses: 'none', last_used: null }),
    ],
    ...over,
  };
}

function report(over: Partial<HouseReport> = {}): HouseReport {
  return {
    enabled: true, stays_local: true, keep_days: 90, sample_minutes: 5, days_kept: 12, since: '2026-11-30',
    periods: { 7: period(7), 30: period(30, { screens_active: 3 }) },
    ...over,
  };
}

const OFF = report({ enabled: false, days_kept: 0, since: null });

describe('Household report', () => {
  beforeEach(() => {
    Object.values(mocks).forEach((mock) => mock.mockReset());
    mocks.refreshFeatures.mockResolvedValue(null);
  });

  it('is off until switched on, says it stays on this server, and shows nothing kept', async () => {
    mocks.houseReport.mockResolvedValue(OFF);
    mocks.setHouseReport.mockResolvedValue(report({ days_kept: 0, since: null }));
    render(<HouseholdReport />);
    const toggle = await screen.findByRole('switch', { name: 'Keep a household report' });
    expect(toggle.getAttribute('aria-checked')).toBe('false');
    expect(screen.getByText(/stays on this server and is never sent anywhere/)).toBeTruthy();
    expect(screen.getByTestId('house-report-state').textContent).toBe('Off. Nothing is counted and nothing is kept.');
    expect(screen.queryByTestId('house-report-period')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Delete the report data' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Download as JSON' })).toBeNull();

    fireEvent.click(toggle);
    await waitFor(() => expect(mocks.setHouseReport).toHaveBeenCalledWith(true));
    expect((await screen.findByTestId('house-report-state')).textContent).toContain('for 90 days at most');
    expect(screen.getByTestId('house-report-empty').textContent).toContain('within 5 minutes');
    expect(mocks.refreshFeatures).toHaveBeenCalled();
  });

  it('shows 7 days, then 30: screens active, each screen, updates and features', async () => {
    mocks.houseReport.mockResolvedValue(report());
    render(<HouseholdReport />);
    expect((await screen.findByTestId('house-report-active')).textContent).toBe('2 of 3 screens active');
    expect(screen.getByTestId('house-report-period').getAttribute('data-days')).toBe('7');

    const hall = document.querySelector('[data-screen="panel:hall"]') as HTMLElement;
    expect(within(hall).getByRole('link', { name: 'Hall tablet' }).getAttribute('href')).toBe('#/screens/panel/hall');
    expect([...hall.querySelectorAll('td')].map((cell) => cell.textContent)).toEqual(['7', '91.5%', '2', '1', '3', '1', '1 of 2 worked']);
    const gone = document.querySelector('[data-screen="tv:3"]') as HTMLElement;
    expect(gone.textContent).toContain('A removed screen');
    expect(gone.textContent).toContain('No numbers');
    expect(within(gone).queryByRole('link')).toBeNull();
    expect(screen.getByTestId('house-report-updates').textContent).toBe('1 of 2 updates worked.');

    const used = screen.getByTestId('house-report-used');
    expect(within(used).getByRole('link', { name: 'Open Whole-home music' }).getAttribute('href')).toBe('#/features/music_mode');
    expect(used.textContent).toContain('a few times, on 3 days');
    expect(within(used).getByRole('link', { name: 'Help' }).getAttribute('href')).toBe('#help/music-mode');
    const unused = screen.getByTestId('house-report-unused');
    expect(within(unused).getByRole('link', { name: 'Open Intercom' }).getAttribute('href')).toBe('#/features/intercom');
    // A feature that is off is not "unused", and one that cannot be counted is not either.
    expect(unused.textContent).not.toContain('Robot vacuum');
    expect(unused.textContent).not.toContain('Weather');
    expect(document.querySelector('[data-feature="weather"]')).toBeTruthy();
    expect(document.querySelector('[data-feature="vacuum"]')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Last 30 days' }));
    await waitFor(() => expect(screen.getByTestId('house-report-period').getAttribute('data-days')).toBe('30'));
    expect(screen.getByTestId('house-report-active').textContent).toBe('3 of 3 screens active');
  });

  it('lists an e-ink display with the screens, linked to its page (#239)', async () => {
    const eink = row({ key: 'eink:hall-eink', source: 'eink', id: 'hall-eink', name: 'Hall e-ink', updates: { tried: 1, ok: 1 } });
    mocks.houseReport.mockResolvedValue(report({ periods: { 7: period(7, { screens: [eink] }), 30: period(30) } }));
    render(<HouseholdReport />);
    await screen.findByTestId('house-report-active');
    const line = document.querySelector('[data-screen="eink:hall-eink"]') as HTMLElement;
    expect(within(line).getByRole('link', { name: 'Hall e-ink' }).getAttribute('href')).toBe('#/screens/eink/hall-eink');
    expect(line.querySelector('th')?.textContent).toContain('E-ink display');
    expect(line.textContent).toContain('1 of 1 worked');
  });

  it('says what the house did: doorbell, announcements, camera popups, briefs (#239)', async () => {
    mocks.houseReport.mockResolvedValue(report({
      periods: {
        7: period(7, {
          moments: [
            { id: 'doorbell_answered', count: 3, days: 2 },
            { id: 'announcements', count: 1, days: 1 },
            { id: 'camera_popups', count: 0, days: 0 },
            { id: 'morning_briefs', count: 9, days: 5 },
          ],
        }),
        30: period(30),
      },
    }));
    render(<HouseholdReport />);
    const moments = await screen.findByTestId('house-report-moments');
    const line = (id: string) => (moments.querySelector(`[data-moment="${id}"]`) as HTMLElement).textContent;
    expect(line('doorbell_answered')).toBe('Doorbell answered3 times, on 2 days');
    expect(line('announcements')).toBe('AnnouncementsOnce, on 1 day');
    expect(line('camera_popups')).toBe('Camera popupsNot in this period');
    expect(line('morning_briefs')).toBe('Morning briefs shown9 times, on 5 days');

    // A report from before moments were counted shows no such list.
    fireEvent.click(screen.getByRole('button', { name: 'Last 30 days' }));
    await waitFor(() => expect(screen.getByTestId('house-report-period').getAttribute('data-days')).toBe('30'));
    expect(screen.queryByTestId('house-report-moments')).toBeNull();
  });

  it('downloads the summary as a file, JSON or CSV', async () => {
    mocks.houseReport.mockResolvedValue(report());
    mocks.downloadHouseReport.mockResolvedValue({ file_name: 'homeframe-household-report.csv', file_text: 'section\n' });
    const made = vi.fn(() => 'blob:report');
    Object.assign(URL, { createObjectURL: made, revokeObjectURL: vi.fn() });
    render(<HouseholdReport />);
    fireEvent.click(await screen.findByRole('button', { name: 'Download as CSV' }));
    await waitFor(() => expect(mocks.downloadHouseReport).toHaveBeenCalledWith('csv'));
    await waitFor(() => expect(made).toHaveBeenCalled());
    expect(await screen.findByText('Downloaded homeframe-household-report.csv.')).toBeTruthy();
    expect(screen.getByText(/never their names/)).toBeTruthy();
  });

  it('deletes the report data only after a confirm', async () => {
    mocks.houseReport.mockResolvedValue(report());
    mocks.deleteHouseReport.mockResolvedValue(report({ days_kept: 0, since: null }));
    mocks.confirm.mockResolvedValueOnce(false).mockResolvedValueOnce(true);
    render(<HouseholdReport />);
    const remove = await screen.findByRole('button', { name: 'Delete the report data' });
    expect(screen.getByText('12 days are kept.')).toBeTruthy();
    fireEvent.click(remove);
    await waitFor(() => expect(mocks.confirm).toHaveBeenCalledTimes(1));
    expect(mocks.deleteHouseReport).not.toHaveBeenCalled();
    fireEvent.click(remove);
    await waitFor(() => expect(mocks.deleteHouseReport).toHaveBeenCalledTimes(1));
    expect(await screen.findByText('The report data is deleted.')).toBeTruthy();
    expect(screen.queryByTestId('house-report-period')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Delete the report data' })).toBeNull();
  });

  it('keeps what was recorded readable while off, and says so', async () => {
    mocks.houseReport.mockResolvedValue(report({ enabled: false }));
    render(<HouseholdReport />);
    expect((await screen.findByTestId('house-report-state')).textContent).toContain('What was kept before is still here');
    expect(screen.getByTestId('house-report-period')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Delete the report data' })).toBeTruthy();
  });
});
