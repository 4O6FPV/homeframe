/**
 * The undo toast (ADMIN-UX-PLAN §9.1, §9.3): after a delete, "Deleted the
 * screen “Hall screen”. Undo" rises for 10 seconds. Undo puts it back from the
 * trash (backend storage/trash.py); after the toast, Settings → Activity still
 * can, for 7 days (screens, rooms, rules) or 30 (boards).
 *
 * `showUndo(message, restoreId)` from anywhere; one `<UndoHost />` per page.
 * A field that saves itself passes its own undo instead: `showUndo("Saved.",
 * () => save(before))`, the toast half of the save model's autosave row.
 * A put-back thing announces itself with the `hda-restored` window event, so
 * lists that hold it read again.
 */

import { useEffect, useRef, useState } from 'react';

import { api } from '../../api';
import type { ApiError } from '../../api';

export const RESTORED_EVENT = 'hda-restored';
const SHOW_MS = 10_000;

type Undo = string | (() => Promise<unknown>);
type Toast = { message: string; restore: Undo | null; tone: 'ok' | 'error' };
let host: ((toast: Toast) => void) | null = null;

/** After a delete: the sentence, and the trash entry Undo restores (none: no Undo). */
export function showUndo(message: string, restore: Undo | null | undefined): void {
  host?.({ message, restore: restore ?? null, tone: 'ok' });
}

export function UndoHost() {
  const [toast, setToast] = useState<Toast | null>(null);
  const [busy, setBusy] = useState(false);
  const timer = useRef<number | null>(null);

  const held = useRef(false);
  const arm = () => {
    if (timer.current !== null) window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => { if (!held.current) setToast(null); }, SHOW_MS);
  };

  useEffect(() => {
    host = (next) => {
      setToast(next);
      arm();
    };
    return () => {
      host = null;
      if (timer.current !== null) window.clearTimeout(timer.current);
    };
  }, []);

  async function undo(restore: Undo) {
    setBusy(true);
    try {
      if (typeof restore === 'string') {
        const { sentence } = await api.restoreDeleted(restore);
        host?.({ message: sentence, restore: null, tone: 'ok' });
        window.dispatchEvent(new Event(RESTORED_EVENT));
      } else {
        await restore();
        host?.({ message: 'Undone.', restore: null, tone: 'ok' });
      }
    } catch (cause) {
      host?.({ message: (cause as ApiError).message, restore: null, tone: 'error' });
    } finally {
      setBusy(false);
    }
  }

  // While a pointer is over it or focus is in it, it stays: a keyboard or
  // screen-reader user on their way to Undo must not lose it mid-way.
  const hold = () => { held.current = true; };
  const release = () => { held.current = false; arm(); };
  const body = toast ? (
    <p className="hda-toast__body" data-tone={toast.tone}>
      <span>{toast.message}</span>
      {toast.restore ? (
        <button type="button" className="hda-toast__undo" disabled={busy} onClick={() => void undo(toast.restore!)}>
          Undo
        </button>
      ) : null}
    </p>
  ) : null;
  // Two live regions, always mounted: an error is announced assertively, the rest politely.
  return (
    <div className="hda-toast" onMouseEnter={hold} onMouseLeave={release} onFocus={hold} onBlur={release}>
      <div role="status" aria-live="polite">{toast?.tone === 'ok' ? body : null}</div>
      <div role="alert" aria-live="assertive">{toast?.tone === 'error' ? body : null}</div>
    </div>
  );
}
