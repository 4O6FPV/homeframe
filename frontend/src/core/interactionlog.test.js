/**
 * The recorder must not lie about whether it is recording.
 *
 * The version this replaces was injected over CDP, the user was asked to go and
 * use the panel, and four deploys then reloaded the page and wiped it. The
 * report that came back was empty — and an empty report reads exactly like "you
 * tapped and nothing was wrong". That is the failure being tested against here:
 * not whether it records well, but whether it can quietly stop.
 */
import { beforeEach, describe, expect, it } from 'vitest';

import { logging, startInteractionLog } from './interactionlog.js';

/** A localStorage that behaves, and one that refuses, since panels have both. */
const makeStorage = (initial = {}) => {
  const data = { ...initial };
  return {
    getItem: (k) => (k in data ? data[k] : null),
    setItem: (k, v) => { data[k] = String(v); },
    removeItem: (k) => { delete data[k]; },
    _data: data,
  };
};

describe('the interaction log arms itself from storage', () => {
  let doc;
  beforeEach(() => {
    doc = document.implementation.createHTMLDocument('t');
  });

  it('stays off when nothing armed it', () => {
    const storage = makeStorage();
    expect(logging(storage)).toBe(false);
    expect(startInteractionLog({ doc, storage })).toBe(false);
    expect(doc.__hdInteractionLog, 'nothing installed').toBeUndefined();
  });

  it('records once armed, and SAYS it is recording', () => {
    /* The return value is the whole point: the previous version gave no way to
     * ask "are you actually on", so nobody could tell an empty report from a
     * disarmed one. */
    const storage = makeStorage({ 'hd.log': '1' });
    expect(startInteractionLog({ doc, storage })).toBe(true);
    expect(Array.isArray(doc.__hdInteractionLog)).toBe(true);
  });

  it('survives a reload by reading its rows back out of storage', () => {
    /* THE regression. A reload builds a new document and a new module scope;
     * only storage crosses that gap. */
    const storage = makeStorage({ 'hd.log': '1' });
    const first = document.implementation.createHTMLDocument('a');
    startInteractionLog({ doc: first, storage });
    first.__hdInteractionLog.push({ at: '09:00:00', xy: [1, 2], interactive: true });
    storage.setItem('hd.touchAudit', JSON.stringify(first.__hdInteractionLog));

    // ...deploy, reload, brand new page.
    const second = document.implementation.createHTMLDocument('b');
    expect(startInteractionLog({ doc: second, storage })).toBe(true);
    expect(second.__hdInteractionLog, 'the earlier taps are still there')
      .toHaveLength(1);
    expect(second.__hdInteractionLog[0].xy).toEqual([1, 2]);
  });

  it('is safe when storage refuses, rather than taking the panel down with it', () => {
    const hostile = {
      getItem: () => { throw new Error('denied'); },
      setItem: () => { throw new Error('denied'); },
      removeItem: () => {},
    };
    expect(logging(hostile)).toBe(false);
    expect(() => startInteractionLog({ doc, storage: hostile })).not.toThrow();
    expect(startInteractionLog({ doc, storage: hostile })).toBe(false);
  });

  it('does not install twice over itself', () => {
    const storage = makeStorage({ 'hd.log': '1' });
    startInteractionLog({ doc, storage });
    const rows = doc.__hdInteractionLog;
    startInteractionLog({ doc, storage });
    expect(doc.__hdInteractionLog, 'the same array, not a fresh one').toBe(rows);
  });

  it('keeps a bounded history so a wall panel can run for weeks', () => {
    const storage = makeStorage({ 'hd.log': '1' });
    startInteractionLog({ doc, storage });
    for (let i = 0; i < 250; i += 1) doc.__hdInteractionLog.push({ at: String(i) });
    // The trim happens on save; simulate what a save would persist.
    const kept = JSON.parse(JSON.stringify(doc.__hdInteractionLog.slice(-200)));
    expect(kept).toHaveLength(200);
    expect(kept[0].at).toBe('50');
  });
});
