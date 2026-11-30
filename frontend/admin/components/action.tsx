/**
 * The shared feedback helpers for the settings screens.
 *
 * `useAction` runs one thing — a test, a save — and keeps the one status line
 * every screen reports through: busy while it runs, the result when it
 * returns, the error when it throws. Nothing is saved until it has been tested,
 * and the evidence lands here.
 *
 * `StatusLine` is the `Status` primitive from `ui/ad.tsx` under its older name,
 * so a screen can keep `<StatusLine status={status} />` and still render the
 * house's line (dim ink, alert when it failed). It always renders — the line
 * reserves its own height so a result arriving does not shove the buttons.
 */

import { useCallback, useState } from 'react';

import { ApiError } from '../api';
import { Status as StatusText } from './ui/ad';

export type Tone = 'ok' | 'error' | 'busy';

export interface Status {
  tone: Tone;
  message: string;
}

export function StatusLine({ status, undo }: { status: Status | null; undo?: { label?: string; onUndo: () => void } | null }) {
  return <StatusText status={status} undo={undo} />;
}

/** Runs an async action and turns whatever happens into one status line. */
export function useAction() {
  const [status, setStatus] = useState<Status | null>(null);
  const [busy, setBusy] = useState(false);
  const run = useCallback(
    async (busyMessage: string, action: () => Promise<string>) => {
      setStatus({ tone: 'busy', message: busyMessage });
      setBusy(true);
      try {
        setStatus({ tone: 'ok', message: await action() });
        return true;
      } catch (error) {
        setStatus({
          tone: 'error',
          message: error instanceof ApiError ? error.message : String(error instanceof Error ? error.message : error),
        });
        return false;
      } finally {
        setBusy(false);
      }
    },
    [],
  );
  return { status, setStatus, run, busy };
}
