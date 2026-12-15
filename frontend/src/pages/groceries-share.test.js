// Share the shopping list as text by aisle (#136): the words, and how they are handed on.
import { afterEach, describe, expect, it, vi } from 'vitest';

import { closeControlSheet } from '../core/sheet.js';
import { todoListFace } from '../widgets/tier2/todo.js';
import { canShareSheet, handOn, shareText } from './groceries-share.js';

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));
const touch = { matchMedia: () => ({ matches: true }) };
const mouse = { matchMedia: () => ({ matches: false }) };

describe('the shopping list as text', () => {
  it('writes each aisle under its heading, in the order given', () => {
    expect(shareText({
      name: 'Groceries',
      groups: [{ aisle: 'dairy', items: ['Sour cream'] }, { aisle: 'produce', items: ['2 onions', 'Basil'] }],
    })).toBe('Groceries\n\nDairy\n- Sour cream\n\nProduce\n- 2 onions\n- Basil\n');
  });

  it("heads one of the house's own Mealie labels with its name", () => {
    expect(shareText({
      groups: [{ aisle: 'produce', items: ['Basil'] }, { aisle: 'other', label: 'Asian market', items: ['Tofu'] }],
    })).toBe('Produce\n- Basil\n\nAsian market\n- Tofu\n');
    expect(shareText({ groups: [{ aisle: 'other', label: 'Costco', items: ['Paper towels'] }] }))
      .toBe('Costco\n- Paper towels\n');
  });

  it('leaves the headings off a list that is all Other, and writes nothing for an empty one', () => {
    expect(shareText({ groups: [{ aisle: 'other', items: ['Call the plumber'] }] })).toBe('- Call the plumber\n');
    expect(shareText({ name: 'Groceries', groups: [] })).toBe('');
    expect(shareText(null)).toBe('');
  });
});

describe('handing the text on', () => {
  it('opens the share sheet on a touch screen that has one', async () => {
    const share = vi.fn(() => Promise.resolve());
    expect(canShareSheet({ share }, touch)).toBe(true);
    expect(await handOn('- Milk\n', 'Groceries', { share }, touch)).toBe('shared');
    expect(share).toHaveBeenCalledWith({ title: 'Groceries', text: '- Milk\n' });
  });

  it('says nothing when the person closes the sheet', async () => {
    const share = vi.fn(() => Promise.reject(Object.assign(new Error('closed'), { name: 'AbortError' })));
    expect(await handOn('- Milk\n', '', { share }, touch)).toBe('canceled');
  });

  it('copies on a computer, even one whose browser can share', async () => {
    const share = vi.fn();
    const writeText = vi.fn(() => Promise.resolve());
    vi.stubGlobal('isSecureContext', true);
    try {
      expect(await handOn('- Milk\n', '', { share, clipboard: { writeText } }, { ...mouse, document })).toBe('copied');
    } finally {
      vi.unstubAllGlobals();
    }
    expect(share).not.toHaveBeenCalled();
    expect(writeText).toHaveBeenCalledWith('- Milk\n');
  });
});

describe('Share list on the wall list sheet', () => {
  afterEach(() => closeControlSheet());

  it('reads what is left by aisle and hands it on', async () => {
    const groceryShare = vi.fn(() => Promise.resolve({ name: 'Groceries', groups: [{ aisle: 'dairy', items: ['Milk'] }] }));
    const notify = vi.fn();
    const writeText = vi.fn(() => Promise.resolve());
    vi.stubGlobal('navigator', { clipboard: { writeText } });
    vi.stubGlobal('isSecureContext', true);
    try {
      const { root } = todoListFace({
        config: { entity_id: 'todo.groceries' },
        state: { entity_id: 'todo.groceries', state: '1', attributes: { friendly_name: 'Groceries' } },
        api: { getTodoItems: vi.fn(() => Promise.resolve([])), addTodoItem: vi.fn(), updateTodoItem: vi.fn(), groceryShare },
        notify,
      });
      const button = root.querySelector('.hd-todo__share');
      expect(button.textContent).toBe('Share list');
      button.click();
      await flush();
      await flush();
      expect(groceryShare).toHaveBeenCalledWith('todo.groceries');
      expect(writeText).toHaveBeenCalledWith('Groceries\n\nDairy\n- Milk\n');
      expect(notify).toHaveBeenCalledWith('List copied. Paste it into a message or a delivery app.', 'info');
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('is not offered where the server cannot share', () => {
    const { root } = todoListFace({
      config: { entity_id: 'todo.groceries' },
      state: null,
      api: { getTodoItems: vi.fn(() => Promise.resolve([])) },
    });
    expect(root.querySelector('.hd-todo__share')).toBeNull();
  });
});
