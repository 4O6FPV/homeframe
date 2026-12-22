/**
 * Kroger cart (#136): off until set up; once signed in with a store, the list
 * is matched, each match can be changed or skipped, and only the kept ones go
 * to the cart.
 */

import { act, fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
  settings: vi.fn(), save: vi.fn(), signIn: vi.fn(), signOut: vi.fn(), finish: vi.fn(),
  stores: vi.fn(), match: vi.fn(), cart: vi.fn(),
}));
vi.mock('../../api/kroger', () => ({ krogerApi: api }));

import { Kroger, picksFrom } from './Kroger';

const READY = { enabled: true, client_id: 'app-1', redirect_uri: 'http://homeframe.example.test/api/kroger/callback', location_id: '01400943', location_name: 'Kroger Main St', modality: 'PICKUP' as const, has_client_secret: true, connected: true };
const MATCH = {
  lists: [{ id: 'todo.shopping_list', name: 'Shopping' }], list: 'todo.shopping_list', name: 'Shopping', more: 0,
  items: [
    { text: '2 cups milk', key: 'milk', chosen: '', remembered: false, products: [
      { upc: '0001111041700', description: 'Kroger 2% Milk', size: '1 gal', price: 3.49 },
      { upc: '0001111041600', description: 'Kroger Whole Milk', size: '1 gal', price: 3.59 }] },
    { text: 'Onions', key: 'onion', chosen: '0000000004665', remembered: true, products: [
      { upc: '0000000004665', description: 'Yellow Onion', size: '1 each', price: 0.99 }] },
    { text: 'Birthday candles', key: 'birthday candle', chosen: '', remembered: false, products: [] },
  ],
};

beforeEach(() => {
  vi.clearAllMocks();
  api.settings.mockResolvedValue(READY);
  api.match.mockResolvedValue(MATCH);
  api.cart.mockResolvedValue({ added: 1 });
});

describe('the Kroger cart', () => {
  it('keeps only the chosen products', () => {
    expect(picksFrom(MATCH, { milk: '0001111041600', onion: '' })).toEqual([
      { key: 'milk', upc: '0001111041600', description: 'Kroger Whole Milk', size: '1 gal', quantity: 1 }]);
  });

  it('is only a switch until it is turned on', async () => {
    api.settings.mockResolvedValue({ ...READY, enabled: false, connected: false, has_client_secret: false });
    render(<Kroger />);
    expect(await screen.findByLabelText('Send the shopping list to a Kroger cart')).toBeTruthy();
    expect(screen.queryByText('Client ID')).toBeNull();
  });

  it('matches the list, lets a match be skipped, and sends the rest', async () => {
    render(<Kroger />);
    fireEvent.click(await screen.findByRole('button', { name: 'Match the shopping list' }));
    const milk = await screen.findByLabelText('Product for 2 cups milk');
    expect((milk as HTMLSelectElement).value).toBe('0001111041700');
    expect((screen.getByLabelText('Product for Onions') as HTMLSelectElement).value).toBe('0000000004665');
    expect(screen.getByText('Not found at your store')).toBeTruthy();
    fireEvent.change(milk, { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add 1 to the Kroger cart' }));
    await act(async () => {});
    expect(api.cart).toHaveBeenCalledWith([{ key: 'onion', upc: '0000000004665', description: 'Yellow Onion', size: '1 each', quantity: 1 }]);
    expect(await screen.findByText("Added 1 to your Kroger cart. Check out in Kroger's app.")).toBeTruthy();
  });
});
