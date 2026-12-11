/**
 * A screen's readings, for its Diagnostics: what the device says about itself,
 * one rung at a time, in its own vocabulary.
 *
 * The verdict (Working, Offline, Needs attention…) is not decided here any
 * more. It is the server's, judged per kind of device (backend
 * core/screen_status.py) and shared by every page through the house status,
 * because three copies of it in the browser disagreed with each other and
 * judged a browser screen as if it were a Pi with an agent.
 *
 * The rungs stay, as evidence beside the verdict: a failing one is named, and
 * one the device did not report is unknown, never passed and never failed.
 */

import type { FullyHealth, KioskHealth, PanelInfo } from '../api';
import type { RestartKind } from '../api/panels';
import { kioskAppName } from '../lib/kiosk';
import { t } from '../../src/core/i18n.js';

/** A rung's own state; `unknown` is a device that did not say. */
export type RungLevel = 'ok' | 'warn' | 'danger' | 'unknown';

/** One thing a device says about itself, named so a failure can be pointed at. */
export interface Rung {
  /** Which rung this is — "Screen", "Page", "Battery". */
  name: string;
  /** What it says, as it is shown. */
  text: string;
  level: RungLevel;
}

/**
 * How long a panel may go quiet before it counts as missing.
 *
 * The agent reports every 30 seconds (`heartbeat_seconds`), so 90s is three
 * missed reports — long enough that one dropped packet on the LAN is not a fault,
 * short enough that a wall panel nobody is looking at does not stay "fine" for
 * ten minutes after its Pi has locked up.
 */
export const SILENT_AFTER_MS = 90_000;

/**
 * Below this a tablet is running out of power rather than merely running.
 *
 * Only ever a warning, and only when the device also says it is off its charger:
 * a wall tablet is normally powered forever, so a low battery is a fact about a
 * cable somebody pulled, not about the panel — and it is still hours away from
 * anything going dark.
 */
export const LOW_BATTERY = 15;

