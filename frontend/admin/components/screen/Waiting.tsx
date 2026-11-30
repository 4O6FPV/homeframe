/**
 * "Waiting to be set up": Raspberry Pis that show a pairing code right now
 * (backend GET /api/pair/waiting, ADMIN-UX-PLAN §16.3).
 *
 * The list never carries the code: Adopt asks for the code on the screen, so
 * only somebody who can see the screen can claim it (a neighbour's Pi on the
 * same network cannot be taken from here). The device's label is its own
 * words and is shown as text.
 *
 * Nothing waiting: nothing is drawn, so the chooser below is the page.
 */

import { useEffect, useState } from 'react';

import { api, type ScreenWaiting } from '../../api';
import { Section } from '../Shell';
import { Button, Table } from '../ui/ad';

const POLL_MS = 5000;

export function useWaiting(): ScreenWaiting[] {
  const [waiting, setWaiting] = useState<ScreenWaiting[]>([]);
  useEffect(() => {
    let live = true;
    const load = () => {
      if (document.visibilityState === 'hidden') return;
      api.pairWaitingList().then(({ waiting: list }) => { if (live) setWaiting(list); }).catch(() => undefined);
    };
    load();
    const timer = window.setInterval(load, POLL_MS);
    return () => { live = false; window.clearInterval(timer); };
  }, []);
  return waiting;
}

/** What the row says about the Pi's screen. */
export function waitingLine(entry: ScreenWaiting): string {
  if (entry.shown === false) return 'Its screen is starting. The code appears in a moment.';
  return 'Showing a code on its screen.';
}

export function WaitingToBeSetUp({ onAdopt }: { onAdopt: (entry: ScreenWaiting) => void }) {
  const waiting = useWaiting();
  if (!waiting.length) return null;
  return (
    <Section
      id="add-waiting"
      title="Waiting to be set up"
      hint="Raspberry Pis that finished installing and show a code. Adopt one, then type the code shown on its screen."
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
              <td className="hda-dim">{waitingLine(entry)}</td>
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
