/**
 * A list of named things the house keeps — rooms, groups — each a row with
 * its name editable in place over its id, what it holds, and its actions;
 * anything opened from a row sits underneath it. One shape, so Rooms and
 * Groups read (and wrap on a phone) the same way.
 */

import { useState, type ReactNode } from 'react';

import { Input } from './ui/ad';
import { isolate } from '../../src/core/format.js';

export function NamedList({ children }: { children: ReactNode }) {
  return <ul className="m-0 grid min-w-0 list-none p-0">{children}</ul>;
}

export function NamedRow({ id, name, onRename, holds, actions, children }: {
  id: string;
  name: string;
  /** Called on blur with a changed, non-blank name; false (refused) puts the old one back. */
  onRename: (name: string) => Promise<boolean>;
  /** What it holds, as chips: sensors, members. */
  holds: ReactNode;
  actions: ReactNode;
  /** Whatever is open under the row (each in a RowDrawer). */
  children?: ReactNode;
}) {
  // The field follows what is saved: a blank or refused name goes back to it.
  const [draft, setDraft] = useState(name);
  // Follow a change to the saved name only. An effect that also ran after the
  // first render could land after the first keystroke on a busy page and put
  // the old name back (the Rooms rename test lost its typing that way).
  const [shownName, setShownName] = useState(name);
  if (shownName !== name) {
    setShownName(name);
    setDraft(name);
  }
  // The field's own value, not `draft`: a blur that lands before React has
  // re-rendered from the last keystroke would read the old name and save nothing.
  const commit = async (value: string) => {
    const next = value.trim();
    if (!next || next === name) {
      setDraft(name);
      return;
    }
    if (!(await onRename(next))) setDraft(name);
  };

  return (
    <li className="grid min-w-0 gap-sm border-b border-rule py-sm last:border-b-0">
      {/* Name · holds · actions; narrower, the actions stay beside the name and
          what it holds takes a line of its own. On a phone the actions take at
          most 60% of the row and wrap there, rather than push the row's last
          button off the glass (a room's Delete was cut off at 390px). */}
      <div className="grid min-h-12 grid-cols-[minmax(12rem,18rem)_minmax(0,1fr)_auto] items-center gap-md max-[900px]:grid-cols-[minmax(0,1fr)_fit-content(60%)]">
        <div className="grid min-w-0 gap-3xs max-[900px]:col-start-1 max-[900px]:row-start-1">
          <Input
            className="hda-input--sm max-w-72"
            dir="auto"
            value={draft}
            aria-label={`Name of ${isolate(name)}`}
            onChange={(event) => setDraft(event.target.value)}
            onBlur={(event) => void commit(event.currentTarget.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter') event.currentTarget.blur();
              if (event.key === 'Escape') setDraft(name);
            }}
          />
        </div>
        <div className="flex min-w-0 flex-wrap items-center gap-xs max-[900px]:col-span-full max-[900px]:row-start-2">
          {holds}
        </div>
        <div className="flex flex-wrap items-center justify-end gap-2xs max-[900px]:col-start-2 max-[900px]:row-start-1">
          {actions}
        </div>
      </div>
      {children}
    </li>
  );
}

/** Something opened from a row: a form or a table, under the row it belongs to. */
export function RowDrawer({ children }: { children: ReactNode }) {
  return <div className="grid gap-md pt-xs pb-sm">{children}</div>;
}

/** The add row at the foot of a list: one field, one button. */
export function AddRow({ children }: { children: ReactNode }) {
  return (
    <div className="grid grid-cols-[minmax(0,28rem)_max-content] items-end justify-start gap-xs max-[720px]:grid-cols-1">
      {children}
    </div>
  );
}
