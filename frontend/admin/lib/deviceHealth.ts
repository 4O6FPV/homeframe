/**
 * Device health in words (#123): the fleet's order and filters, and each
 * fact and check the server sends (backend core/device_health.py,
 * core/device_checks.py) said in the house's language.
 *
 * The server sends numbers and codes; every sentence is here, through the
 * `admin.health.*` catalog, so a translation covers the whole page. A fact
 * the device did not report gives `null`, and the page leaves it out.
 */

import type { HealthCheck, HealthError, HealthRestarts, HealthSoftware, HealthVitals, ScreenHealth } from '../api';
import { formatLocale, hasMessage, t } from '../../src/core/i18n.js';
import { formatTemperature } from '../../src/core/locale.js';

export type HealthFilter = 'all' | 'trouble' | 'fine';
export type HealthSort = 'trouble' | 'name' | 'seen';

/** Offline, or on but wrong: what "Needs attention" counts. Setting up is a to-do. */
export function needsAttention(screen: ScreenHealth): boolean {
  return screen.status.state === 'offline' || screen.status.state === 'attention';
}

export function filterScreens(screens: ScreenHealth[], filter: HealthFilter): ScreenHealth[] {
  if (filter === 'trouble') return screens.filter(needsAttention);
  if (filter === 'fine') return screens.filter((s) => s.status.state === 'working' || s.status.state === 'asleep');
  return screens;
}

const byName = (a: ScreenHealth, b: ScreenHealth) => a.name.localeCompare(b.name, formatLocale());

export function sortScreens(screens: ScreenHealth[], sort: HealthSort): ScreenHealth[] {
  const list = [...screens];
  if (sort === 'name') return list.sort(byName);
  if (sort === 'seen') {
    // Longest silent first: the one nobody has heard from is the question.
    const age = (s: ScreenHealth) => (s.seen_ago_s ?? Number.POSITIVE_INFINITY);
    return list.sort((a, b) => age(b) - age(a) || byName(a, b));
  }
  return list.sort((a, b) => b.trouble - a.trouble || byName(a, b));
}

/** "8 screens, 1 needs attention." and, apart, the screens still being set up. */
export function summaryLine(screens: ScreenHealth[]): { line: string; setup: string | null } {
  const counted = screens.filter((s) => s.status.state !== 'setup');
  const setup = screens.length - counted.length;
  return {
    line: t('admin.health.summary', { total: counted.length, attention: counted.filter(needsAttention).length }),
    setup: setup ? t('admin.health.summary.setup', { count: setup }) : null,
  };
}

/** "18 minutes", "3 hours", "2 days": at least a minute. */
export function duration(seconds: number): string {
  const minutes = Math.max(1, Math.round(seconds / 60));
  if (minutes < 60) return t('admin.health.duration.minutes', { count: minutes });
  const hours = Math.round(minutes / 60);
  if (hours < 48) return t('admin.health.duration.hours', { count: hours });
  return t('admin.health.duration.days', { count: Math.round(hours / 24) });
}

/** "Seconds ago", "18 minutes ago", "Never". */
export function seenWords(screen: Pick<ScreenHealth, 'seen_ago_s'>): string {
  const age = screen.seen_ago_s;
  if (age === null || age === undefined) return t('admin.health.seen.never');
  if (age < 60) return t('admin.health.seen.now');
  return t('admin.health.seen.ago', { since: duration(age) });
}

