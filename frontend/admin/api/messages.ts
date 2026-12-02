/** Admin API: messages for a person or a room (backend api/messages.py, docs/MESSAGES.md). */

import { request } from './http';

export type MessageStatus = 'waiting' | 'showing' | 'seen' | 'expired' | 'canceled';
export type MessagePrivacy = 'away' | 'always' | 'never';

export interface SentMessage {
  id: string;
  to_kind: 'person' | 'room';
  to: string;
  to_name: string;
  text: string;
  urgent: boolean;
  sender: string;
  /** Seconds since the epoch. */
  sent_at: number;
  expires_at: number;
  status: MessageStatus;
  /** Where it is now, or why it waits. */
  reason: string;
  shown_on: string[];
  finished_at: number | null;
  seen_on: string;
}

export interface MessagesOverview {
  messages: SentMessage[];
  people: { entity_id: string; name: string }[];
  rooms: { id: string; name: string }[];
  settings: { privacy: MessagePrivacy };
}

export interface NewMessage {
  person?: string;
  room?: string;
  text: string;
  urgent?: boolean;
  hours?: number;
}

export const messagesApi = {
  messages: () => request<MessagesOverview>('GET', '/api/messages'),
  sendMessage: (body: NewMessage) => request<{ ok: boolean; message: SentMessage }>('POST', '/api/messages', body),
  cancelMessage: (id: string) =>
    request<{ ok: boolean; message: SentMessage }>('POST', `/api/messages/${encodeURIComponent(id)}/cancel`),
  saveMessageSettings: (privacy: MessagePrivacy) =>
    request<{ privacy: MessagePrivacy }>('PUT', '/api/messages/settings', { privacy }),
};
