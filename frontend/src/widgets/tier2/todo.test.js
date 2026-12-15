// A task manager's due dates, priorities and sub-tasks on the wall's list (#239).
import { afterEach, describe, expect, it, vi } from 'vitest';

import { closeControlSheet } from '../../core/sheet.js';
import { dueText, todoListFace, withSubtasks } from './todo.js';

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

describe('a task manager list on the wall', () => {
  afterEach(() => closeControlSheet());

  const face = (items) => todoListFace({
    config: { entity_id: 'todo.homeframe_chores' },
    state: { entity_id: 'todo.homeframe_chores', state: '3', attributes: { friendly_name: 'Chores' } },
    api: { getTodoItems: vi.fn(() => Promise.resolve(items)), addTodoItem: vi.fn(), updateTodoItem: vi.fn() },
  });

  it('shows when each task is due and how much it matters, sub-tasks under their parent', async () => {
    const today = new Date();
    const iso = (date) => `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
    const tomorrow = new Date(today.getFullYear(), today.getMonth(), today.getDate() + 1);
    const { root } = face([
      { uid: 'a', summary: 'Pack', status: 'needs_action', due: iso(tomorrow), priority: 'high' },
      { uid: 'b', summary: 'Book the vet', status: 'needs_action' },
      { uid: 'c', summary: 'Socks', status: 'needs_action', parent: 'a' },
    ]);
    await flush();
    const rows = [...root.querySelectorAll('.hd-todo__item')];
    expect(rows.map((row) => row.querySelector('.hd-todo__summary').textContent)).toEqual(['Pack', 'Socks', 'Book the vet']);
    expect(rows[0].querySelector('.hd-todo__meta').textContent).toBe('Due tomorrowHigh priority');
    expect(rows[1].hasAttribute('data-subtask')).toBe(true);
    // A plain item says nothing more: a field the service lacks is not there.
    expect(rows[2].querySelector('.hd-todo__meta')).toBeNull();
    expect(rows[2].hasAttribute('data-subtask')).toBe(false);
  });

  it('says overdue in words, and nothing for a task that is done', () => {
    const now = new Date(2026, 11, 13, 10, 0);
    expect(dueText('2026-12-12', now)).toBe('Overdue');
    expect(dueText('2026-12-13', now)).toBe('Due today');
    expect(dueText('2026-12-14', now)).toBe('Due tomorrow');
    expect(dueText('2026-12-20', now)).toMatch(/^Due Dec 20$/);
    expect(dueText(new Date(2026, 11, 13, 9, 0).toISOString(), now)).toBe('Overdue');
    expect(dueText(new Date(2026, 11, 13, 15, 0).toISOString(), now)).toMatch(/^Due today 3:00\sPM$/);
    expect(dueText('', now)).toBe('');
    expect(dueText(undefined, now)).toBe('');
    expect(dueText('soon', now)).toBe('');
  });

  it('says which changes are waiting for the task manager to take them', async () => {
    const { root } = face([
      { uid: 'a', summary: 'Coffee', status: 'needs_action', waiting: true },
      { uid: 'b', summary: 'Milk', status: 'completed', waiting: true, priority: 'low' },
      { uid: 'c', summary: 'Tea', status: 'needs_action' },
    ]);
    await flush();
    const metas = [...root.querySelectorAll('.hd-todo__item')]
      .map((row) => row.querySelector('.hd-todo__meta')?.textContent ?? null);
    expect(metas).toEqual(['Waiting to sync', 'Low priorityWaiting to sync', null]);
  });

  it('keeps a sub-task whose parent is not shown, and survives a loop', () => {
    const order = (items) => withSubtasks(items).map(({ item, sub }) => `${item.uid}${sub ? '*' : ''}`);
    expect(order([{ uid: 'x', parent: 'gone' }, { uid: 'y' }])).toEqual(['x', 'y']);
    expect(order([{ uid: 'p', parent: 'q' }, { uid: 'q', parent: 'p' }])).toEqual(['p*', 'q*']);
  });
});
