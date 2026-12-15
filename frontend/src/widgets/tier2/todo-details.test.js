// A task's due date, priority and parent set from the list's sheet (#239).
import { describe, expect, it, vi } from 'vitest';

import { draftOf, hasDetails, parentChoices, patchFor, shiftDay, shiftTime, taskFields } from './todo-details.js';
import { todoListFace } from './todo.js';

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

// A Homeframe list kept in each service, as standalone/hub.py states it.
const todoist = { supported_features: 4 | 16 | 32, task_fields: ['due', 'parent', 'priority'], priorities: ['high', 'medium', 'low'] };
const msTodo = { supported_features: 4 | 16, task_fields: ['due', 'priority'], priorities: ['high', 'low'] };

describe('what a list can keep', () => {
  it('reads it from the list: due day and time, the priorities it has, sub-tasks', () => {
    expect(taskFields({ attributes: todoist })).toEqual({ due: true, dueTime: true, priorities: ['high', 'medium', 'low'], parent: true });
    expect(taskFields({ attributes: msTodo })).toEqual({ due: true, dueTime: false, priorities: ['high', 'low'], parent: false });
    // Home Assistant's own list with due dates: no priority, no sub-tasks.
    expect(taskFields({ attributes: { supported_features: 4 | 16 | 32 } })).toEqual({ due: true, dueTime: true, priorities: [], parent: false });
    // A shopping list keeps none; a list that cannot be changed offers nothing.
    expect(hasDetails(taskFields({ attributes: { supported_features: 7 } }))).toBe(false);
    expect(hasDetails(taskFields({ attributes: { ...todoist, supported_features: 16 } }))).toBe(false);
  });

  it('sends only what changed, in the names the server takes', () => {
    const fields = taskFields({ attributes: todoist });
    const first = draftOf({ due: '2026-12-20', priority: 'low', parent: '' });
    expect(patchFor(first, first, fields)).toBeNull();
    expect(patchFor({ ...first, priority: 'high' }, first, fields)).toEqual({ priority: 'high' });
    expect(patchFor({ ...first, day: '' }, first, fields)).toEqual({ due_date: null });
    expect(patchFor({ ...first, time: '09:30' }, first, fields)).toEqual({ due_datetime: '2026-12-20T09:30:00' });
    expect(patchFor({ ...first, parent: 'p' }, first, fields)).toEqual({ parent: 'p' });
    // To Do keeps the day only: a time is never sent to it.
    expect(patchFor({ ...first, day: '2026-12-21', time: '09:30' }, first, taskFields({ attributes: msTodo })))
      .toEqual({ due_date: '2026-12-21' });
  });

  it('steps days and times, and reads a due time back in the house time', () => {
    const now = new Date(2026, 11, 31, 10, 0);
    expect(shiftDay('', 0, now)).toBe('2026-12-31');
    expect(shiftDay('2026-12-31', 1)).toBe('2027-01-01');
    expect(shiftTime('', 0)).toBe('09:00');
    expect(shiftTime('09:00', -30)).toBe('08:30');
    expect(shiftTime('23:30', 30)).toBe('23:30');
    expect(shiftTime('00:00', -30)).toBe('00:00');
    const local = new Date(2026, 11, 20, 15, 30);
    expect(draftOf({ due: local.toISOString() })).toMatchObject({ day: '2026-12-20', time: '15:30' });
    expect(draftOf({ priority: 'urgent' }).priority).toBe('');
  });

  it('offers as a parent only other open tasks that are not its own sub-tasks', () => {
    const items = [
      { uid: 'a', summary: 'Pack' },
      { uid: 'b', summary: 'Socks', parent: 'a' },
      { uid: 'c', summary: 'Done', status: 'completed' },
      { uid: 'd', summary: 'Vet' },
    ];
    expect(parentChoices(items[0], items).map((i) => i.uid)).toEqual(['d']);
  });
});

