/** Tests: render under a house status, as the app provides it. */

import type { ReactNode } from 'react';

import type { HouseStatus, StatusScreen } from '../api';
import { HouseStatusContext } from './houseStatus';

const WORDS = { working: 'Working', asleep: 'Asleep', offline: 'Offline', attention: 'Needs attention', setup: 'Setting up' } as const;
const TONES = { working: 'ok', asleep: 'idle', offline: 'alert', attention: 'alert', setup: 'idle' } as const;

/** A screen as /api/status serves it, in one of the five states. */
export function statusScreen(
  over: Partial<StatusScreen> & { id: string; state: keyof typeof WORDS; detail?: string },
): StatusScreen {
  const { state, detail, ...rest } = over;
  return {
    source: 'panel', kind: 'wall', name: over.id, room_id: null, href: `#/screens/${over.id}`,
    status: { state, word: WORDS[state], tone: TONES[state], detail: detail ?? 'Showing its board.', seen: null },
    ...rest,
  };
}

export function houseStatus(screens: StatusScreen[]): HouseStatus {
  const total = screens.filter((s) => s.status.state !== 'setup').length;
  const working = screens.filter((s) => s.status.state === 'working' || s.status.state === 'asleep').length;
  return {
    screens,
    counts: { total, working, attention: total - working, setup: screens.length - total },
    ha: { configured: true, connected: true },
  };
}

export function WithHouseStatus({ screens, children }: { screens: StatusScreen[]; children: ReactNode }) {
  return (
    <HouseStatusContext.Provider value={{ status: houseStatus(screens), refresh: () => undefined }}>
      {children}
    </HouseStatusContext.Provider>
  );
}
