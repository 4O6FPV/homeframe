/**
 * Adding a wall screen on a Raspberry Pi, as a guide — the Pi's equivalent of
 * "Add a TV" (TvSetup.tsx), in the same voice: numbered steps, the exact names
 * the programs use, a live wait where something has to happen, and errors said
 * as what to do.
 *
 * What a person does by hand is only what nothing else can: buy the parts,
 * flash a card in Raspberry Pi Imager, plug it in, and type the password once.
 * Everything after that is the server's — finding the Pi by name, leaving its
 * own key so the password is never needed again, looking at the machine,
 * installing (start at boot, no pointer, Wi-Fi kept awake, the recovery
 * watchdog), and proving it with a picture of the glass.
 *
 * Resumable: the steps reached and the answers given (never the password) are
 * kept in this browser, and an install the server is still running is picked
 * back up. Re-running against a Pi already on a wall is safe — install.sh is
 * idempotent — and the guide never restarts one without saying so.
 *
 * The pieces are in components/pi/, one file per pair of steps.
 */

import { useCallback, useEffect, useState } from 'react';

import { PI_STEPS, readSaved, savedKey, writeSaved, type PiSaved, type PiStep } from '../lib/piSetup';
import { Button, Note } from './ui/ad';
import { CheckStep, RoomStep } from './pi/PiCheck';
import { InstallStep, VerifyStep } from './pi/PiInstall';
import { FlashStep, NeedStep } from './pi/PiPrepare';
import { PowerStep, SignInStep } from './pi/PiReach';

/** A screen already registered: the guide (re)installs onto it, from finding the Pi on. */
export interface PiPanel {
  id: string;
  name: string;
  room_id?: string | null;
  dashboard_id?: string | null;
}

function startFor(panel?: PiPanel): PiSaved {
  return panel
    ? { step: 'power', panelId: panel.id, room: panel.room_id ?? undefined, board: panel.dashboard_id ?? undefined }
    : {};
}

export function PiSetup({ panel, found, onInstalled, onClose }: {
  panel?: PiPanel;
  /** A Pi found on the network (its name or address): the guide starts at finding it. */
  found?: string;
  onInstalled?: () => void;
  onClose?: () => void;
}) {
  const key = savedKey(panel?.id);
  const [saved, setSaved] = useState<PiSaved>(() => ({
    ...startFor(panel),
    ...readSaved(key),
    ...(found ? { step: 'power' as const, hostname: found, host: undefined } : {}),
  }));
  const [finished, setFinished] = useState(false);
  const step: PiStep = saved.step ?? 'need';

  useEffect(() => {
    if (!finished) writeSaved(key, saved);
  }, [key, saved, finished]);

  const update = useCallback((patch: Partial<PiSaved>) => setSaved((was) => ({ ...was, ...patch })), []);
  const go = useCallback((to: PiStep) => update({ step: to }), [update]);
  const startOver = () => {
    writeSaved(key, null);
    setFinished(false);
    setSaved(startFor(panel));
  };
  const done = () => {
    writeSaved(key, null);
    setFinished(true);
    onInstalled?.();
  };

  if (finished) {
    return (
      <div className="hda-stack min-w-0 max-w-(--measure)" data-step="finished">
        <Note tone="ok"><strong>The screen is set up.</strong> It starts by itself whenever the Pi has power.</Note>
        <div className="hda-row">
          <Button variant="primary" onClick={() => { window.location.hash = '#/screens'; }}>See it under Screens</Button>
          <Button variant="quiet" onClick={() => { startOver(); onClose?.(); }}>{panel ? 'Close' : 'Add another'}</Button>
        </div>
      </div>
    );
  }

  const props = { number: PI_STEPS.indexOf(step) + 1, saved, update, go };
  return (
    <div className="hda-stack min-w-0 max-w-(--measure)" data-step={step}>
      {step === 'need' && <NeedStep {...props} />}
      {step === 'flash' && <FlashStep {...props} />}
      {step === 'power' && <PowerStep {...props} />}
      {step === 'signin' && <SignInStep {...props} />}
      {step === 'check' && <CheckStep {...props} />}
      {step === 'room' && <RoomStep {...props} existing={panel} />}
      {step === 'install' && <InstallStep {...props} onInstalled={onInstalled} />}
      {step === 'verify' && <VerifyStep {...props} onDone={done} />}
      {step !== 'need' && (
        <div className="hda-row">
          <Button variant="quiet" size="sm" onClick={startOver}>Start over</Button>
          {onClose && <Button variant="quiet" size="sm" onClick={onClose}>Close</Button>}
        </div>
      )}
    </div>
  );
}
