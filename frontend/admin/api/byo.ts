/** Admin API: bring your own services (backend api/connections.py, #138). */

import { request } from './http';
import type { StandaloneState } from './standalone';

export type DavProvider = 'icloud' | 'nextcloud' | 'caldav';

/** One calendar or task list of a CalDAV account, as its server lists it. */
export interface DavCollection {
  url: string;
  name: string;
  colour: string;
  events: boolean;
  tasks: boolean;
  /** The account may change it (a subscribed or shared read-only calendar may not). */
  writable: boolean;
  added: boolean;
  /** The calendar's or list's id in Homeframe, once added. */
  id: string;
}

export interface DavCollections { calendars: DavCollection[]; lists: DavCollection[] }

/** How one connected service is doing (backend standalone/health.py). */
export interface ServiceConnection {
  id: string;
  kind: DavProvider | 'todoist' | 'microsoft_todo' | 'paperless';
  name: string;
  label: string;
  state: 'ok' | 'degraded' | 'needs';
  message: string;
  fix: string;
  help: string;
  checked_at: number | null;
}

/** A list in a task manager, to keep a Homeframe list with. */
export interface RemoteTaskList {
  remote_id: string;
  name: string;
  /** The Homeframe list it is linked to ('' when none). */
  linked: string;
  /** Home Assistant already has this list as this `todo.*` entity ('' when not). */
  in_home_assistant: string;
}

export type TaskSource = 'todoist' | 'microsoft_todo' | 'caldav';

/** Where a document from the household inbox can be stored. */
export interface DocumentDestination {
  service: 'paperless' | 'nextcloud';
  /** Nextcloud: which account. */
  account: string;
  name: string;
  where: string;
}

const base = '/api/connections';
const id = (value: string) => encodeURIComponent(value);

export const byoApi = {
  serviceHealth: () => request<{ connections: ServiceConnection[] }>('GET', base),
  connectDav: (body: { provider: DavProvider; url?: string; username: string; password: string }) =>
    request<DavCollections & { standalone: StandaloneState; account: string }>('POST', `${base}/dav`, body),
  changeDavPassword: (accountId: string, password: string) =>
    request<StandaloneState>('PUT', `${base}/dav/${id(accountId)}`, { password }),
  disconnectDav: (accountId: string) => request<StandaloneState>('DELETE', `${base}/dav/${id(accountId)}`),
  davCollections: (accountId: string) => request<DavCollections>('GET', `${base}/dav/${id(accountId)}/collections`),
  addDavCalendar: (accountId: string, body: { url: string; name?: string; person?: string; writable?: boolean }) =>
    request<StandaloneState>('POST', `${base}/dav/${id(accountId)}/calendars`, body),
  setDavFolder: (accountId: string, folder: string) =>
    request<StandaloneState>('PUT', `${base}/dav/${id(accountId)}/folder`, { folder }),
  connectTodoist: (token: string) =>
    request<{ standalone: StandaloneState; lists: RemoteTaskList[] }>('PUT', `${base}/todoist`, { token }),
  disconnectTodoist: () => request<StandaloneState>('DELETE', `${base}/todoist`),
  taskLists: (source: TaskSource, account = '') =>
    request<{ lists: RemoteTaskList[] }>('GET', `${base}/tasks/${source}/lists?account=${encodeURIComponent(account)}`),
  linkList: (body: { source: TaskSource; account?: string; remote_id: string; list_id?: string; anyway?: boolean }) =>
    request<StandaloneState>('POST', `${base}/tasks/link`, body),
  unlinkList: (listId: string) => request<StandaloneState>('DELETE', `${base}/tasks/link/${id(listId)}`),
  syncList: (listId: string) => request<StandaloneState>('POST', `${base}/tasks/sync/${id(listId)}`),
  connectPaperless: (body: { url: string; token?: string; tags: string[]; inbox_tag: string }) =>
    request<StandaloneState>('PUT', `${base}/paperless`, body),
  disconnectPaperless: () => request<StandaloneState>('DELETE', `${base}/paperless`),
  pullPaperless: () => request<{ brought: number }>('POST', `${base}/paperless/pull`),
  documentDestinations: () => request<{ destinations: DocumentDestination[] }>('GET', `${base}/documents`),
  storeDocument: (itemId: string, body: { service: 'paperless' | 'nextcloud'; account?: string }) =>
    request<{ id: string; status: string }>('POST', `${base}/documents/${id(itemId)}`, body),
};
