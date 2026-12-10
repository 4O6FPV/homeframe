/**
 * "Waiting to be set up": Raspberry Pi and mini PC screens that show a pairing code right now
 * (backend GET /api/pair/waiting, ADMIN-UX-PLAN §16.3). The same list carries
 * the Homeframe app, the TV app and browsers with their codes, which "Found on
 * your network" offers (#108): Add a screen asks once (useWaiting) and hands
 * each part its share.
 *
 * The list never carries the code: Adopt asks for the code on the screen, so
 * only somebody who can see the screen can claim it (a neighbor's Pi on the
 * same network cannot be taken from here). The device's label is its own
 * words and is shown as text.
 *
 * Nothing waiting: nothing is drawn, so the chooser below is the page.
 */

import { useEffect, useState } from 'react';

import { api, type ScreenWaiting } from '../../api';
import { Section } from '../Shell';
import { t } from '../../../src/core/i18n.js';
import { Button, StatusWord, Table } from '../ui/ad';

/** Often enough that a device showing its code is offered within a second or two. */
export const POLL_MS = 2000;

/**
 * Everything showing a pairing code now, asked again every POLL_MS while the
 * page is seen; nothing is asked while `enabled` is false.
 */
export function useWaiting(enabled = true): ScreenWaiting[] {
  const [waiting, setWaiting] = useState<ScreenWaiting[]>([]);
  useEffect(() => {
    if (!enabled) return undefined;
    let live = true;
    const load = () => {
      if (document.visibilityState === 'hidden') return;
      api.pairWaitingList().then(({ waiting: list }) => { if (live) setWaiting(list); }).catch(() => undefined);
    };
    load();
    const timer = window.setInterval(load, POLL_MS);
    return () => { live = false; window.clearInterval(timer); };
  }, [enabled]);
  return waiting;
}

/** What the row says about the Pi's screen. */
export function waitingLine(entry: ScreenWaiting): string {
  if (entry.shown === false) return 'Its screen is starting. The code appears in a moment.';
  return 'Showing a code on its screen.';
}

/** The reasons a Pi gives for a code that is not on its screen (agent onscreen.py). */
const NOT_SHOWN = ['desktop-session', 'seatd-not-running', 'desktop-at-boot'];

/**
 * Why the code is not on the Pi's screen though its browser has it, with what
 * to do about it (#217); null when the Pi gives no reason. The part before a
 * `:` names the kind; a reason this admin does not know still says where to look.
 */
export function notShownLine(entry: ScreenWaiting): string | null {
  if (entry.shown !== false || !entry.why_not) return null;
  const kind = entry.why_not.split(':')[0] ?? '';
  return t(`admin.pi.notShown.${NOT_SHOWN.includes(kind) ? kind : 'other'}`);
}

export function WaitingToBeSetUp({ waiting: all, onAdopt }: {
  waiting: ScreenWaiting[];
  onAdopt: (entry: ScreenWaiting) => void;
}) {
  // Wall screens (a Pi or a mini PC) only: the rest are offered with their codes under "Found on your network".
  const waiting = all.filter((entry) => entry.kind === 'agent');
  if (!waiting.length) return null;
  return (
    <Section
      id="add-waiting"
      title="Waiting to be set up"
      hint="Raspberry Pi and mini PC screens that finished installing and show a code. Adopt one, then type the code shown on its screen."
    >
      <Table className="hda-table">
        <thead>
          <tr><th scope="col">Screen</th><th scope="col">Address</th><th scope="col">Now</th><th scope="col"><span className="hda-sr-only">Adopt</span></th></tr>
        </thead>
        <tbody>
          {waiting.map((entry) => (
            <tr key={`${entry.address}-${entry.label}`} data-waiting="">
              <td><b>{entry.label || entry.kind_label}</b></td>
              <td>{entry.address}</td>
              <td className="hda-dim">
                {notShownLine(entry)
                  ? <span data-not-shown=""><StatusWord tone="warn">{t('admin.pi.notShown.word')}</StatusWord> {notShownLine(entry)}</span>
                  : waitingLine(entry)}
              </td>
              <td>
                <Button size="sm" variant="primary" onClick={() => onAdopt(entry)}>Adopt</Button>
              </td>
            </tr>
          ))}
        </tbody>
      </Table>
    </Section>
  );
}
