/** Admin API: every connected service's health (backend api/integrations.py, docs/INTEGRATIONS.md). */

import { request } from './http';

export type IntegrationState = 'ok' | 'problem' | 'unknown' | 'off';

/** What went wrong, as a code the page turns into words (admin.integrations.problem.*). */
export interface IntegrationProblem {
  code: 'refused' | 'signed_out' | 'not_admin' | 'no_answer' | 'timeout' | 'not_found' | 'error'
    | 'fell_back' | 'other';
  /** Only for `other`: the service's own words, cleaned of addresses and keys. */
  detail?: string;
}

/** tested.yaml's verdict on the version the service reports. */
export interface IntegrationCompat {
  status: 'tested' | 'newer' | 'older' | 'breaks' | 'unknown';
  oldest: string | null;
  newest: string | null;
  note?: string;
}

/** One line of "what it powers": its words are admin.integrations.powers.<what>. */
export interface IntegrationPower {
  what: string;
  count?: number;
}

export interface Integration {
  id: string;
  name: string;
  /** What its login is called: api_key, token, login (user name and password) or sign_in. */
  credential: 'api_key' | 'token' | 'login' | 'sign_in';
  /** Where it is fixed: an admin hash. */
  fix: string;
  help: string;
  /** False: Test re-reads what the server keeps (no request of its own). */
  live: boolean;
  set_up: boolean;
  state: IntegrationState;
  /** When the state began (epoch seconds), when that is known. */
  since: number | null;
  checked_at: number | null;
  problem: IntegrationProblem | null;
  /** host[:port] as typed in its settings; never a path or a login. */
  host: string;
  version: string;
  compat: IntegrationCompat;
  /** Calendars, albums: how many are failing of how many. */
  failing: number;
  total: number;
  powers: IntegrationPower[];
  /** How many screens rely on it. */
  screens: number;
  /** Weather: the service that forecasts. */
  provider?: string;
  /** ntfy: when a notification last went out and when one last failed (epoch seconds),
   *  for the house and for each person with ntfy set up. */
  delivery?: { last_ok: number | null; last_failed: number | null; people?: DeliveryPerson[] };
}

/** ntfy, one person (#239): whether their own last notification got through.
 *  Their name and the times, never their topic or token. */
export interface DeliveryPerson {
  id: string;
  name: string;
  /** unknown: nothing has been sent to them yet. */
  state: 'ok' | 'problem' | 'unknown';
  /** problem: when their run of failures began. */
  since: number | null;
  last_ok: number | null;
  last_failed: number | null;
  problem: IntegrationProblem | null;
  /** Why the last one that failed did, whatever the state now. */
  last_problem?: IntegrationProblem | null;
}

export interface IntegrationsView {
  integrations: Integration[];
  /** Broken, and a screen relies on it: Home's banner. */
  broken_on_screens: string[];
}

export const integrationsApi = {
  integrations: () => request<IntegrationsView>('GET', '/api/integrations'),
  testIntegration: (id: string) =>
    request<{ integration: Integration }>('POST', `/api/integrations/${encodeURIComponent(id)}/test`),
};
