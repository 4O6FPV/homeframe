/**
 * Backup — everything as one file, a dashboard as one file, and who did what.
 *
 * Export is a download of the whole store; restore replaces or merges it.
 * Transfer moves a single board between houses. Both are the kind of thing
 * you do once and need to trust completely, so each says exactly what it did.
 * The audit trail (FR-SEC-7) sits beneath them because it is the other half
 * of trusting a store: not just "what is in it" but "who changed it, when".
 */

import { useCallback, useEffect, useRef, useState } from 'react';

import { ApiError, api } from '../api';
import type { AuditEntry, RestoreResult, DashboardSummary } from '../api';
import { confirmDialog } from './ui/confirm';
import { StatusLine, useAction } from './action';
import { Section } from './Shell';
import { Button, Empty, Field, FileButton, Id, Note, Segmented, Select, Table } from './ui/ad';
import { isolate } from '../../src/core/format.js';
import { formatLocale } from '../../src/core/i18n.js';

// --- backup (#116) ----------------------------------------------------------

/** Hand `data` to the browser as a JSON file download. */
function downloadJson(filename: string, data: unknown) {
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}

async function parseJsonFile(file: File): Promise<Record<string, unknown>> {
  // FileReader rather than File.text(): same reach, and it also works in the
  // jsdom the unit tests run in.
  const text = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error ?? new Error(`Could not read ${file.name}`));
    reader.readAsText(file);
  });
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    throw new Error(`${file.name} is not a JSON file.`);
  }
  if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
    throw new Error(`${file.name} does not look like an export from Homeframe.`);
  }
  return parsed as Record<string, unknown>;
}


/**
 * Whole-instance backup and restore, over the existing `/api/backup` pair.
 *
 * The export is deliberately credential-free (the API's own design), so the
 * section says exactly what the file is for and what a restore does not bring
 * back. Restore leads with the server's 409 — the server knows how many
 * dashboards are about to be replaced; the dialog repeats its words rather
 * than inventing its own count. The merge/replace choice is made before the
 * file is chosen, and "replace" asks once more even when the server would not.
 */
export function Backup({ onRestored }: { onRestored?: () => void }) {
  const { status, run } = useAction();
  const [result, setResult] = useState<RestoreResult | null>(null);
  const [mode, setMode] = useState<'merge' | 'replace'>('merge');
  const [pending, setPending] = useState<'export' | 'restore' | null>(null);

  const exportAll = async () => {
    setPending('export');
    await run('Preparing backup…', async () => {
      const backup = await api.exportBackup();
      downloadJson(`homeframe-backup-${new Date().toISOString().slice(0, 10)}.json`, backup);
      return 'Backup downloaded.';
    });
    setPending(null);
  };

  const restore = async (file: File) => {
    setPending('restore');
    await run('Restoring…', async () => {
      setResult(null);
      const backup = await parseJsonFile(file);
      let replace = mode === 'replace';
      if (replace) {
        // Replacing is the irreversible one, so it confirms before the server
        // is asked at all — the 409 below only fires when the server has
        // something to lose and was not told to replace.
        const sure = await confirmDialog({
          title: `Replace everything with ${file.name}?`,
          body: "This server's boards, screen sizes, rules, screens and rooms are replaced by the backup.",
          action: 'Replace & restore',
        });
        if (!sure) return 'Restore canceled — nothing was changed.';
      }
      let outcome: RestoreResult;
      try {
        outcome = await api.restoreBackup(backup, replace);
      } catch (error) {
        // 409 is the server's confirm step: it already holds dashboards and
        // wants to hear that replacing them is meant.
        if (!(error instanceof ApiError) || error.status !== 409) throw error;
        const confirmed = await confirmDialog({
          title: error.message,
          body: "Restoring replaces this server's boards, screen sizes, rules, "
            + 'screens and rooms with the backup.',
          action: 'Replace & restore',
        });
        if (!confirmed) return 'Restore canceled — nothing was changed.';
        replace = true;
        outcome = await api.restoreBackup(backup, true);
      }
      setResult(outcome);
      onRestored?.();
      const total = Object.values(outcome.restored).reduce((sum, count) => sum + count, 0);
      if (!outcome.ok) {
        throw new Error(
          `Restored ${total} records, but ${outcome.problems.length} could not be ` +
            'restored — details below.',
        );
      }
      return `Restored ${total} records.`;
    });
    setPending(null);
  };

  return (
    <Section
      id="backup-all"
      title="Everything as one file"
      hint="Every collection that is not a secret — boards and their published copies, device profiles, rules, screens and TVs with their settings, rooms, alerts, groups, people, screensavers, picture albums and the integration settings — plus a list of the picture files beside them. Credentials are deliberately left out, so the file is safe to keep anywhere — after restoring onto a new server, re-enter the Home Assistant token under Connections and set each wall and TV up again under Screens."
    >
      <div className="hda-row pt-2xs">
        <Button onClick={exportAll} disabled={pending !== null} state={pending === 'export' ? 'loading' : 'idle'}>
          {pending === 'export' ? 'Preparing…' : 'Download backup'}
        </Button>
      </div>

      <Field label="Restore from a file" hint="Merge keeps what is here and adds the file's records; replace starts from the file alone.">
        <div className="hda-row gap-sm">
          <Segmented
            label="How to restore"
            value={mode}
            onChange={setMode}
            options={[
              { value: 'merge', label: 'Merge' },
              { value: 'replace', label: 'Replace' },
            ]}
          />
          <FileButton accept=".json,application/json" disabled={pending !== null} onFile={(file) => void restore(file)}>
            {pending === 'restore' ? 'Restoring…' : 'Choose a backup file…'}
          </FileButton>
        </div>
      </Field>
      <StatusLine status={status} />
      {result && (
        <Note tone={result.ok ? 'ok' : 'alert'}>
          {Object.entries(result.restored)
            .filter(([, count]) => count > 0)
            .map(([kind, count]) => `${count} ${kind}`)
            .join(', ') || 'Nothing to restore'}
          {result.problems.length > 0 ? (
            <>
              {' — '}
              {result.problems.length === 1 ? '1 problem: ' : `${result.problems.length} problems: `}
              {result.problems.join('; ')}
            </>
          ) : null}
          {result.panels_need_reprovisioning ? (
            <>
              {' '}
              Walls this server did not already know came back without tokens — set each one up again under Screens, and re-enter the
              Home Assistant token under Connections.
            </>
          ) : null}
        </Note>
      )}
    </Section>
  );
}

