/**
 * One unsaved-changes guard (ADMIN-UX-PLAN §9.3): explicit forms and drafts
 * say they hold changes with `useUnsaved(dirty, 'the night settings')` (or
 * `useUnsavedGuard`, which also gives the form's own way out), and leaving
 * them asks, however somebody leaves: a link in the admin, the rail, the
 * browser's Back, a reload or closing the tab (`installUnsavedGuard`, once
 * at the app's root).
 */

import { useCallback, useEffect, useId } from 'react';

import { confirmDialog } from '../components/ui/confirm';

const dirty = new Map<string, string>();

/** What holds unsaved changes now, in words ("the night settings"). */
export function unsavedWhat(): string[] {
  return [...dirty.values()];
}

export function useUnsaved(isDirty: boolean, what: string): void {
  const key = useId();
  useEffect(() => {
    if (isDirty) dirty.set(key, what);
    else dirty.delete(key);
    return () => { dirty.delete(key); };
  }, [key, isDirty, what]);
}

/**
 * A form's own way out (its Close, Back or Cancel): `leave(go)` runs `go` at
 * once when nothing is unsaved, after asking when something is. Registers the
 * form with the guard as `useUnsaved` does.
 */
export function useUnsavedGuard(isDirty: boolean, what = 'these changes') {
  useUnsaved(isDirty, what);
  return useCallback(async (go: () => void) => {
    if (await okToLeave()) go();
  }, []);
}

/** Ask before leaving; true when there is nothing to lose or somebody said leave. */
export async function okToLeave(): Promise<boolean> {
  const what = unsavedWhat();
  if (!what.length) return true;
  const ok = await confirmDialog({
    title: 'Leave without saving?',
    body: `Your changes to ${what.join(' and ')} are not saved yet. Leaving drops them.`,
    action: 'Leave without saving',
  });
  if (ok) dirty.clear();
  return ok;
}

let installed = false;

/** Once, at the app's root: links, Back and closing the tab all ask. */
export function installUnsavedGuard(): () => void {
  if (installed) return () => undefined;
  installed = true;
  let current = window.location.hash;

  const onClick = (event: MouseEvent) => {
    if (!dirty.size || event.defaultPrevented || event.button !== 0) return;
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const link = (event.target as Element | null)?.closest?.('a[href^="#/"]') as HTMLAnchorElement | null;
    if (!link || link.getAttribute('href') === window.location.hash) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    const to = link.getAttribute('href')!;
    void okToLeave().then((ok) => { if (ok) window.location.hash = to; });
  };
  // Back and Forward change the hash first: put it back (without an event),
  // keep the page from following, then ask.
  const onHash = (event: HashChangeEvent) => {
    const to = window.location.hash;
    if (!dirty.size) { current = to; return; }
    event.stopImmediatePropagation();
    window.history.replaceState(null, '', current || '#/home');
    void okToLeave().then((ok) => { if (ok) window.location.hash = to; });
  };
  const onUnload = (event: BeforeUnloadEvent) => {
    if (!dirty.size) return;
    event.preventDefault();
    event.returnValue = '';
  };
  document.addEventListener('click', onClick, true);
  window.addEventListener('hashchange', onHash, true);
  window.addEventListener('beforeunload', onUnload);
  return () => {
    installed = false;
    document.removeEventListener('click', onClick, true);
    window.removeEventListener('hashchange', onHash, true);
    window.removeEventListener('beforeunload', onUnload);
  };
}

/** Test seam. */
export function _resetUnsaved(): void {
  dirty.clear();
}
