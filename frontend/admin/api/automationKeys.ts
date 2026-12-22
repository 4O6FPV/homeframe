/** Admin API: the automation API's keys, their webhooks, and whether AI assistants are on
 *  (backend api/automation_keys.py; docs/AUTOMATION-API.md). */

import { request } from './http';

/** A key as the admin sees it: never the key, nor its webhook's address. */
export interface AutomationKey {
  id: string;
  name: string;
  scopes: string[];
  created_at: string;
  created_by: string | null;
  last_used_at: string | null;
  webhook: boolean;
  webhook_signed: boolean;
  /** Scopes given for a while, each with when it ends (backend automation/access.py). */
  temporary?: TemporaryScope[];
}

/** A scope given for a while: it ends by itself at `until`. */
export interface TemporaryScope {
  scope: string;
  until: string;
}

/** One of the scopes a key can hold. Its words are the admin catalog's (`admin.automation.scope.<id>.*`). */
export interface AutomationScope {
  id: string;
  default: boolean;
}

/** An assistant that signed in with OAuth (backend api/oauth.py): no key was pasted. */
export interface ConnectedAssistant {
  id: string;
  name: string;
  /** What the client calls itself, when the admin named it otherwise. */
  client_name: string;
  scopes: string[];
  temporary?: TemporaryScope[];
  created_at: string;
  last_used_at: string | null;
  approved_by: string | null;
}

/** What an assistant asked for, waiting for an adult (backend api/assistant_access.py). */
export interface AssistantRequest {
  id: string;
  kind: 'access' | 'rule' | 'board_copy';
  owner_id: string;
  owner_kind: 'key' | 'assistant';
  /** The key's or the connected assistant's name. */
  name: string;
  reason: string;
  created_at: string;
  /** What it may do now. */
  holds?: string[];
  /** access: the scopes asked for, and for how many hours (null: it did not say). */
  scopes?: string[];
  hours?: number | null;
  /** rule: the rule as it would be saved, and the names of what it points at. */
  rule?: Record<string, unknown>;
  names?: { board?: string; room?: string; panel?: string; people?: Record<string, string> };
  /** board_copy: the board copied, and the copy's name ('' for the usual one). */
  board_name?: string;
  copy_name?: string;
}

export interface AutomationKeys {
  keys: AutomationKey[];
  assistants?: ConnectedAssistant[];
  scopes: AutomationScope[];
  mcp: { enabled: boolean; path: string; feature: string };
}

/** What making a key (or a new webhook) answers, the only time these are shown. */
export interface AutomationKeyMade extends AutomationKey {
  token?: string;
  webhook_path?: string;
  webhook_secret?: string;
}

export const automationKeysApi = {
  listAutomationKeys: () => request<AutomationKeys>('GET', '/api/automation/keys'),
  createAutomationKey: (body: { name: string; scopes: string[]; webhook: boolean; signed: boolean }) =>
    request<AutomationKeyMade>('POST', '/api/automation/keys', body),
  changeAutomationKey: (id: string, body: { name?: string; scopes?: string[] }) =>
    request<AutomationKey>('PATCH', `/api/automation/keys/${encodeURIComponent(id)}`, body),
  newAutomationWebhook: (id: string, signed: boolean) =>
    request<AutomationKeyMade>('POST', `/api/automation/keys/${encodeURIComponent(id)}/webhook`, { signed }),
  removeAutomationWebhook: (id: string) =>
    request<AutomationKey>('DELETE', `/api/automation/keys/${encodeURIComponent(id)}/webhook`),
  revokeAutomationKey: (id: string) =>
    request<{ ok: boolean }>('DELETE', `/api/automation/keys/${encodeURIComponent(id)}`),
  changeAssistant: (id: string, body: { name?: string; scopes?: string[] }) =>
    request<ConnectedAssistant>('PATCH', `/api/automation/assistants/${encodeURIComponent(id)}`, body),
  takeBackAccess: (id: string, scope: string) =>
    request<{ ok: boolean }>('DELETE', `/api/automation/access/${encodeURIComponent(id)}/${encodeURIComponent(scope)}`),
  listAssistantRequests: () => request<{ requests: AssistantRequest[] }>('GET', '/api/automation/requests'),
  approveAssistantRequest: (id: string, body: { scopes?: string[]; hours?: number | null }) =>
    request<{ ok: boolean }>('POST', `/api/automation/requests/${encodeURIComponent(id)}/approve`, body),
  denyAssistantRequest: (id: string) =>
    request<{ ok: boolean }>('POST', `/api/automation/requests/${encodeURIComponent(id)}/deny`),
  disconnectAssistant: (id: string) =>
    request<{ ok: boolean }>('DELETE', `/api/automation/assistants/${encodeURIComponent(id)}`),
};