describe('the details on the wall', () => {
  const items = [
    { uid: 'a', summary: 'Pack', status: 'needs_action' },
    { uid: 'b', summary: 'Book the vet', status: 'needs_action', priority: 'low' },
    { uid: 'c', summary: 'Milk', status: 'completed' },
  ];
  const face = (attributes, api = {}) => {
    const calls = {
      getTodoItems: vi.fn(() => Promise.resolve(items)),
      addTodoItem: vi.fn(),
      updateTodoItem: vi.fn(() => Promise.resolve({ ok: true })),
      ...api,
    };
    const built = todoListFace({
      config: { entity_id: 'todo.homeframe_chores' },
      state: { entity_id: 'todo.homeframe_chores', state: '2', attributes: { friendly_name: 'Chores', ...attributes } },
      api: calls,
    });
    return { ...built, api: calls };
  };
  const press = (root, text) => {
    const button = [...root.querySelectorAll('.hd-todo__editor button')].find((b) => b.textContent === text);
    if (!button) throw new Error(`no button ${text}`);
    button.click();
  };

  it('has no details button where the list keeps no details', async () => {
    const { root } = face({ supported_features: 7 });
    await flush();
    expect(root.querySelector('.hd-todo__details')).toBeNull();
  });

  it('sets a priority, a due day and a parent, and sends them as one change', async () => {
    const { root, api } = face(todoist);
    await flush();
    // Open tasks have it; a ticked-off one does not.
    expect(root.querySelectorAll('.hd-todo__details')).toHaveLength(2);
    root.querySelectorAll('.hd-todo__details')[1].click();
    expect(root.querySelector('.hd-todo__list').hidden).toBe(true);
    expect(root.querySelector('.hd-todo__task').textContent).toBe('Book the vet');
    const save = () => [...root.querySelectorAll('.hd-todo__editor button')].find((b) => b.textContent === 'Save');
    expect(save().disabled).toBe(true);
    press(root, 'High');
    press(root, 'Tomorrow');
    const parent = root.querySelector('.hd-todo__parent');
    expect([...parent.options].map((o) => o.textContent)).toEqual(['Not a sub-task', 'Pack']);
    parent.value = 'a';
    parent.dispatchEvent(new Event('change'));
    save().click();
    await flush();
    const now = new Date();
    const tomorrow = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
    const day = `${tomorrow.getFullYear()}-${String(tomorrow.getMonth() + 1).padStart(2, '0')}-${String(tomorrow.getDate()).padStart(2, '0')}`;
    expect(api.updateTodoItem).toHaveBeenCalledWith('todo.homeframe_chores', 'b', { priority: 'high', due_date: day, parent: 'a' });
    // Back to the list, read again.
    expect(root.querySelector('.hd-todo__list').hidden).toBe(false);
    expect(api.getTodoItems).toHaveBeenCalledTimes(2);
  });

  it('offers only what To Do keeps, and says the server refusal in its words', async () => {
    const refusal = 'Microsoft To Do marks a task high or low only.';
    const { root, api } = face(msTodo, { updateTodoItem: vi.fn(() => Promise.reject(new Error(refusal))) });
    await flush();
    root.querySelector('.hd-todo__details').click();
    const chips = [...root.querySelectorAll('.hd-todo__editor .hd-pickchip')].map((b) => b.textContent);
    expect(chips).toContain('High');
    expect(chips).not.toContain('Medium');
    expect(chips).not.toContain('No time');
    expect(root.querySelector('.hd-todo__parent')).toBeNull();
    press(root, 'Low');
    press(root, 'Save');
    await flush();
    expect(api.updateTodoItem).toHaveBeenCalledWith('todo.homeframe_chores', 'a', { priority: 'low' });
    expect(root.querySelector('.hd-todo__status').textContent).toBe(refusal);
    // Still open, so it can be put right or put away.
    press(root, 'Cancel');
    expect(root.querySelector('.hd-todo__list').hidden).toBe(false);
    expect(api.getTodoItems).toHaveBeenCalledTimes(1);
  });
});
