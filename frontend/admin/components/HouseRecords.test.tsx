/**
 * Household → Records (#136), against a stubbed API: an appliance is added
 * with its warranty and a PDF manual, the list says how long the warranty has
 * left, and a manual link that is not a web address is refused before saving.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { registerCatalog } from '../../src/core/i18n.js';
import adminWords from '../../src/i18n/en/admin';
import type { Appliance } from '../api/houseRecords';

registerCatalog('en', adminWords);

const mocks = vi.hoisted(() => ({
  houseRecords: vi.fn(),
  addAppliance: vi.fn(),
  changeAppliance: vi.fn(),
  removeAppliance: vi.fn(),
  uploadManual: vi.fn(),
  removeManual: vi.fn(),
  manualUrl: (id: string) => `/api/house-records/${id}/manual`,
}));
vi.mock('../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});

import { HouseRecords, warrantyWords } from './HouseRecords';

const DISHWASHER: Appliance = {
  id: 'a1', name: 'Dishwasher', brand: 'Acme', model: 'DW-100', serial: 'SN-0001', purchased: '2025-01-10',
  warranty_ends: '2027-01-13', manual_url: '', notes: '', remind_days: 30,
  manual_file: { name: 'manual.pdf', size: 10 }, warranty_days_left: 30,
};

describe('Household records', () => {
  beforeEach(() => {
    Object.values(mocks).forEach((mock) => typeof mock === 'function' && 'mockReset' in mock && mock.mockReset());
    mocks.houseRecords.mockResolvedValue({ today: '2026-12-14', appliances: [] });
  });

  it('adds an appliance and uploads its manual', async () => {
    mocks.addAppliance.mockResolvedValue({ today: '2026-12-14', appliances: [{ ...DISHWASHER, manual_file: null }], id: 'a1' });
    mocks.uploadManual.mockResolvedValue({ today: '2026-12-14', appliances: [DISHWASHER] });
    render(<HouseRecords />);
    fireEvent.click(await screen.findByRole('button', { name: 'Add an appliance' }));
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Dishwasher' } });
    fireEvent.change(screen.getByLabelText('Serial number'), { target: { value: 'SN-0001' } });
    fireEvent.change(screen.getByLabelText('Warranty ends'), { target: { value: '2027-01-13' } });
    const pdf = new File(['%PDF-1.4'], 'manual.pdf', { type: 'application/pdf' });
    fireEvent.change(screen.getByLabelText('Choose a PDF…'), { target: { files: [pdf] } });
    fireEvent.click(screen.getByRole('button', { name: 'Save appliance' }));
    await waitFor(() => expect(mocks.uploadManual).toHaveBeenCalledWith('a1', pdf));
    expect(mocks.addAppliance.mock.calls[0]![0]).toMatchObject({ name: 'Dishwasher', serial: 'SN-0001', warranty_ends: '2027-01-13', remind_days: 30 });
    expect(await screen.findByText('Saved Dishwasher.')).toBeTruthy();
    expect(screen.getByText(/warranty ends in 30 days/)).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Manual (PDF)' }).getAttribute('href')).toBe('/api/house-records/a1/manual');
  });

  it('refuses a manual link that is not a web address', async () => {
    render(<HouseRecords />);
    fireEvent.click(await screen.findByRole('button', { name: 'Add an appliance' }));
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Fridge' } });
    fireEvent.change(screen.getByLabelText('Manual link'), { target: { value: 'javascript:alert(1)' } });
    expect(screen.getByRole('button', { name: 'Save appliance' }).hasAttribute('disabled')).toBe(true);
    expect(screen.getByText('A link starts with https:// or http://')).toBeTruthy();
  });

  it('says where a warranty stands', () => {
    expect(warrantyWords({ warranty_ends: '', warranty_days_left: null })).toBe('');
    expect(warrantyWords({ warranty_ends: '2026-12-15', warranty_days_left: 1 })).toBe('warranty ends tomorrow');
    expect(warrantyWords({ warranty_ends: '2028-01-13', warranty_days_left: 395 })).toBe('under warranty until January 13, 2028');
    expect(warrantyWords({ warranty_ends: '2026-01-13', warranty_days_left: -335 })).toBe('warranty ended January 13, 2026');
  });
});
