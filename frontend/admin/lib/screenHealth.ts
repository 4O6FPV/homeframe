/**
 * Two facts a screen reports about itself that only matter once they are off:
 * how much room is left on its disk, and how far its clock is from the
 * server's. The Screens list says them in a few words under a screen's name;
 * the Device tab says them in full with what to do (DeviceHealth.tsx). The
 * thresholds live here, once, so the two never disagree.
 *
 * Both are `null` from a screen too old to report them, and then nothing is
 * said: silence is not a fault.
 */

import type { PanelInfo } from '../api';

/**
 * Below this many MB free a screen's disk is "almost full". The backend's
 * `DISK_LOW_MB` (models/panel.py), which records the `disk_full` event and
 * says "disk full" in the screen's status: keep the two equal.
 */
export const DISK_LOW_MB = 200;

/** A clock this close to the server's is in step: under it is the page's own measuring noise. The server logs a screen past it (CLOCK_SKEW_WARN_S, api/panel_ws/connection.py): keep the two equal. */
export const CLOCK_QUIET_S = 60;

/**
 * Past this the offset is worth attention: sign-ins and secure connections
 * start to be refused, and schedules (night, waking, alarms) run at the
 * wrong time. Between the two it is said, without colour.
 */
export const CLOCK_WARN_S = 5 * 60;

export type HealthTone = 'idle' | 'warn';

/** A short phrase for a screen's row, and how loudly to say it. */
export interface HealthHint {
  tone: HealthTone;
  text: string;
}

/** The screen's browser clock minus the server's, in seconds; null when it has not said. */
export function clockSkew(panel: PanelInfo): number | null {
  const skew = panel.browser_clock_skew_s;
  return typeof skew === 'number' && Number.isFinite(skew) ? skew : null;
}

/** MB free on the screen's disk; null when it has not said. */
export function diskFree(panel: PanelInfo): number | null {
  const free = panel.health?.disk_free_mb;
  return typeof free === 'number' && Number.isFinite(free) ? free : null;
}

export function diskLow(freeMb: number | null): boolean {
  return freeMb !== null && freeMb < DISK_LOW_MB;
}

/** "150 MB free", "1.2 GB free". */
export function freeSpaceWords(freeMb: number): string {
  if (freeMb < 1024) return `${Math.max(0, Math.round(freeMb))} MB free`;
  const gb = freeMb / 1024;
  return `${gb < 10 ? gb.toFixed(1) : Math.round(gb)} GB free`;
}

/** How far, in words: "3 min", "2 hours", "4 days". At least a minute. */
export function offsetWords(seconds: number): string {
  const minutes = Math.max(1, Math.round(Math.abs(seconds) / 60));
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.round(minutes / 60);
  if (hours < 48) return hours === 1 ? '1 hour' : `${hours} hours`;
  return `${Math.round(hours / 24)} days`;
}

/** Whether the clock offset is worth saying at all, and how loudly; null when it is in step. */
export function clockTone(skew: number | null): HealthTone | null {
  if (skew === null || Math.abs(skew) < CLOCK_QUIET_S) return null;
  return Math.abs(skew) >= CLOCK_WARN_S ? 'warn' : 'idle';
}

/**
 * The clock offset as a sentence fragment: "in step with the server",
 * "3 min ahead of the server", "2 hours behind the server". A positive skew
 * is the screen's clock ahead (frontend/src/core/connection.js measures the
 * page's clock minus the server's).
 */
export function clockWords(skew: number): string {
  if (Math.abs(skew) < CLOCK_QUIET_S) return 'in step with the server';
  return `${offsetWords(skew)} ${skew > 0 ? 'ahead of' : 'behind'} the server`;
}

/** What a screen's row says about its disk and clock: nothing, when both are fine or unknown. */
export function rowHints(panel: PanelInfo): HealthHint[] {
  const hints: HealthHint[] = [];
  if (diskLow(diskFree(panel))) hints.push({ tone: 'warn', text: 'Disk almost full' });
  const skew = clockSkew(panel);
  const tone = clockTone(skew);
  if (skew !== null && tone) hints.push({ tone, text: `Clock is ${offsetWords(skew)} off` });
  return hints;
}
