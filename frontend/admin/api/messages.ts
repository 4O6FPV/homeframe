/** Admin API: messages for a person or a room (backend api/messages.py, docs/MESSAGES.md). */

import { request } from './http';

export type MessageStatus = 'waiting' | 'showing' | 'seen' | 'expired' | 'canceled';
export type MessagePrivacy = 'away' | 'always' | 'never';
/** Where a message to a person goes: where they are, only their phone, or both. */
export type MessageDeliver = 'auto' | 'phone' | 'both';

export interface SentMessage {
  id: string;
  to_kind: 'person' | 'room';
  to: string;
  to_name: string;
  text: string;
  urgent: boolean;
  /** Its own choice; null is the person's default. */
  deliver?: MessageDeliver | null;
  silent?: boolean;
  /** The screens chosen when it was sent (#127); empty is where the rules say. */
  screens?: string[];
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
  /** `phone`: a phone to send to; `deliver`: their default. */
  people: { entity_id: string; name: string; phone?: boolean; deliver?: MessageDeliver }[];
  rooms: { id: string; name: string }[];
  /** The screens a message can be sent to by choice (#127): walls, tablets and TVs. */
  screens?: MessageScreen[];
  settings: { privacy: MessagePrivacy; chime?: boolean };
}

export interface MessageScreen {
  id: string;
  name: string;
  room: string | null;
  room_name: string;
  kind: 'screen' | 'tv';
  /** Its page open (a TV: online) now. */
  online: boolean;
}

export interface NewMessage {
  person?: string;
  room?: string;
  text: string;
  urgent?: boolean;
  hours?: number;
  /** Unset: the person's default. */
  deliver?: MessageDeliver;
  /** No chime on the screens it shows on. */
  silent?: boolean;
  /** The screens it appears on (#127); unset is where the rules say. */
  screens?: string[];
}

export const messagesApi = {
  messages: () => request<MessagesOverview>('GET', '/api/messages'),
  sendMessage: (body: NewMessage) => request<{ ok: boolean; message: SentMessage }>('POST', '/api/messages', body),
  cancelMessage: (id: string) =>
    request<{ ok: boolean; message: SentMessage }>('POST', `/api/messages/${encodeURIComponent(id)}/cancel`),
  saveMessageSettings: (privacy: MessagePrivacy) =>
    request<{ privacy: MessagePrivacy; chime: boolean }>('PUT', '/api/messages/settings', { privacy }),
  saveMessageChime: (chime: boolean) =>
    request<{ privacy: MessagePrivacy; chime: boolean }>('PUT', '/api/messages/settings', { chime }),
};
