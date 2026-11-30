/**
 * A screen's credential, shown once when it is issued — for a wall (its kiosk
 * URL carries the token) and for a TV (the bare device token). Neither can be
 * read back afterwards, so the box says so and offers to copy it.
 */

import { useState } from 'react';

import { copyText } from '../lib/utils';
import { Button, Id, Status } from './ui/ad';

export interface Issued {
  id: string;
  token: string;
  /** A wall's kiosk URL (it contains the token); a TV has none. */
  url?: string;
  note?: string;
}

export function TokenReveal({ issued, onDone }: { issued: Issued; onDone: () => void }) {
  const [copied, setCopied] = useState<{ what: 'url' | 'token'; ok: boolean } | null>(null);
  const copy = async (what: 'url' | 'token') => {
    setCopied({ what, ok: await copyText(what === 'url' ? issued.url ?? '' : issued.token) });
  };
  const wall = Boolean(issued.url);
  return (
    <div
      className="hda-surface grid gap-sm"
      role="region"
      aria-label={wall ? `Kiosk URL for ${issued.id}` : `Device token for ${issued.id}`}
    >
      <p className="m-0 max-w-(--measure) text-sm text-ink-2">
        {wall ? (
          <>The kiosk URL for <Id>{issued.id}</Id>. It contains the token, which cannot be retrieved again — open it on
            the screen, or copy it somewhere now.</>
        ) : (
          <>The device token for <Id>{issued.id}</Id>. It cannot be retrieved again — copy it now if you are setting the
            TV up by hand. Installing from the TV's page hands the TV a fresh one.</>
        )}
        {issued.note ? ` ${issued.note}` : ''}
      </p>
      {/* Breaks anywhere rather than scrolling: a URL you cannot see the end of is one you copy wrong. */}
      <code className="block rounded-(--radius-chip) bg-paper-3 px-md py-sm font-mono text-sm leading-normal text-ink select-all [overflow-wrap:anywhere]" data-testid={wall ? 'kiosk-url' : 'tv-token'}>{wall ? issued.url : issued.token}</code>
      <div className="hda-row">
        {wall && <Button size="sm" onClick={() => copy('url')}>Copy URL</Button>}
        <Button size="sm" variant={wall ? 'quiet' : undefined} onClick={() => copy('token')}>{wall ? 'Copy token only' : 'Copy token'}</Button>
        <Button size="sm" variant="quiet" onClick={onDone}>Done</Button>
        <Status
          className="hda-grow"
          status={
            copied === null ? null
              : copied.ok ? { tone: 'ok', message: copied.what === 'url' ? 'URL copied.' : 'Token copied.' }
                : { tone: 'error', message: 'This browser would not copy it — select the text above and copy it by hand.' }
          }
        />
      </div>
    </div>
  );
}
