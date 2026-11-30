/**
 * What every step of the "Add a wall screen" guide shares: the step frame
 * counted against this guide's steps, and the props each step is handed.
 */

import { useEffect, useState } from 'react';

import { api, type RoomInfo } from '../../api';
import { PI_STEPS, type PiSaved, type PiStep } from '../../lib/piSetup';
import { GuideStep } from '../guide/GuideStep';

export function Step(props: Omit<Parameters<typeof GuideStep>[0], 'total' | 'labelId'>) {
  return <GuideStep total={PI_STEPS.length} labelId="pi-setup-step" {...props} />;
}

export interface StepProps {
  number: number;
  saved: PiSaved;
  update: (patch: Partial<PiSaved>) => void;
  go: (step: PiStep) => void;
}

/** The house's rooms (Home Assistant's areas), the same list the walls use. */
export function useRooms(): { rooms: RoomInfo[] | null; error: string | null } {
  const [rooms, setRooms] = useState<RoomInfo[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    api.listRooms()
      .then(({ rooms: list }) => { if (live) setRooms(list); })
      .catch((cause: Error) => {
        if (!live) return;
        setRooms([]);
        setError(cause.message);
      });
    return () => { live = false; };
  }, []);
  return { rooms, error };
}
