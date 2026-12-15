/**
 * The words for an integration's state (Settings → Integrations and Home's
 * banner): its problem as a sentence, what it powers, its version's verdict.
 * The server sends codes (backend integrations/model.py); the words are here,
 * from the catalog, so they read the same everywhere.
 */

import type { DeliveryPerson, Integration, IntegrationPower } from '../api/integrations';
import { formatLocale, t } from '../../src/core/i18n.js';

/** "Immich rejected the API key", "Plex didn't answer at 192.0.2.10:32400". */
export function problemSentence(item: Integration): string {
  const problem = item.problem;
  const name = item.name;
  if (!problem) return t('admin.integrations.problem.unknown', { name });
  switch (problem.code) {
    case 'refused':
      return t(`admin.integrations.problem.refused.${item.credential}`, { name });
    case 'no_answer':
    case 'timeout':
    case 'not_found':
      return item.host
        ? t(`admin.integrations.problem.${problem.code}At`, { name, host: item.host })
        : t(`admin.integrations.problem.${problem.code}`, { name });
    case 'fell_back':
      return t('admin.integrations.problem.fell_back', { provider: item.provider ?? name });
    case 'signed_out':
    case 'not_admin':
    case 'error':
      return t(`admin.integrations.problem.${problem.code}`, { name });
    default:
      return problem.detail
        ? t('admin.integrations.problem.other', { name, detail: problem.detail })
        : t('admin.integrations.problem.unknown', { name });
  }
}

/** Why one person's ntfy notifications are not arriving, in a short sentence:
 *  "The ntfy server rejected their token." Never the topic. */
export function personProblem(person: DeliveryPerson, last = false): string {
  const code = (last ? person.last_problem?.code : person.problem?.code) ?? 'error';
  const known = ['refused', 'no_answer', 'timeout', 'not_found', 'error'];
  return t(`admin.integrations.person.why.${known.includes(code) ? code : 'error'}`);
}

export function powerWords(power: IntegrationPower): string {
  return t(`admin.integrations.powers.${power.what}`, power.count === undefined ? {} : { count: power.count });
}

/** The version's line: "Version 3.4.2", and the table's verdict on it. */
export function compatWords(item: Integration): string | null {
  const { compat } = item;
  if (!item.version) return null;
  switch (compat.status) {
    case 'tested': return t('admin.integrations.compat.tested');
    case 'newer': return t('admin.integrations.compat.newer', { newest: compat.newest ?? '' });
    case 'older': return t('admin.integrations.compat.older', { oldest: compat.oldest ?? '' });
    case 'breaks': return t('admin.integrations.compat.breaks', { note: compat.note ?? '' });
    default: return null;
  }
}

/** A moment as the house's locale writes it: "Dec 3, 9:40 AM". */
export function when(epochSeconds: number): string {
  return new Date(epochSeconds * 1000).toLocaleString(formatLocale(), {
    month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit',
  });
}

/** Problems first, then what works, then what is not set up; by name within each. */
export function grouped(items: Integration[]): { attention: Integration[]; working: Integration[]; unset: Integration[] } {
  const byName = (a: Integration, b: Integration) => a.name.localeCompare(b.name);
  return {
    attention: items.filter((i) => i.state === 'problem').sort(byName),
    working: items.filter((i) => i.state === 'ok' || i.state === 'unknown'),
    unset: items.filter((i) => i.state === 'off'),
  };
}
