/**
 * The "Add a wall screen" guide's pieces that are not drawing: its steps, what
 * it remembers between visits, a hostname from a room, the server's errors as
 * what to do about them, and a probe's findings in plain words.
 *
 * Kept apart from the components so each rule has one place and a test of its
 * own (lib/piSetup.test.ts).
 */

import { ApiError } from '../api';
import type { ProbeResult } from '../types';

export type PiStep = 'need' | 'flash' | 'power' | 'signin' | 'check' | 'room' | 'install' | 'verify';
export const PI_STEPS: PiStep[] = ['need', 'flash', 'power', 'signin', 'check', 'room', 'install', 'verify'];

export type Rotation = 0 | 90 | 180 | 270;

/** How often the guide asks again while it waits on the Pi. */
export const FIND_MS = 5000;
export const INSTALL_POLL_MS = 2000;
export const VERIFY_MS = 3000;
/** A fresh card resizes itself and restarts once on its first boot: give it a while. */
export const PATIENCE_MS = 6 * 60_000;

/**
 * What the guide remembers in this browser, so leaving mid-way resumes. Never
 * a password or a key: those live in one step's state and nowhere else.
 */
export interface PiSaved {
  step?: PiStep;
  room?: string;
  hostname?: string;
  /** The address the Pi was found at, which every later step connects to. */
  host?: string;
  user?: string;
  /** This server's key is on the Pi: later steps sign in with it. */
  signedIn?: boolean;
  panelId?: string;
  board?: string;
  /** Undefined is "leave it as it is" (a Pi already on a wall). */
  rotate?: Rotation;
  /** Mirrored left to right as well (a screen seen in a mirror or through glass from behind). */
  flip?: boolean;
  timezone?: string;
  reboot?: boolean;
  /**
   * A Pi that already runs a desktop: make it a Homeframe screen only (its
   * desktop off at boot, kept), rather than run beside it. Asked only then.
   */
  replaceDesktop?: boolean;
  /** Not set up before (the check found no agent): it is restarted once at the end. */
  newPi?: boolean;
}

export const savedKey = (panelId?: string) => `hda-pi-setup:${panelId ?? 'new'}`;

export function readSaved(key: string): PiSaved {
  try {
    const value = JSON.parse(window.localStorage.getItem(key) ?? '{}') as PiSaved & { password?: unknown };
    // Belt and braces: an older build or a hand-edit must not bring one back.
    delete value.password;
    return value;
  } catch {
    return {};
  }
}

export function writeSaved(key: string, saved: PiSaved | null) {
  try {
    if (saved) window.localStorage.setItem(key, JSON.stringify(saved));
    else window.localStorage.removeItem(key);
  } catch {
    // Private windows refuse storage: the guide then starts from the top.
  }
}

/** `Kitchen` → `kitchen-screen`: what Imager will accept as a hostname. */
export function suggestHostname(room: string): string {
  const base = room
    .normalize('NFKD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 50);
  return base ? `${base}-screen` : 'wall-screen';
}

/** Letters, digits and dashes, not starting or ending with a dash. */
export function validHostname(name: string): boolean {
  return /^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$/.test(name);
}

/** The server's `{ detail: { error, code } }`, or its plain words. */
export function failure(cause: unknown): { code: string; message: string } {
  if (cause instanceof ApiError) {
    const detail = (cause.detail as { detail?: unknown } | undefined)?.detail;
    if (detail && typeof detail === 'object') {
      const { error, code } = detail as { error?: string; code?: string };
      return { code: code ?? '', message: error ?? cause.message };
    }
    return { code: '', message: typeof detail === 'string' ? detail : cause.message };
  }
  return { code: '', message: cause instanceof Error ? cause.message : String(cause) };
}

/** What went wrong, said as what to do about it. The server's words stay at the end for a helper. */
export function plainError(code: string, message: string): string {
  const said = message.toLowerCase();
  if (code === 'host_key_changed') {
    return 'This Pi is not the one this server remembers at that address. If you flashed its card again, '
      + 'that is expected: choose "Trust the new key". If you did not, another device may be answering there.';
  }
  if (code === 'timeout' || said.includes('did not answer')) {
    return 'The Pi did not answer. Check it is switched on and on the same network, then try again.';
  }
  if (said.includes('refused those credentials')) {
    return 'The Pi did not accept that username and password. Use exactly the ones you typed in Imager (capitals count).';
  }
  if (said.includes('not accepting ssh')) {
    return 'The Pi is on the network but sign-in (SSH) is off. Flash the card again with Services → Enable SSH ticked.';
  }
  if (code === 'no_sudo') {
    return 'That user cannot install software without typing a password each time. Go back to "Sign in" and sign in with the password, so this server can arrange it.';
  }
  if (code === 'key_refused' || code === 'key_not_saved') {
    return 'The Pi would not keep this server\'s key. Check the username is the one from Imager, then sign in again.';
  }
  if (code === 'bad_key') return message;
  if (code === 'install_failed') {
    return 'The install stopped on the Pi. Try again: it carries on safely from where it was. If it stops at the same step twice, the details below are what a helper needs.';
  }
  if (code === 'no_agent_source') {
    return 'This server is missing the screen software it installs. Whoever set up the server needs to fix that.';
  }
  return `Something went wrong (${message}). Try again.`;
}

/** The lines the Check step shows: what this Pi is, in words. */
export function describeProbe(probe: ProbeResult): { ok: string[]; problems: string[] } {
  const ok: string[] = [];
  const problems: string[] = [];
  const memory = probe.memory_mb >= 1000 ? `${Math.round(probe.memory_mb / 1024)} GB` : `${probe.memory_mb} MB`;
  ok.push(probe.model ? `${probe.model}${probe.memory_mb ? `, with ${memory} of memory` : ''}.` : 'A computer this guide does not recognize; it will still try.');
  if (probe.resolution) ok.push(`A screen is connected (${probe.resolution.replace('x', ' × ')}).`);
  else problems.push('No screen found. Check the HDMI cable is in the port nearest the power socket and the screen is switched on, then check again.');
  if (probe.touch) ok.push(`Touch works: ${probe.touch}.`);
  else if (probe.touch !== undefined) ok.push('No touchscreen found. That is fine for a screen you only look at.');
  ok.push(probe.kiosk_mode === 'desktop'
    ? `This Pi already runs a desktop (as ${probe.desktop_user || 'its user'}). The screen software runs inside it rather than replacing it.`
    : 'It will run one full-screen board and nothing else, starting by itself when it is switched on.');
  if (probe.tier === 'low') ok.push('Lighter visuals: on this smaller Pi, animations are kept simple so it stays smooth.');
  if (probe.has_agent) ok.push('It is already set up as a screen. Installing again is safe: it keeps its settings and updates the software.');
  if (!probe.can_sudo) problems.push('That user cannot install software without a password. Go back to "Sign in" and sign in with the password.');
  if (probe.kms === false) problems.push('The graphics driver is off on this card. Flash it again with Raspberry Pi OS Lite (64-bit).');
  return { ok, problems };
}

/** This browser's time zone, which the Pi's clock is offered. */
export function browserTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || '';
  } catch {
    return '';
  }
}
