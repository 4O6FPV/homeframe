// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';

import { inboxSheet, proposalWords } from './window-inbox.js';

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

const VIEW = {
  enabled: true,
  count: 2,
  items: [{
    id: 'i1', title: 'the school flyer', by_name: 'Sam', proposals: [
      { id: 'p1', kind: 'event', title: 'Spring concert', start: '2026-03-12T18:30:00-07:00', end: '2026-03-12T19:30:00-07:00', location: 'School hall', error: '' },
      { id: 'p2', kind: 'todo', title: 'Sign the permission slip', due: '2026-03-10', error: '' },
    ],
  }],
};

function mount(io) {
  const say = vi.fn();
  const onCount = vi.fn();
  const built = inboxSheet(io, { say, onCount });
  document.body.replaceChildren(...built.sections);
  built.start();
  return { built, say, onCount };
}

const press = (text) => [...document.querySelectorAll('button')].find((b) => b.textContent.trim() === text).click();
const rows = () => [...document.querySelectorAll('.hd-chores__item')];

let mounted = null;
afterEach(() => {
  mounted?.built.destroy();
  mounted = null;
  document.body.replaceChildren();
});

describe('the household inbox on a wall', () => {
  it('says what a proposal is, when and where', () => {
    const words = proposalWords(VIEW.items[0].proposals[0]);
    expect(words.startsWith('Calendar event · ')).toBe(true);
    expect(words).toContain('School hall');
    expect(proposalWords(VIEW.items[0].proposals[1])).toMatch(/^List item · due /);
    expect(proposalWords({ kind: 'meal', title: 'Chili' })).toBe('Meal');
  });

  it('lists what waits, and asks for a choice before a PIN', async () => {
    mounted = mount({ list: vi.fn().mockResolvedValue(VIEW), decide: vi.fn() });
    await flush();
    expect(rows().map((r) => r.getAttribute('aria-pressed'))).toEqual(['false', 'false']);
    expect(mounted.onCount).toHaveBeenCalledWith(2);
    press('Approve');
    expect(mounted.say).toHaveBeenCalledWith('Tap what to decide first');
    expect(document.querySelector('.hd-chores__pin')).toBeNull();
  });

  it('approves the chosen ones with one PIN, typed on the pad', async () => {
    const after = { enabled: true, count: 1, items: [{ ...VIEW.items[0], proposals: [VIEW.items[0].proposals[1]] }], by: 'Alex', done: 1, failed: [] };
    const io = { list: vi.fn().mockResolvedValue(VIEW), decide: vi.fn().mockResolvedValue(after) };
    mounted = mount(io);
    await flush();
    rows()[0].click();
    expect(rows()[0].getAttribute('aria-pressed')).toBe('true');
    press('Approve 1');
    expect(document.querySelector('.hd-chores__pin')).not.toBeNull();
    press('4');
    press('Approve');
    expect(mounted.say).toHaveBeenCalledWith('A PIN is at least four digits');
    expect(io.decide).not.toHaveBeenCalled();
    for (const key of ['8', '2', '6']) press(key);
    press('Approve');
    await flush();
    expect(io.decide).toHaveBeenCalledWith('approve', '4826', [{ item: 'i1', proposal: 'p1' }]);
    expect(rows()).toHaveLength(1);
    expect(mounted.say.mock.calls.at(-1)[0]).toContain('1 thing added by');
    expect(mounted.onCount).toHaveBeenLastCalledWith(1);
  });

  it('keeps the pad, emptied, after a wrong PIN, and declines everything chosen', async () => {
    const wrong = Object.assign(new Error("That PIN is not a grown-up's"), { code: 'pin_wrong', status: 403 });
    const io = {
      list: vi.fn().mockResolvedValue(VIEW),
      decide: vi.fn().mockRejectedValueOnce(wrong).mockResolvedValue({ enabled: true, count: 0, items: [], by: 'Alex', done: 2, failed: [] }),
    };
    mounted = mount(io);
    await flush();
    press('Choose all');
    press('Decline 2');
    for (const key of ['0', '0', '0', '0']) press(key);
    press('Decline');
    await flush();
    expect(mounted.say).toHaveBeenCalledWith("That PIN is not a grown-up's");
    expect(document.querySelector('.hd-chores__pin')).not.toBeNull();
    expect(document.querySelector('.hd-chores__pin-dots').textContent.trim()).toBe('');
    for (const key of ['4', '8', '2', '6']) press(key);
    press('Decline');
    await flush();
    expect(io.decide).toHaveBeenLastCalledWith('reject', '4826', [{ item: 'i1', proposal: 'p1' }, { item: 'i1', proposal: 'p2' }]);
    expect(document.body.textContent).toContain('Nothing is waiting');
  });

  it('says it is off where the house has not turned it on', async () => {
    mounted = mount({ list: vi.fn().mockResolvedValue({ enabled: false, count: 0, items: [] }), decide: vi.fn() });
    await flush();
    expect(document.body.textContent).toContain('Approving on wall screens is off');
    expect(mounted.onCount).toHaveBeenCalledWith(null);
  });
});
