import { afterEach, describe, expect, it, vi } from 'vitest';

import { getNotes, onNotes, setNotes } from './notes.js';

afterEach(() => setNotes([]));

describe('notes', () => {
  it('tells listeners and drops a note past its expiry on read', () => {
    const heard = vi.fn();
    const stop = onNotes(heard);
    setNotes([
      { id: 'a', text: 'Pick up milk', expires: null },
      { id: 'b', text: 'Old', expires: 1000 },
    ]);
    expect(heard).toHaveBeenCalledWith([{ id: 'a', text: 'Pick up milk', expires: null }]);
    expect(getNotes().map((note) => note.id)).toEqual(['a']);
    stop();
  });

  it('treats anything but a list as no notes', () => {
    setNotes(null);
    expect(getNotes()).toEqual([]);
  });
});