/**
 * One dashboard as one JSON file — smaller scope than the full backup.
 *
 * Export is simply what `GET /api/dashboards/{id}` returns; import validates
 * on the server and lands as a draft, so nothing reaches a wall until it is
 * published.
 */
export function DashboardTransfer({
  dashboards,
  onImported,
}: {
  dashboards: DashboardSummary[];
  onImported?: () => void;
}) {
  const { status, run } = useAction();
  const [selected, setSelected] = useState('');
  const [pending, setPending] = useState<'export' | 'import' | null>(null);

  const exportOne = async () => {
    setPending('export');
    await run('Exporting…', async () => {
      const record = await api.getDashboard(selected);
      downloadJson(`homeframe-dashboard-${selected}.json`, record);
      return `Exported ${selected}.`;
    });
    setPending(null);
  };

  const importOne = async (file: File) => {
    setPending('import');
    await run('Importing…', async () => {
      const record = await parseJsonFile(file);
      let outcome: Awaited<ReturnType<typeof api.importDashboard>>;
      try {
        outcome = await api.importDashboard(record);
      } catch (error) {
        if (!(error instanceof ApiError) || error.status !== 409) throw error;
        const confirmed = await confirmDialog({
          title: error.message,
          body: 'Overwrite it with this file?',
          action: 'Overwrite',
        });
        if (!confirmed) return 'Import canceled — nothing was changed.';
        outcome = await api.importDashboard(record, true);
      }
      onImported?.();
      const warnings = outcome.warnings.length ? ` ${outcome.warnings.join(' ')}` : '';
      return `Imported "${isolate(outcome.dashboard.name)}" as a draft.${warnings}`;
    });
    setPending(null);
  };

  return (
    <Section
      id="backup-one"
      title="One board"
      hint="Move one board to another Homeframe as a file. An imported board arrives as a draft and shows on no screen until you publish it."
    >
      {/* The board picker takes the room; export and import sit at its foot. */}
      <div className="hda-row items-end gap-sm">
        <Field label="Board" className="min-w-48 max-w-[28rem] flex-[1_1_16rem]">
          <Select value={selected} onChange={(event) => setSelected(event.target.value)}>
            <option value="">Choose a board</option>
            {dashboards.map((dashboard) => (
              <option key={dashboard.id} value={dashboard.id}>
                {dashboard.name}
              </option>
            ))}
          </Select>
        </Field>
        <Button onClick={exportOne} disabled={!selected || pending !== null} state={pending === 'export' ? 'loading' : 'idle'}>
          {pending === 'export' ? 'Exporting…' : 'Export'}
        </Button>
        <FileButton accept=".json,application/json" disabled={pending !== null} onFile={(file) => void importOne(file)}>
          {pending === 'import' ? 'Importing…' : 'Import from file…'}
        </FileButton>
      </div>
      <StatusLine status={status} />
    </Section>
  );
}

