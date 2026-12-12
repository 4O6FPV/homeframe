/**
 * The house's status, read once and shared (ADMIN-UX-PLAN P0-1).
 *
 * The app polls `/api/status` and puts the answer here; the band, the Screens
 * badge, Home and the Screens list all read the same object, so their counts
 * cannot disagree. `undefined` is "not read yet", which every reader renders
 * as nothing rather than as zero.
 */

import { createContext, useContext } from 'react';

import type { HouseStatus, StatusScreen } from '../api';
import { formatLocale, t } from '../../src/core/i18n.js';

export interface HouseStatusValue {
  status: HouseStatus | undefined;
  /** Why the last read failed, when it did; cleared by the next good one. */
  error?: string | null;
  /** Read again now: after a change that moves a verdict (pairing, removing). */
  refresh: () => void;
}

export const HouseStatusContext = createContext<HouseStatusValue>({ status: undefined, refresh: () => undefined });

export function useHouseStatus(): HouseStatus | undefined {
  return useContext(HouseStatusContext).status;
}

export function useHouseStatusError(): string | null {
  return useContext(HouseStatusContext).error ?? null;
}

export function useRefreshHouseStatus(): () => void {
  return useContext(HouseStatusContext).refresh;
}

/** One screen's entry, by where its record lives and its id. */
export function screenOf(
  status: HouseStatus | undefined,
  source: StatusScreen['source'],
  id: string,
): StatusScreen | undefined {
  return status?.screens.find((screen) => screen.source === source && screen.id === id);
}

/** "since 9:40", "since Tuesday 04:31": the clock reading somebody can act on. */
export function seenAt(iso: string | null | undefined, now = Date.now()): string | null {
  if (!iso) return null;
  const at = Date.parse(iso);
  if (!Number.isFinite(at)) return null;
  const days = (now - at) / 86_400_000;
  const options: Intl.DateTimeFormatOptions =
    days < 0.75
      ? { hour: '2-digit', minute: '2-digit' }
      : days < 6
        ? { weekday: 'long', hour: '2-digit', minute: '2-digit' }
        : { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' };
  return new Date(at).toLocaleString(formatLocale(), options);
}

/** The status sentence with its time, when there is one worth saying. */
export function statusLine(screen: StatusScreen, now = Date.now()): string {
  const { state, detail, seen, seen_label: label } = screen.status;
  // Only silence has a time worth saying; a screen that needs attention is talking.
  // Someone's own phone at rest says when it last checked in ("Last checked in 9:40").
  const at = state === 'offline' || label ? seenAt(seen, now) : null;
  return at ? `${label || 'Last seen'} ${at}. ${detail}` : detail;
}

/** What kind of screen it is, in the household's words. */
export const KIND_WORDS: Record<StatusScreen['kind'], string> = {
  wall: 'Wall screen', tablet: 'Tablet', phone: 'Phone', browser: 'Browser screen', tv: 'TV', eink: 'E-ink display',
  get touch() { return t('admin.esp.kindWord'); },
};
