/**
 * Household records (backend api/house_records.py): the house's appliances,
 * their warranties and manuals. Adults only; every answer is the whole list.
 */

import { withBase } from '../lib/base';
import { request, requestForm } from './http';

export interface ApplianceFields {
  name: string;
  brand: string;
  model: string;
  serial: string;
  /** YYYY-MM-DD, or '' */
  purchased: string;
  /** YYYY-MM-DD, or '' */
  warranty_ends: string;
  manual_url: string;
  notes: string;
  /** Days before the warranty ends that adults' phones are told; 0: never. */
  remind_days: number;
}

export interface Appliance extends ApplianceFields {
  id: string;
  manual_file: { name: string; size: number } | null;
  /** Negative once it has ended; null without a warranty date. */
  warranty_days_left: number | null;
}

export interface HouseRecordsState {
  today: string;
  appliances: Appliance[];
  /** After an add: the new appliance's id. */
  id?: string;
}

const BASE = '/api/house-records';
const at = (id: string) => `${BASE}/${encodeURIComponent(id)}`;

export const houseRecordsApi = {
  houseRecords: () => request<HouseRecordsState>('GET', BASE),
  addAppliance: (fields: ApplianceFields) => request<HouseRecordsState>('POST', BASE, fields),
  changeAppliance: (id: string, fields: ApplianceFields) => request<HouseRecordsState>('PUT', at(id), fields),
  removeAppliance: (id: string) => request<HouseRecordsState>('DELETE', at(id)),
  /** A PDF up to 25 MB. */
  uploadManual: (id: string, file: File) => {
    const form = new FormData();
    form.append('file', file);
    return requestForm<HouseRecordsState>('POST', `${at(id)}/manual`, form);
  },
  removeManual: (id: string) => request<HouseRecordsState>('DELETE', `${at(id)}/manual`),
  /** Where the uploaded manual opens (signed-in, adults only). */
  manualUrl: (id: string) => withBase(`${at(id)}/manual`),
};