// --- audit trail (FR-SEC-7) ------------------------------------------------

const AUDIT_PAGE = 50;

/** "2026-08-19T14:02:11+00:00" → "19 Aug, 14:02" in the viewer's own clock. */
function whenText(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString(formatLocale(), {
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  });
}

/** The detail column: the target id first, then the scrubbed detail as `key=value`. */
/** A long detail (a whole screen policy) is cut to its start, the rest a tap away. */
function AuditDetail({ text }: { text: string }) {
  if (!text) return <>—</>;
  if (text.length <= 140) return <>{text}</>;
  return (
    <details>
      <summary className="cursor-pointer">{text.slice(0, 120)}…</summary>
      <span>{text.slice(120)}</span>
    </details>
  );
}

function detailText(entry: AuditEntry): string {
  const parts: string[] = [];
  if (entry.target) parts.push(entry.target);
  for (const [key, value] of Object.entries(entry.detail ?? {})) {
    parts.push(`${key}=${typeof value === 'string' ? value : JSON.stringify(value)}`);
  }
  if (entry.outcome && entry.outcome !== 'ok') parts.push(`outcome=${entry.outcome}`);
  return parts.join(' · ');
}

/**
 * Who did what, newest first.
 *
 * The server writes one line per sensitive action — a token rotated, a PIN
 * set, a broker configured — and scrubs secrets before it does. This is the
 * first screen to read it back; until now the only way to see the trail was
 * `tail` on the server. The table grows by a page at a time rather than
 * paginating, because "what happened recently" is the whole question and the
 * server caps the read at 500 lines anyway.
 */
export function AuditTrail() {
  const [entries, setEntries] = useState<AuditEntry[] | null>(null);
  const [limit, setLimit] = useState(AUDIT_PAGE);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  // The last limit the server was asked for; a "show more" that returns the
  // same count means the trail is exhausted and the button should go away.
  const exhausted = useRef(false);

  const load = useCallback(async (count: number) => {
    setLoading(true);
    try {
      const { entries: got } = await api.auditTrail(count);
      exhausted.current = got.length < count;
      setEntries(got);
      setError(null);
    } catch (problem) {
      setError(problem instanceof ApiError ? problem.message : 'Could not read the audit trail');
      setEntries((current) => current ?? []);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load(limit);
  }, [load, limit]);

  return (
    <Section
      id="backup-audit"
      title="Audit trail"
      hint="Every sensitive action this instance has taken, newest first — tokens issued, connections changed, a PIN set. Secrets are scrubbed before a line is written."
    >
      {error ? <Note tone="alert">{error}</Note> : null}
      {entries === null ? null : entries.length === 0 ? (
        <Empty nothingToDo>Nothing recorded yet.</Empty>
      ) : (
        // The raw trail, for diagnosing: who and what by id. Settings → Activity
        // says the same changes in sentences.
        <Table data-diagnostics="">
          <thead>
            <tr>
              <th scope="col" className="hda-table__hug">When</th>
              <th scope="col" className="hda-table__hug">Actor</th>
              <th scope="col" className="hda-table__hug">Action</th>
              <th scope="col">Detail</th>
            </tr>
          </thead>
          <tbody>
            {entries.map((entry, index) => (
              <tr key={`${entry.at}-${index}`}>
                <td className="hda-table__hug text-ink-2"><time dateTime={entry.at}>{whenText(entry.at)}</time></td>
                {/* The action is what the line is about; who and when are context. */}
                <td className="hda-table__hug"><Id className="text-sm text-ink-2">{entry.actor}</Id></td>
                <td className="hda-table__hug"><Id className="text-sm text-ink">{entry.action}</Id></td>
                <td className="max-w-160 font-mono text-xs [overflow-wrap:anywhere] text-ink-2"><AuditDetail text={detailText(entry)} /></td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
      {entries && entries.length > 0 && !exhausted.current && limit < 500 ? (
        <div className="hda-row">
          <Button
            variant="quiet"
            onClick={() => setLimit((current) => Math.min(500, current + AUDIT_PAGE))}
            disabled={loading}
            state={loading ? 'loading' : 'idle'}
          >
            {loading ? 'Loading…' : 'Show more'}
          </Button>
        </div>
      ) : null}
    </Section>
  );
}