/** A date the house's way: "Dec 4, 9:40 AM". */
export function whenWords(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return null;
  return at.toLocaleString(formatLocale(), { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
}

/** Wi-Fi in four words, at the thresholds Diagnose uses (backend WIFI_WEAK_DBM is -75). */
export function wifiQuality(dbm: number): 'excellent' | 'good' | 'fair' | 'weak' {
  if (dbm >= -55) return 'excellent';
  if (dbm >= -67) return 'good';
  if (dbm >= -75) return 'fair';
  return 'weak';
}

export function wifiWords(vitals: HealthVitals): string | null {
  if (vitals.network === 'ethernet') return t('admin.health.wifi.wired');
  if (typeof vitals.wifi_rssi_dbm !== 'number') return null;
  return t(`admin.health.wifi.${wifiQuality(vitals.wifi_rssi_dbm)}`, { dbm: vitals.wifi_rssi_dbm });
}

export function batteryWords(vitals: HealthVitals): string | null {
  if (typeof vitals.battery !== 'number') return null;
  const percent = vitals.battery;
  if (vitals.charging) return t('admin.health.battery.charging', { percent });
  if (vitals.plugged === true) return t('admin.health.battery.plugged', { percent });
  if (vitals.plugged === false) return t('admin.health.battery.unplugged', { percent });
  return t('admin.health.battery.plain', { percent });
}

export function tempWords(vitals: HealthVitals): string | null {
  if (typeof vitals.temp_c !== 'number') return null;
  const temp = formatTemperature(vitals.temp_c);
  return t(vitals.temp_source === 'battery' ? 'admin.health.temp.battery' : 'admin.health.temp.cpu', { temp });
}

/** "812 MB", "1.5 GB", "21 GB". */
export function storageAmount(mb: number): string {
  if (mb < 1024) return t('admin.health.storage.mb', { mb: Math.max(0, Math.round(mb)) });
  const gb = mb / 1024;
  const digits = gb < 10 ? 1 : 0;
  return t('admin.health.storage.gb', {
    gb: new Intl.NumberFormat(formatLocale(), { maximumFractionDigits: digits, minimumFractionDigits: digits }).format(gb),
  });
}

export function storageWords(vitals: HealthVitals): string | null {
  if (typeof vitals.storage_free_mb !== 'number') return null;
  return t('admin.health.storage.free', { amount: storageAmount(vitals.storage_free_mb) });
}

export function uptimeWords(vitals: HealthVitals): string | null {
  return typeof vitals.uptime_s === 'number' ? duration(vitals.uptime_s) : null;
}

export function versionWords(software: HealthSoftware): string | null {
  const { version } = software;
  if (!version) return null;
  if (software.update === 'failed') return t('admin.health.version.failed', { version });
  if (software.update === 'updating' || software.update === 'queued') return t('admin.health.version.updating', { version });
  if (software.via_play) {
    return t(software.store === 'amazon' ? 'admin.health.version.amazon' : 'admin.health.version.play', { version });
  }
  if (software.behind && software.latest) return t('admin.health.version.behind', { version, latest: software.latest });
  if (software.behind === false) return t('admin.health.version.current', { version });
  return t('admin.health.version.plain', { version });
}

export function errorWords(error: HealthError | null): string | null {
  if (!error) return null;
  const key = `admin.health.error.${error.kind}`;
  const what = hasMessage(key) ? t(key) : error.kind;
  const when = whenWords(error.at);
  return when ? t('admin.health.error.when', { what, when }) : what;
}

export function restartsWords(restarts: HealthRestarts | null): string | null {
  if (!restarts) return null;
  const count = t('admin.health.restarts.week', { count: restarts.week });
  const when = whenWords(restarts.last?.at);
  return when ? t('admin.health.restarts.last', { count, when }) : count;
}

/** A check's values as its sentence says them: a duration, an amount, a temperature. */
function checkValues(check: HealthCheck, name: string): Record<string, string | number> {
  const { minutes, mb, celsius, ...rest } = check.params;
  return {
    ...rest,
    name,
    ...(typeof minutes === 'number' ? { since: duration(minutes * 60) } : {}),
    ...(typeof mb === 'number' ? { free: storageAmount(mb) } : {}),
    ...(typeof celsius === 'number' ? { temp: formatTemperature(celsius) } : {}),
  };
}

/** What the check found, in one sentence. */
export function checkSentence(check: HealthCheck, name: string): string {
  const key = `admin.health.check.${check.id}.${check.reason}`;
  return hasMessage(key) ? t(key, checkValues(check, name)) : `${check.id}: ${check.reason}`;
}

/** What to do about it; null for a check that is fine or has nothing to do. */
export function checkFix(check: HealthCheck, name: string): string | null {
  if (check.result !== 'fail' && check.result !== 'warn') return null;
  const key = `admin.health.fix.${check.id}.${check.reason}`;
  return hasMessage(key) ? t(key, checkValues(check, name)) : null;
}
