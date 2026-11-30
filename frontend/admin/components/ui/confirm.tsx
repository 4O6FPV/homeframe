/**
 * The confirm flow, as a real dialog.
 *
 * `window.confirm` was doing this job in eight places, and it does it in the
 * browser's own chrome: unstyled, unthemed, and — on the builder's smaller
 * windows — sometimes off behind the window the person is looking at. A
 * destructive action deserves the house's own voice: the thing being deleted
 * named in the title, the consequence in the body, and the destructive button
 * wearing the danger colour rather than being whichever of OK/Cancel the
 * platform put on the right.
 *
 * The call shape stays one line — `if (!(await confirmDialog({…}))) return;` —
 * because the eight call sites were all `if (!window.confirm(…)) return;` and
 * a migration that rewrites control flow at every site is a migration that
 * introduces a bug at one of them. Promise-based, resolved by the buttons.
 *
 * One `<ConfirmHost />` is mounted at the app root. A `confirmDialog` call
 * with no host mounted falls back to `window.confirm`, so a screen rendered
 * in isolation (a test, a storybook-style harness) still gets a working
 * confirm rather than a promise that never settles.
 */
import { useEffect, useRef, useState } from 'react';
import { Dialog as DialogPrimitive } from 'radix-ui';

import { Button, Input } from './ad';

export interface ConfirmOptions {
  /** What is being decided — one sentence, naming the thing. */
  title: string;
  /** The consequence, in the imperative house style. Optional. */
  body?: string;
  /** The verb on the confirming button. Defaults to "Delete". */
  action?: string;
  /** `danger` (default) paints the action destructive; `default` for
   *  non-destructive confirms (overwrite, replace). */
  tone?: 'danger' | 'default';
}

export interface PromptOptions {
  title: string;
  body?: string;
  /** The verb on the accepting button. Defaults to "Save". */
  action?: string;
  placeholder?: string;
  initial?: string;
}

type Pending =
  | (ConfirmOptions & { kind: 'confirm'; resolve: (answer: boolean) => void })
  | (PromptOptions & { kind: 'prompt'; resolve: (value: string | null) => void });

let host: ((pending: Pending) => void) | null = null;

export function confirmDialog(options: ConfirmOptions): Promise<boolean> {
  if (!host) {
    return Promise.resolve(
      window.confirm(options.body ? `${options.title}\n\n${options.body}` : options.title),
    );
  }
  return new Promise((resolve) => host?.({ ...options, kind: 'confirm', resolve }));
}

/** One line of text, asked for in the house's own dialog. Resolves null on
 *  cancel — the same contract as `window.prompt`, which is the fallback. */
export function promptDialog(options: PromptOptions): Promise<string | null> {
  if (!host) {
    return Promise.resolve(
      window.prompt(options.body ? `${options.title}\n\n${options.body}` : options.title,
        options.initial ?? ''),
    );
  }
  return new Promise((resolve) => host?.({ ...options, kind: 'prompt', resolve }));
}

export function ConfirmHost() {
  const [pending, setPending] = useState<Pending | null>(null);
  const [text, setText] = useState('');
  const cancelRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    host = (next: Pending) => {
      setText(next.kind === 'prompt' ? (next.initial ?? '') : '');
      setPending(next);
    };
    return () => {
      host = null;
    };
  }, []);

  const dismiss = () => {
    if (pending?.kind === 'prompt') pending.resolve(null);
    else pending?.resolve(false);
    setPending(null);
  };
  const accept = () => {
    if (pending?.kind === 'prompt') pending.resolve(text);
    else pending?.resolve(true);
    setPending(null);
  };

  return (
    <DialogPrimitive.Root open={pending !== null} onOpenChange={(open) => { if (!open) dismiss(); }}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="hda-dialog__scrim">
          {/* The content sits inside the overlay so the scrim centres it; Radix
              keeps focus trapped and Escape wired either way. */}
          <DialogPrimitive.Content
            className="hda-dialog"
            aria-describedby={pending?.body ? 'hda-confirm-body' : undefined}
            onOpenAutoFocus={(event) => {
              // A destructive confirm opens on the safe way out (ADMIN-UX-PLAN
              // §7.3): Enter on a dialog that just appeared must not delete.
              if (pending?.kind === 'confirm' && pending.tone !== 'default') {
                event.preventDefault();
                cancelRef.current?.focus();
              }
            }}
          >
            <DialogPrimitive.Title className="hda-dialog__title">{pending?.title}</DialogPrimitive.Title>
            {pending?.body ? (
              <DialogPrimitive.Description className="hda-dialog__body" id="hda-confirm-body">{pending.body}</DialogPrimitive.Description>
            ) : null}
            {pending?.kind === 'prompt' && (
              <Input
                autoFocus
                value={text}
                placeholder={pending.placeholder}
                aria-label={pending.title}
                onChange={(event) => setText(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' && text.trim()) accept();
                }}
              />
            )}
            <div className="hda-dialog__actions">
              {/* The destructive button on the left, in danger voice; the safe
                  way out on the right where the eye lands last. */}
              <Button
                variant={pending?.kind === 'confirm' && pending.tone !== 'default' ? 'danger' : 'primary'}
                confirming={pending?.kind === 'confirm' && pending.tone !== 'default'}
                disabled={pending?.kind === 'prompt' && !text.trim()}
                onClick={accept}
              >
                {pending?.action ?? (pending?.kind === 'prompt' ? 'Save' : 'Delete')}
              </Button>
              <Button ref={cancelRef} variant="quiet" onClick={dismiss}>
                Cancel
              </Button>
            </div>
          </DialogPrimitive.Content>
        </DialogPrimitive.Overlay>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
