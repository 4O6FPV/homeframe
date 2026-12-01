/**
 * Settings → System → Report a problem (ReportProblem.tsx), against a stubbed
 * API: building shows exactly the text a download holds and what was hidden,
 * the issue link is offered only when there is a project to report to, and
 * crash summaries are offered only when a DSN is set.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin.json';

registerCatalog('en', adminWords);

const mocks = vi.hoisted(() => ({
  buildProblemReport: vi.fn(),
  problemReportSettings: vi.fn(),
  saveProblemReportSettings: vi.fn(),
}));
vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});

import { hiddenSummary, ReportProblem } from './ReportProblem';

const REPORT = {
  report: { redacted: { name: 2, ip: 1 } },
  file_name: 'homeframe-report-x.json',
  file_text: '{\n  "about": "<ip-1>"\n}\n',
  issue_title: 't',
  issue_body: 'b',
  issue_url: 'https://github.com/o/r/issues/new?title=t&body=b',
};

beforeEach(() => {
  mocks.problemReportSettings.mockResolvedValue({ extra_words: ['Elm Street'], send_crash_summaries: false, crash_summaries_available: false });
  mocks.buildProblemReport.mockResolvedValue(REPORT);
});
afterEach(() => vi.clearAllMocks());

describe('report a problem', () => {
  it('previews exactly what a download holds, and links the issue', async () => {
    render(<ReportProblem />);
    fireEvent.change(screen.getByRole('textbox', { name: /What went wrong/ }), { target: { value: 'TV froze' } });
    fireEvent.click(screen.getByRole('button', { name: 'Build the report' }));
    await waitFor(() => expect(mocks.buildProblemReport).toHaveBeenCalledWith('TV froze'));
    expect((await screen.findByTestId('problem-report-text')).textContent).toBe(REPORT.file_text);
    expect(screen.getByText('Hidden: 2 names, 1 IP address.')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Open a GitHub issue' }).getAttribute('href')).toBe(REPORT.issue_url);
  });

  it('says where to send it when there is no project to report to', async () => {
    mocks.buildProblemReport.mockResolvedValue({ ...REPORT, issue_url: null });
    render(<ReportProblem />);
    fireEvent.click(screen.getByRole('button', { name: 'Build the report' }));
    expect(await screen.findByText(/no GitHub project to report to yet/)).toBeTruthy();
    expect(screen.queryByRole('link', { name: 'Open a GitHub issue' })).toBeNull();
  });

  it('offers crash summaries only with somewhere to send them', async () => {
    const { unmount } = render(<ReportProblem />);
    expect(await screen.findByText(/Crash summaries cannot be sent/)).toBeTruthy();
    expect(screen.queryByRole('switch')).toBeNull();
    unmount();
    mocks.problemReportSettings.mockResolvedValue({ extra_words: [], send_crash_summaries: false, crash_summaries_available: true });
    mocks.saveProblemReportSettings.mockResolvedValue({ extra_words: [], send_crash_summaries: true, crash_summaries_available: true });
    render(<ReportProblem />);
    const toggle = await screen.findByRole('switch', { name: 'Send anonymous crash summaries' });
    expect(toggle.getAttribute('aria-checked')).toBe('false');
    fireEvent.click(toggle);
    await waitFor(() => expect(mocks.saveProblemReportSettings).toHaveBeenCalledWith({ extra_words: [], send_crash_summaries: true }));
  });

  it('says nothing was hidden when nothing was', () => {
    expect(hiddenSummary({})).toBe('Nothing needed hiding.');
  });
});
