/** Admin API: the household inbox (backend api/inbox.py; #127, #52). */

import { request } from './http';
import { withBase } from '../lib/base';

export type InboxStatus = 'pending' | 'done' | 'dismissed';

export interface InboxItem {
  id: string;
  kind: 'photo' | 'pdf';
  content_type: string;
  bytes: number;
  /** The file's own name on the phone, when it had one. */
  name: string;
  note: string;
  by_name: string;
  /** Seconds since the epoch. */
  at: number;
  status: InboxStatus;
}

export const inboxApi = {
  inbox: () => request<{ items: InboxItem[]; pending: number }>('GET', '/api/inbox'),
  markInbox: (id: string, status: InboxStatus) =>
    request<InboxItem>('POST', `/api/inbox/${encodeURIComponent(id)}`, { status }),
  deleteInbox: (id: string) => request<{ ok: boolean }>('DELETE', `/api/inbox/${encodeURIComponent(id)}`),
  /** Where the file opens, in a tab of its own. */
  inboxFileUrl: (id: string) => withBase(`/api/inbox/${encodeURIComponent(id)}/file`),
};
