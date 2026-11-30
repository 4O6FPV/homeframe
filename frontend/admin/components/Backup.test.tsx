/**
 * The Backup and Single dashboard cards (#116).
 *
 * The behaviours worth pinning are the ones a person could get burned by:
 * the 409 confirm flow must not restore when declined, must pass
 * `replace`/`overwrite` only after an explicit yes, and a partial restore
 * must surface its problems rather than claim success.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api', () => {
  class MockApiError extends Error {
    constructor(
      message: string,
      readonly status: number,
      readonly detail?: unknown,
    ) {
      super(message);
    }
  }
  return {
    ApiError: MockApiError,
    api: {
      exportBackup: vi.fn(),
      restoreBackup: vi.fn(),
      getDashboard: vi.fn(),
      importDashboard: vi.fn(),
      auditTrail: vi.fn(),
    },
  };
});

import { ApiError, api } from '../api';
import { AuditTrail, Backup, DashboardTransfer } from './Backup';

const mocked = api as unknown as {
  exportBackup: ReturnType<typeof vi.fn>;
  restoreBackup: ReturnType<typeof vi.fn>;
  getDashboard: ReturnType<typeof vi.fn>;
  importDashboard: ReturnType<typeof vi.fn>;
  auditTrail: ReturnType<typeof vi.fn>;
};

function backupFile(contents: unknown = { format_version: 1, dashboards: [] }): File {
  return new File([typeof contents === 'string' ? contents : JSON.stringify(contents)], 'homeframe-backup.json', {
    type: 'application/json',
  });
}

function chooseFile(container: HTMLElement, file: File) {
  const input = container.querySelector('input[type="file"]');
  if (!input) throw new Error('no file input rendered');
  fireEvent.change(input, { target: { files: [file] } });
}

beforeEach(() => {
  // jsdom has no object URLs; the download path only needs them to exist.
  Object.assign(URL, {
    createObjectURL: vi.fn(() => 'blob:test'),
    revokeObjectURL: vi.fn(),
  });
});

afterEach(() => {
  vi.restoreAllMocks();
  mocked.exportBackup.mockReset();
  mocked.restoreBackup.mockReset();
  mocked.getDashboard.mockReset();
  mocked.importDashboard.mockReset();
  mocked.auditTrail.mockReset();
});

describe('Backup card', () => {
  it('says what the file contains and what a restore does not bring back', () => {
    render(<Backup />);
    expect(screen.getByText(/Credentials are deliberately left out/)).toBeTruthy();
    expect(screen.getByText(/re-enter the Home Assistant token/)).toBeTruthy();
  });

  it('downloads the export as a dated JSON file', async () => {
    mocked.exportBackup.mockResolvedValue({ format_version: 1 });
    render(<Backup />);
    fireEvent.click(screen.getByRole('button', { name: 'Download backup' }));
    await waitFor(() => expect(mocked.exportBackup).toHaveBeenCalled());
    await waitFor(() => expect(URL.createObjectURL).toHaveBeenCalled());
    expect(screen.getByRole('status').textContent).toMatch(/Backup downloaded/);
  });

  it('restores without a confirm when the server does not object', async () => {
    mocked.restoreBackup.mockResolvedValue({
      ok: true,
      restored: { dashboards: 2, profiles: 5 },
      problems: [],
      panels_need_reprovisioning: false,
    });
    const onRestored = vi.fn();
    const { container } = render(<Backup onRestored={onRestored} />);
    chooseFile(container, backupFile());
    await waitFor(() =>
      expect(screen.getByRole('status').textContent).toMatch(/Restored 7 records/),
    );
    expect(mocked.restoreBackup).toHaveBeenCalledWith({ format_version: 1, dashboards: [] }, false);
    expect(onRestored).toHaveBeenCalled();
    expect(screen.getByText(/2 dashboards, 5 profiles/)).toBeTruthy();
  });

  it('does not replace anything when the 409 confirm is declined', async () => {
    mocked.restoreBackup.mockRejectedValue(
      new ApiError('This instance already has 3 dashboard(s). Pass replace=true to overwrite.', 409),
    );
    vi.spyOn(window, 'confirm').mockReturnValue(false);
    const { container } = render(<Backup />);
    chooseFile(container, backupFile());
    await waitFor(() =>
      expect(screen.getByRole('status').textContent).toMatch(/cancelled — nothing was changed/),
    );
    expect(mocked.restoreBackup).toHaveBeenCalledTimes(1);
    expect(String(vi.mocked(window.confirm).mock.calls[0]?.[0])).toMatch(/already has 3 dashboard/);
  });

  it('retries with replace=true after the 409 confirm is accepted', async () => {
    mocked.restoreBackup
      .mockRejectedValueOnce(new ApiError('This instance already has 3 dashboard(s).', 409))
      .mockResolvedValueOnce({
        ok: true,
        restored: { dashboards: 3 },
        problems: [],
        panels_need_reprovisioning: true,
      });
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    const { container } = render(<Backup />);
    chooseFile(container, backupFile());
    await waitFor(() =>
      expect(screen.getByRole('status').textContent).toMatch(/Restored 3 records/),
    );
    expect(mocked.restoreBackup).toHaveBeenLastCalledWith(
      { format_version: 1, dashboards: [] },
      true,
    );
    // Restored panels have no tokens; the card has to say so.
    expect(screen.getByText(/set each one up again/i)).toBeTruthy();
  });

  it('reports a partial restore as a problem, not a success', async () => {
    mocked.restoreBackup.mockResolvedValue({
      ok: false,
      restored: { dashboards: 1 },
      problems: ["dashboard 'broken': name must not be empty"],
      panels_need_reprovisioning: false,
    });
    const { container } = render(<Backup />);
    chooseFile(container, backupFile());
    // A failure is announced as an alert, not a status — and the problem
    // list beneath it is an alert note of its own, so read them all.
    await waitFor(() =>
      expect(screen.getAllByRole('alert').map((node) => node.textContent).join(' ')).toMatch(
        /1 could not be restored/,
      ),
    );
    expect(screen.getByText(/'broken': name must not be empty/)).toBeTruthy();
  });

  it('rejects a file that is not JSON without calling the server', async () => {
    const { container } = render(<Backup />);
    chooseFile(container, backupFile('{not json'));
    await waitFor(() =>
      expect(screen.getByRole('alert').textContent).toMatch(/not a JSON file/),
    );
    expect(mocked.restoreBackup).not.toHaveBeenCalled();
  });
});

describe('Backup card, replace mode', () => {
  it('asks before the server is even called, and sends replace=true only after a yes', async () => {
    mocked.restoreBackup.mockResolvedValue({
      ok: true,
      restored: { dashboards: 3 },
      problems: [],
      panels_need_reprovisioning: false,
    });
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    const { container } = render(<Backup />);
    fireEvent.click(screen.getByRole('button', { name: 'Replace' }));
    chooseFile(container, backupFile());
    await waitFor(() =>
      expect(screen.getByRole('status').textContent).toMatch(/cancelled — nothing was changed/),
    );
    expect(mocked.restoreBackup).not.toHaveBeenCalled();

    confirm.mockReturnValue(true);
    chooseFile(container, backupFile());
    await waitFor(() =>
      expect(screen.getByRole('status').textContent).toMatch(/Restored 3 records/),
    );
    expect(mocked.restoreBackup).toHaveBeenCalledWith({ format_version: 1, dashboards: [] }, true);
  });
});

describe('Audit trail', () => {
  const entries = [
    { at: '2026-08-19T14:02:11+00:00', actor: 'alex', action: 'panel.token', target: 'kitchen', outcome: 'ok', detail: {} },
    { at: '2026-08-18T09:00:00+00:00', actor: 'alex', action: 'mqtt.configure', target: null, outcome: 'ok', detail: { host: 'broker', port: 1883 } },
  ];

  it('renders the trail as a table, newest first, with ids as identifiers', async () => {
    mocked.auditTrail.mockResolvedValue({ entries });
    render(<AuditTrail />);
    const rows = await screen.findAllByRole('row');
    // A head row and one per entry, in the server's (newest-first) order.
    expect(rows).toHaveLength(3);
    expect(rows[1]!.textContent).toMatch(/panel\.token/);
    expect(rows[1]!.textContent).toMatch(/kitchen/);
    expect(rows[2]!.textContent).toMatch(/host=broker · port=1883/);
    expect(screen.getAllByText('alex')[0]!.tagName).toBe('CODE');
    expect(mocked.auditTrail).toHaveBeenCalledWith(50);
  });

  it('shows more by asking for a bigger page, and stops offering when the trail is exhausted', async () => {
    // Two entries back for a page of 50 means there is nothing more to show.
    mocked.auditTrail.mockResolvedValue({ entries });
    render(<AuditTrail />);
    await screen.findAllByRole('row');
    expect(screen.queryByRole('button', { name: 'Show more' })).toBeNull();
  });

  it('asks for the next page when the first came back full', async () => {
    const full = Array.from({ length: 50 }, (_, i) => ({ ...entries[0]!, at: `2026-08-0${(i % 9) + 1}T00:00:00+00:00` }));
    mocked.auditTrail.mockResolvedValue({ entries: full });
    render(<AuditTrail />);
    const more = await screen.findByRole('button', { name: 'Show more' });
    fireEvent.click(more);
    await waitFor(() => expect(mocked.auditTrail).toHaveBeenLastCalledWith(100));
  });

  it('is one dim sentence when nothing has been recorded', async () => {
    mocked.auditTrail.mockResolvedValue({ entries: [] });
    render(<AuditTrail />);
    expect(await screen.findByText(/Nothing recorded yet/)).toBeTruthy();
  });
});

describe('Single dashboard card', () => {
  const dashboards = [
    {
      id: 'kitchen',
      name: 'Kitchen',
      profile_id: 'pi-15in-1080p',
      type: 'wall',
      version: 3,
      updated_at: '2026-07-01T00:00:00Z',
      published: true,
      widget_count: 4,
    },
  ];

  it('exports the selected dashboard as a JSON file', async () => {
    mocked.getDashboard.mockResolvedValue({ id: 'kitchen', name: 'Kitchen' });
    render(<DashboardTransfer dashboards={dashboards} />);
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'kitchen' } });
    fireEvent.click(screen.getByRole('button', { name: 'Export' }));
    await waitFor(() => expect(mocked.getDashboard).toHaveBeenCalledWith('kitchen'));
    await waitFor(() => expect(URL.createObjectURL).toHaveBeenCalled());
  });

  it('imports a dashboard file and reports server warnings', async () => {
    mocked.importDashboard.mockResolvedValue({
      ok: true,
      dashboard: { id: 'kitchen', name: 'Kitchen' },
      warnings: ["Device profile 'odd' does not exist on this instance."],
    });
    const onImported = vi.fn();
    const { container } = render(
      <DashboardTransfer dashboards={dashboards} onImported={onImported} />,
    );
    chooseFile(container, backupFile({ id: 'kitchen', name: 'Kitchen' }));
    await waitFor(() =>
      expect(screen.getByRole('status').textContent).toMatch(/Imported "Kitchen" as a draft/),
    );
    expect(screen.getByRole('status').textContent).toMatch(/does not exist on this instance/);
    expect(onImported).toHaveBeenCalled();
  });

  it('only overwrites an existing dashboard after an explicit confirm', async () => {
    mocked.importDashboard
      .mockRejectedValueOnce(new ApiError("A dashboard with id 'kitchen' already exists.", 409))
      .mockResolvedValueOnce({
        ok: true,
        dashboard: { id: 'kitchen', name: 'Kitchen' },
        warnings: [],
      });
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    const { container } = render(<DashboardTransfer dashboards={dashboards} />);
    chooseFile(container, backupFile({ id: 'kitchen' }));
    await waitFor(() =>
      expect(screen.getByRole('status').textContent).toMatch(/Imported "Kitchen"/),
    );
    expect(mocked.importDashboard).toHaveBeenNthCalledWith(1, { id: 'kitchen' });
    expect(mocked.importDashboard).toHaveBeenNthCalledWith(2, { id: 'kitchen' }, true);
  });
});
