import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { createQueue, FIRST_ROWS, rowsInView } from './queue.js';

const controller = { move: vi.fn(), remove: vi.fn(), playIndex: vi.fn(), clearQueue: vi.fn() };
const items = (n, tag = 'q') => Array.from({ length: n }, (_, i) => ({ id: `${tag}${i}`, title: `Track ${i}`, artist: 'A', duration: 200 }));
const session = (list, index = 0) => ({ queue: { index, items: list, offset: 0, total: list.length } });
const rows = (queue) => [...queue.root.querySelectorAll('.hd-mm__queue > *')];

describe('music mode queue: a long window is built after the screen', () => {
  let queue;
  beforeEach(() => {
    vi.useFakeTimers();
    queue = createQueue({ controller });
  });
  afterEach(() => {
    queue.destroy();
    vi.useRealTimers();
  });

  it('builds a screenful at once and the rest later, in order', () => {
    queue.paint(session(items(120), 20));
    expect(rows(queue)).toHaveLength(FIRST_ROWS);
    expect(rows(queue)[0].dataset.id).toBe('q21');
    vi.runAllTimers();
    const all = rows(queue);
    expect(all).toHaveLength(99);
    expect(all.map((row) => row.dataset.id)).toEqual(items(120).slice(21).map((item) => item.id));
  });

  it('a short queue is whole at once', () => {
    queue.paint(session(items(6), 0));
    expect(rows(queue)).toHaveLength(5);
  });

  it('a newer paint drops what the older one still had to build', () => {
    queue.paint(session(items(120), 0));
    queue.paint(session(items(30, 'n'), 0));
    vi.runAllTimers();
    expect(rows(queue).map((row) => row.dataset.id)).toEqual(items(30, 'n').slice(1).map((item) => item.id));
  });

  it('flush builds the rest now', () => {
    queue.paint(session(items(80), 0));
    queue.flush();
    expect(rows(queue)).toHaveLength(79);
  });

  it('nothing is built after destroy', () => {
    queue.paint(session(items(80), 0));
    queue.destroy();
    vi.runAllTimers();
    expect(rows(queue)).toHaveLength(FIRST_ROWS);
  });
});

describe('music mode queue: what can be in view first, the rest as it is wanted', () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('builds as many rows as the glass can show at most, never more than a screenful', () => {
    expect(rowsInView({ height: 1080, scale: 1, zoom: 1.5 })).toBe(14);
    expect(rowsInView({ height: 480, scale: 1, zoom: 1 })).toBe(10);
    expect(rowsInView({ height: 0 })).toBe(FIRST_ROWS);
    vi.useFakeTimers();
    const queue = createQueue({ controller, firstRows: () => 5 });
    queue.paint(session(items(60), 0));
    expect(rows(queue)).toHaveLength(5);
    vi.runAllTimers();
    expect(rows(queue)).toHaveLength(59);
    queue.destroy();
  });

  /** A pane of `height` px over rows of 50 px, laid out the way a browser would. */
  function laidOut(queue, height) {
    const pane = document.createElement('div');
    pane.style.overflowY = 'auto';
    pane.append(queue.root);
    document.body.append(pane);
    vi.spyOn(pane, 'getBoundingClientRect').mockImplementation(() => ({ top: 0, bottom: height, height, width: 400 }));
    const list = queue.root.querySelector('.hd-mm__queue');
    vi.spyOn(list, 'lastElementChild', 'get').mockImplementation(() => {
      const last = list.children[list.children.length - 1];
      if (last) last.getBoundingClientRect = () => ({ top: (list.children.length - 1) * 50 - pane.scrollTop, bottom: list.children.length * 50 - pane.scrollTop, height: 50 });
      return last;
    });
    return pane;
  }

  it('fit() fills the pane it is laid out in, plus a row, and builds nothing past it', () => {
    vi.useFakeTimers();
    const queue = createQueue({ controller, firstRows: () => 3 });
    queue.paint(session(items(60), 0));
    laidOut(queue, 400);
    queue.fit();
    // 400 px of 50 px rows: 8 in view, one more for the first scroll.
    expect(rows(queue)).toHaveLength(9);
    queue.fit();
    expect(rows(queue)).toHaveLength(9);
    queue.destroy();
  });

  it('a scroll toward the end of what is built builds the next rows at once', () => {
    vi.useFakeTimers();
    const queue = createQueue({ controller, firstRows: () => 9 });
    queue.paint(session(items(60), 0));
    const pane = laidOut(queue, 400);
    queue.fit();
    const before = rows(queue).length;
    pane.scrollTop = 200;
    pane.dispatchEvent(new Event('scroll'));
    expect(rows(queue).length).toBeGreaterThan(before);
    // In order, nothing in view replaced.
    expect(rows(queue).map((row) => row.dataset.id)).toEqual(items(60).slice(1, 1 + rows(queue).length).map((item) => item.id));
    queue.destroy();
  });
});