/** Seconds/minutes/hours, in the fewest characters that stay unambiguous. */
export function since(iso: string | null | undefined, now = Date.now()): string | null {
  if (!iso) return null;
  const at = Date.parse(iso);
  if (!Number.isFinite(at)) return null;
  const seconds = Math.max(0, Math.round((now - at) / 1000));
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)}m`;
  if (seconds < 86_400) return `${Math.round(seconds / 3600)}h`;
  return `${Math.round(seconds / 86_400)}d`;
}

/** The keeper's own stamp, falling back to the merged one a pre-split server sends. */
function agentSeen(panel: PanelInfo): string | null {
  return panel.agent_last_seen ?? panel.last_seen ?? null;
}

/** Whether a timestamp is inside the silence window. */
function fresh(iso: string | null | undefined, now: number): boolean {
  if (!iso) return false;
  const at = Date.parse(iso);
  return Number.isFinite(at) && now - at <= SILENT_AFTER_MS;
}

/**
 * The tablet's rungs, always all of them, including the ones it did not answer.
 *
 * Showing only what is known would make an unknown rung invisible, and an
 * invisible rung reads as a rung that passed — which is how a display that is
 * never wrong becomes a display that is never checked.
 */
export function tabletRungs(device: FullyHealth): Rung[] {
  const known = (name: string, text: string | null | undefined, level: RungLevel = 'ok'): Rung =>
    text ? { name, text, level } : { name, text: `${name} unknown`, level: 'unknown' };

  const battery = device.battery_level;
  const screen = device.screen_on;
  const page = device.page_ok;

  return [
    known('Device', device.device_name),
    known('App', device.app_version ? `Fully ${device.app_version}` : null),
    typeof battery === 'number'
      ? {
          name: 'Battery',
          text: `${battery}%${device.plugged_in ? ' charging' : ''}`,
          level: battery < LOW_BATTERY && device.plugged_in !== true ? 'warn' : 'ok',
        }
      : known('Battery', null),
    typeof screen === 'boolean'
      // Off is not a fault: it is what a night window or an idle timeout asked
      // for, and the panel obeying its own policy is the system working.
      ? { name: 'Screen', text: screen ? 'Screen on' : 'Screen off', level: 'ok' }
      : known('Screen', null),
    typeof page === 'boolean'
      ? {
          name: 'Page',
          text: page ? 'Board loaded' : 'Not showing its board',
          level: page ? 'ok' : 'danger',
        }
      // The common case, and the one that must not be read as a fault: real
      // tablets report an empty current page while showing the panel perfectly.
      : known('Page', null),
  ];
}

/**
 * An adopted kiosk app's rungs (#51), in the same three-valued way as a Fully
 * tablet's: every rung shown, an unsaid one as unknown, never as a fault. Why
 * the app was not reached leads when it was not.
 */
export function kioskRungs(device: KioskHealth, app: string): Rung[] {
  const battery = device.battery_level;
  const screen = device.screen_on;
  const page = device.page_ok;
  const rungs: Rung[] = [];
  if (device.unreachable) {
    rungs.push({ name: t('admin.kiosk.rung.reach'), text: device.unreachable, level: 'danger' });
  }
  rungs.push(
    device.app_version
      ? { name: t('admin.kiosk.rung.app'), text: `${app} ${device.app_version}`, level: 'ok' }
      : { name: t('admin.kiosk.rung.app'), text: t('admin.kiosk.rung.app.unknown'), level: 'unknown' },
    typeof battery === 'number'
      ? {
          name: t('admin.kiosk.rung.battery'),
          text: device.charging
            ? t('admin.kiosk.rung.battery.charging', { level: battery })
            : t('admin.kiosk.rung.battery.value', { level: battery }),
          level: battery < LOW_BATTERY && device.charging === false ? 'warn' : 'ok',
        }
      : { name: t('admin.kiosk.rung.battery'), text: t('admin.kiosk.rung.battery.unknown'), level: 'unknown' },
    typeof screen === 'boolean'
      ? { name: t('admin.kiosk.rung.screen'), text: t(screen ? 'admin.kiosk.rung.screen.on' : 'admin.kiosk.rung.screen.off'), level: 'ok' }
      : { name: t('admin.kiosk.rung.screen'), text: t('admin.kiosk.rung.screen.unknown'), level: 'unknown' },
    typeof page === 'boolean'
      ? { name: t('admin.kiosk.rung.page'), text: t(page ? 'admin.kiosk.rung.page.ok' : 'admin.kiosk.rung.page.wrong'), level: page ? 'ok' : 'danger' }
      : { name: t('admin.kiosk.rung.page'), text: t('admin.kiosk.rung.page.unknown'), level: 'unknown' },
  );
  return rungs;
}

/**
 * A Pi's rungs — the glass and the plumbing under it, each one named.
 *
 * These are the fields the backend has reported all along and the admin showed
 * one bit of. The Aug-15 postmortem's finding was that every health signal
 * measured plumbing — a socket, a port, a DPMS command — and none measured the
 * glass; `page_painting` and `screensaver_shown` are the glass, and they sit in
 * the same strip as the rest so a green row is a row of *named* greens.
 *
 * Always all six, including the ones the agent did not answer. A missing rung
 * reads as a rung that passed, which is how a display that is never wrong
 * becomes a display nobody checks. The two stamps are kept separate on purpose:
 * "agent 4s · browser 3d" is the kitchen's three-day failure, said in six words.
 */
export function glassRungs(panel: PanelInfo, now = Date.now()): Rung[] {
  const agentAt = agentSeen(panel);
  const agentAgo = since(agentAt, now);
  const browserAgo = since(panel.browser_last_seen, now);
  const health = panel.health ?? {};

  const agent: Rung = agentAgo
    ? { name: 'Agent', text: `agent ${agentAgo}`, level: fresh(agentAt, now) ? 'ok' : 'danger' }
    : { name: 'Agent', text: 'agent never', level: 'danger' };

  // The live subscription is the more direct fact; the stamp says how long.
  // `null` from the server is "does not apply to this device", not a fault.
  let browser: Rung;
  if (panel.screen_connected === true) {
    browser = { name: 'Browser', text: `browser ${browserAgo ?? 'attached'}`, level: 'ok' };
  } else if (panel.screen_connected === false) {
    browser = { name: 'Browser', text: browserAgo ? `browser gone ${browserAgo}` : 'browser none', level: 'danger' };
  } else if (browserAgo) {
    browser = {
      name: 'Browser',
      text: `browser ${browserAgo}`,
      level: fresh(panel.browser_last_seen, now) ? 'ok' : 'danger',
    };
  } else {
    browser = { name: 'Browser', text: 'browser unknown', level: 'unknown' };
  }

  // The strip's words are lower-case readings ("power unknown"), the rung's
  // `name` is the label a tooltip or a test addresses it by.
  const tri = (name: string, value: boolean | null | undefined, yes: string, no: string, bad: RungLevel): Rung =>
    typeof value === 'boolean'
      ? { name, text: value ? yes : no, level: value ? 'ok' : bad }
      : { name, text: `${name === 'CDP' ? name : name.toLowerCase()} unknown`, level: 'unknown' };

  const shown = health.screensaver_shown;
  const face: Rung = shown
    ? { name: 'Face', text: shown === 'awake' ? 'awake' : `${shown} face`, level: 'ok' }
    : { name: 'Face', text: 'face unknown', level: 'unknown' };

  const rungs = [
    agent,
    browser,
    tri('CDP', health.cdp_ok, 'CDP', 'CDP down', 'warn'),
    tri('Power', health.power_ok, 'power', 'power unverified', 'warn'),
    tri('Painting', health.page_painting, 'painting', 'not painting', 'danger'),
    face,
  ];
  // The touchscreen is the Pi agent's to judge; a tablet's app has no say.
  if (panel.platform !== 'android' && panel.platform !== 'ios') rungs.push(touchRung(panel));
  const restarts = restartRung(
    health.restarts, health.last_restart, now, health.restarts_asked, health.last_restart_asked,
  );
  return restarts ? [...rungs, restarts] : rungs;
}

/**
 * The touchscreen, as the Pi's agent judges it (#222): fine, sending touches
 * nobody made, reporting them off the screen, or not measured (no
 * touchscreen, an older agent). A screen set to ignore touch says so, and so
 * does one whose touch the Pi itself keeps from the kiosk (#189).
 */
export function touchRung(panel: PanelInfo): Rung {
  const faults = panel.health?.touch_faults;
  if (panel.ignore_touch) return { name: 'Touch', text: t('admin.health.touch.ignored'), level: 'ok' };
  // Kept from the kiosk before it started, for something nobody chose (#189):
  // the screen is up because its touch is off.
  const taken = (panel.health?.touch_blocked ?? []).filter((why) => why !== 'asked');
  if (taken.length > 0) {
    const id = taken.every((why) => why === 'crash_loop') ? 'blockedCrash' : 'blocked';
    return { name: 'Touch', text: t(`admin.health.touch.${id}`), level: 'warn' };
  }
  if (!Array.isArray(faults)) return { name: 'Touch', text: t('admin.health.touch.unknown'), level: 'unknown' };
  if (faults.length === 0) return { name: 'Touch', text: t('admin.health.touch.ok'), level: 'ok' };
  const stream = faults.includes('stream');
  const off = faults.includes('off_screen');
  const id = stream && off ? 'both' : off ? 'offScreen' : 'stream';
  return { name: 'Touch', text: t(`admin.health.touch.${id}`), level: 'warn' };
}

/** What each restart kind is called in the strip (backend `RESTART_KINDS`). */
const RESTART_WORDS: Record<RestartKind, string> = {
  kiosk: 'browser',
  app: 'app',
  renderer: 'renderer',
  hang: 'hang',
  frozen: 'frozen page',
  reboot: 'reboot',
  agent: 'agent',
  wifi: 'Wi-Fi',
};

/** A restart within this long is worth a warning dot rather than a plain one. */
const RECENT_RESTART_MS = 86_400_000;

/**
 * The screen's restarts of itself (#134), as one reading: "restarts: browser
 * 3 · app 1 · last: frozen page, 2:04 PM". Only when it has some — a device
 * that never restarted, or is too old to say, gets no rung rather than an
 * "unknown" one, because zero restarts is not a fault to be checked. A
 * restart in the last day is a warning: the screen works, but something is
 * holding it up. A restart Homeframe or a person asked for (an update,
 * Restart; `asked`, `lastAsked`, #213) is not one of the screen's own: it
 * is taken out of the totals, and is neither "the last one" nor a warning.
 */
export function restartRung(
  totals: Partial<Record<RestartKind, number>> | null | undefined,
  last: { kind: string; reason: string; at: number } | null | undefined,
  now = Date.now(),
  asked?: Partial<Record<RestartKind, number>> | null,
  lastAsked = false,
): Rung | null {
  if (!totals) return null;
  if (lastAsked) last = null;
  const counted = (Object.keys(RESTART_WORDS) as RestartKind[])
    .map((kind) => [kind, Math.max(0, (totals[kind] ?? 0) - (asked?.[kind] ?? 0))] as const)
    .filter(([, count]) => typeof count === 'number' && count > 0);
  if (counted.length === 0) return null;
  const parts = counted.map(([kind, count]) => `${RESTART_WORDS[kind]} ${count}`);
  let level: RungLevel = 'ok';
  if (last && Number.isFinite(last.at) && last.at > 0) {
    const at = last.at * 1000;
    const when = new Date(at);
    const sameDay = when.toDateString() === new Date(now).toDateString();
    const time = when.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
    const day = sameDay ? '' : `${when.toLocaleDateString([], { month: 'short', day: 'numeric' })} `;
    const word = RESTART_WORDS[last.kind as RestartKind] ?? last.kind;
    parts.push(`last: ${word}, ${day}${time}`);
    if (now - at < RECENT_RESTART_MS) level = 'warn';
  }
  return { name: 'Restarts', text: `restarts: ${parts.join(' · ')}`, level };
}

/** The readings for any panel: a tablet's own report, or a Pi's rungs. */
export function rungsFor(panel: PanelInfo, now = Date.now()): Rung[] {
  if ((panel.kind ?? 'agent') === 'fully') return panel.fully_health ? tabletRungs(panel.fully_health) : [];
  if (panel.kind === 'kiosk') return panel.kiosk_health ? kioskRungs(panel.kiosk_health, kioskAppName(panel)) : [];
  return glassRungs(panel, now);
}

/**
 * The dot per state: round when fine or unsaid, square when failed (hue alone
 * is not a status), hollow and dim when unknown — a third state that looks like one.
 */
const RUNG: Record<RungLevel, string> = {
  ok: 'before:bg-ok',
  warn: 'font-semibold text-warn before:bg-warn',
  danger: 'font-semibold text-alert before:rounded-[2px] before:bg-alert',
  unknown: 'before:bg-transparent before:opacity-70 before:shadow-[inset_0_0_0_1.5px_var(--color-ink-2)]',
};

/**
 * The rung strip: a dot and a word per rung, rather than six chips — six pills
 * in a table cell is a row of buttons, and these are readings, not controls.
 * `is-<level>` stays on each as the state's name.
 */
export function RungStrip({ rungs }: { rungs: Rung[] }) {
  return (
    <span className="mt-2xs flex flex-wrap gap-x-sm gap-y-2xs text-xs leading-[1.4] text-ink-2 tabular-nums">
      {rungs.map((rung) => (
        <span
          key={rung.name}
          className={`is-${rung.level} inline-flex items-center gap-[5px] whitespace-nowrap before:size-[7px] before:flex-none before:rounded-full before:content-[''] ${RUNG[rung.level]}`}
          title={rung.name}
        >
          {rung.text}
        </span>
      ))}
    </span>
  );
}
