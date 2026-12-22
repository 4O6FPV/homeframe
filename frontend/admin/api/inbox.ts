/** Admin API: the household inbox (backend api/inbox.py, api/inbox_settings.py; #127, #52). */

import { request, requestForm } from './http';
import { withBase } from '../lib/base';

export type InboxStatus = 'pending' | 'done' | 'dismissed';
export type ProposalStatus = 'proposed' | 'writing' | 'approved' | 'rejected';
export type ProposalKind = 'event' | 'todo' | 'meal';

export interface Proposal {
  id: string;
  kind: ProposalKind;
  status: ProposalStatus;
  title: string;
  /** 0..1: the reader's own, lowered when a name or a date was a guess. */
  confidence: number;
  /** The words in the document it came from. */
  source: string;
  who: { id: string; name: string }[];
  warnings: string[];
  error?: string;
  decided_by?: string;
  edited?: string[];
  // An event
  all_day?: boolean;
  /** A date (all day) or a datetime with its UTC offset. */
  start?: string;
  end?: string;
  location?: string;
  calendar?: string;
  rrule?: string;
  /** "every Tuesday until May 26" */
  repeat?: string;
  notes?: string;
  // A list item
  list?: string;
  due?: string;
  // A meal
  date?: string;
  slot?: string;
}

export interface InboxHistory {
  at: number;
  by: string;
  what: string;
  title?: string;
  error?: string;
  count?: number;
}

export interface InboxItem {
  id: string;
  kind: 'photo' | 'pdf' | 'text';
  content_type: string;
  bytes: number;
  /** The file's own name on the phone, when it had one. */
  name: string;
  note: string;
  /** A text item's words (the first 2,000 characters). */
  text?: string;
  by_name: string;
  via?: string;
  /** Seconds since the epoch. */
  at: number;
  status: InboxStatus;
  /** What the reader called it: "the school flyer". */
  title?: string;
  reading?: { state: 'none' | 'queued' | 'reading' | 'read' | 'failed'; error?: string; provider?: string; count?: number; at?: number };
  proposals?: Proposal[];
  history?: InboxHistory[];
  /** Whether the original is still kept (the retention setting deletes it). */
  file?: boolean;
  /** A photo kept as its link (fetched when read or opened): the host it is on. */
  link_host?: string;
  /** Stored in a document service (Paperless-ngx, a Nextcloud folder): where and when. */
  filed?: { service: string; at: number };
}

export interface EmailSettings {
  enabled: boolean;
  host: string;
  port: number;
  username: string;
  folder: string;
  senders: string[];
  every_minutes: number;
}

export interface InboxSettings {
  provider: 'off' | 'ha' | 'openai';
  ha_entity: string;
  openai_url: string;
  openai_model: string;
  auto_read: boolean;
  retention_days: number;
  default_calendar: string;
  email: EmailSettings;
  /** Wall screens offer the waiting proposals, decided with an adult's PIN. */
  wall_approvals?: boolean;
  /** The household's own Telegram bot (its token is a secret, like the key). */
  telegram?: { enabled: boolean };
  /** The household's own signal-cli-rest-api and the number registered in it. */
  signal?: { enabled: boolean; url: string; number: string };
  has_openai_key?: boolean;
  has_imap_password?: boolean;
  has_telegram_token?: boolean;
}

export interface TelegramState {
  /** The bot's user name, once Telegram said it (on Signal: the household's number). */
  bot: string;
  /** What went wrong last, in words; empty while it works. */
  error: string;
  linked: { user: string; name: string; at: number }[];
  people: { id: string; name: string }[];
}

export interface TelegramCode {
  code: string;
  /** Seconds since the epoch. */
  expires: number;
  bot: string;
  /** Opens the bot with the code filled in; empty until the bot's name is known. */
  link: string;
}

export interface InboxChoices {
  ai_tasks: { id: string; name: string }[];
  calendars: { id: string; name: string }[];
  lists: { id: string; name: string }[];
  meals: boolean;
  people: { id: string; name: string; kid: boolean }[];
  zone: string;
  ha: boolean;
}

const item = (id: string) => `/api/inbox/${encodeURIComponent(id)}`;

export const inboxApi = {
  inbox: () => request<{ items: InboxItem[]; pending: number; reading?: boolean }>('GET', '/api/inbox'),
  markInbox: (id: string, status: InboxStatus) => request<InboxItem>('POST', item(id), { status }),
  deleteInbox: (id: string) => request<{ ok: boolean }>('DELETE', item(id)),
  /** Where the file opens, in a tab of its own. */
  inboxFileUrl: (id: string) => withBase(`${item(id)}/file`),
  upload: (file: File, note = '') => {
    const form = new FormData();
    form.append('file', file);
    if (note) form.append('note', note);
    return requestForm<InboxItem>('POST', '/api/inbox/upload', form);
  },
  addText: (text: string, note = '') => request<InboxItem>('POST', '/api/inbox/text', { text, note }),
  addLink: (url: string, note = '') => request<InboxItem>('POST', '/api/inbox/link', { url, note }),
  read: (id: string) => request<InboxItem>('POST', `${item(id)}/read`),
  decide: (id: string, proposalId: string, action: 'approve' | 'reject', edits?: Partial<Proposal>) =>
    request<InboxItem>('POST', `${item(id)}/proposals/${encodeURIComponent(proposalId)}`, { action, edits: edits ?? null }),
  settings: () => request<InboxSettings>('GET', '/api/inbox-settings'),
  saveSettings: (settings: InboxSettings & { openai_key?: string | null; imap_password?: string | null; telegram_token?: string | null }) =>
    request<InboxSettings>('PUT', '/api/inbox-settings', settings),
  choices: () => request<InboxChoices>('GET', '/api/inbox-settings/choices'),
  testReader: () => request<{ ok: boolean; message: string }>('POST', '/api/inbox-settings/test'),
  testEmail: () => request<{ ok: boolean; message: string }>('POST', '/api/inbox-settings/test-email'),
  testTelegram: () => request<{ ok: boolean; message: string }>('POST', '/api/inbox-settings/test-telegram'),
  telegram: () => request<TelegramState>('GET', '/api/inbox-settings/telegram'),
  telegramCode: (user: string) => request<TelegramCode>('POST', '/api/inbox-settings/telegram/code', { user }),
  /** The signed-in person's own: whether the house has a bot, and whether they are linked to it. */
  myTelegram: () => request<{ enabled: boolean; bot: string; linked: boolean }>('GET', '/api/inbox-settings/telegram/me'),
  myTelegramCode: () => request<TelegramCode>('POST', '/api/inbox-settings/telegram/me/code'),
  telegramUnlink: (user: string) => request<{ ok: boolean }>('DELETE', `/api/inbox-settings/telegram/links/${encodeURIComponent(user)}`),
  testSignal: () => request<{ ok: boolean; message: string }>('POST', '/api/inbox-settings/test-signal'),
  signal: () => request<TelegramState>('GET', '/api/inbox-settings/signal'),
  signalCode: (user: string) => request<TelegramCode>('POST', '/api/inbox-settings/signal/code', { user }),
  mySignal: () => request<{ enabled: boolean; bot: string; linked: boolean }>('GET', '/api/inbox-settings/signal/me'),
  mySignalCode: () => request<TelegramCode>('POST', '/api/inbox-settings/signal/me/code'),
  signalUnlink: (user: string) => request<{ ok: boolean }>('DELETE', `/api/inbox-settings/signal/links/${encodeURIComponent(user)}`),
};

/** Which messenger a link-code screen is for: the same screens serve both. */
export type Messenger = 'telegram' | 'signal';
