/** Admin API: send the shopping list to a Kroger cart (#136; backend api/kroger.py). */

import { request } from './http';

export interface KrogerSettings {
  enabled: boolean;
  client_id: string;
  /** Where Kroger sends the sign-in back, as registered in the household's Kroger app. */
  redirect_uri: string;
  location_id: string;
  location_name: string;
  modality: 'PICKUP' | 'DELIVERY';
  has_client_secret?: boolean;
  connected?: boolean;
}

export interface KrogerProduct {
  upc: string;
  description: string;
  brand?: string;
  size?: string;
  price?: number | null;
  image?: string;
}

export interface KrogerRow {
  text: string;
  key: string;
  products: KrogerProduct[];
  /** The product chosen for this item before (its UPC), or ''. */
  chosen: string;
  remembered: boolean;
}

export interface KrogerMatch {
  lists: { id: string; name: string }[];
  list: string;
  name: string;
  items: KrogerRow[];
  /** Items past the ones matched at once. */
  more: number;
}

export interface KrogerPick {
  key: string;
  upc: string;
  description: string;
  size?: string;
  quantity?: number;
}

export const krogerApi = {
  settings: () => request<KrogerSettings>('GET', '/api/kroger'),
  save: (body: KrogerSettings & { client_secret?: string | null }) => request<KrogerSettings>('PUT', '/api/kroger', body),
  signIn: () => request<{ url: string }>('POST', '/api/kroger/sign-in'),
  signOut: () => request<KrogerSettings>('DELETE', '/api/kroger/sign-in'),
  finish: (address: string) => request<KrogerSettings>('POST', '/api/kroger/finish', { address }),
  stores: (zip: string) => request<{ stores: { id: string; name: string }[] }>('GET', '/api/kroger/stores', undefined, { zip }),
  match: (list = '') => request<KrogerMatch>('POST', '/api/kroger/match', { list }),
  cart: (items: KrogerPick[]) => request<{ added: number }>('POST', '/api/kroger/cart', { items }),
};
