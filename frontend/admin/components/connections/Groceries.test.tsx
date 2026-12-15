/** Share the shopping list, and sort what is on it by aisle (#136; backend api/groceries.py). */

import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../../api', () => {
  class MockApiError extends Error {
    constructor(message: string, readonly status: number) { super(message); }
  }
  return { ApiError: MockApiError, api: { shareGroceries: vi.fn(), sortGroceries: vi.fn() } };
});

import { api, ApiError } from '../../api';
import { ShareList } from './Groceries';

const mocked = api as unknown as Record<string, ReturnType<typeof vi.fn>>;
const SHARE = {
  target: 'home_assistant', list: 'todo.shopping_list', name: 'Shopping list', count: 3,
  lists: [{ id: 'todo.shopping_list', name: 'Shopping list' }], groups: [],
};

beforeEach(() => {
  for (const fn of Object.values(mocked)) fn.mockReset();
  mocked.shareGroceries!.mockResolvedValue(SHARE);
});

describe('sorting the shopping list by aisle', () => {
  it('sorts the list it shows and says how it went', async () => {
    mocked.sortGroceries!.mockResolvedValue({ target: 'home_assistant', list: SHARE.list, name: 'Shopping list', count: 3, moved: 2 });
    render(<ShareList />);
    fireEvent.click(await screen.findByRole('button', { name: 'Sort by aisle' }));
    expect(await screen.findByText('Sorted 3 items on Shopping list by aisle.')).toBeTruthy();
    expect(mocked.sortGroceries).toHaveBeenCalledWith('todo.shopping_list');
    // No raw list id on screen: the list's name.
    expect(document.body.textContent).not.toMatch(/todo\./);
  });

  it('says when it was in order already, and when the list refuses', async () => {
    mocked.sortGroceries!.mockResolvedValueOnce({ target: 'mealie', list: SHARE.list, name: 'Shopping list', count: 3, moved: 0 });
    render(<ShareList />);
    const button = await screen.findByRole('button', { name: 'Sort by aisle' });
    fireEvent.click(button);
    expect(await screen.findByText('Shopping list is already in aisle order.')).toBeTruthy();
    mocked.sortGroceries!.mockRejectedValueOnce(new ApiError('This list keeps its own order, so Homeframe cannot sort it.', 409));
    fireEvent.click(button);
    expect(await screen.findByText(/keeps its own order/)).toBeTruthy();
  });
});
