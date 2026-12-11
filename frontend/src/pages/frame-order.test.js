import { describe, expect, it } from 'vitest';
import { Round, partnerFor, shuffled } from './frame-order.js';

const list = (...ids) => ids.map((id) => ({ id }));
// A fixed sequence for "random", so each order is known.
const seq = (...values) => { let i = 0; return () => values[i++ % values.length]; };

describe('a round of photos (#55: shuffle or order)', () => {
  it('shows every photo once a round, in the album order when asked', () => {
    const round = new Round({ order: 'album' });
    round.load(list('a', 'b', 'c'));
    const shown = [];
    for (let i = 0; i < 6; i += 1) {
      const [next] = round.upcoming();
      shown.push(next.id);
      round.mark(next);
    }
    expect(shown).toEqual(['a', 'b', 'c', 'a', 'b', 'c']);
  });

  it('shuffles every round afresh, never opening with the photo just shown', () => {
    const round = new Round({ order: 'shuffle', random: seq(0.1, 0.9, 0.5, 0.3) });
    round.load(list('a', 'b', 'c', 'd'));
    const first = [];
    for (let i = 0; i < 4; i += 1) { const [n] = round.upcoming(); first.push(n.id); round.mark(n); }
    expect([...first].sort()).toEqual(['a', 'b', 'c', 'd']);
    const [opening] = round.upcoming();
    expect(opening.id).not.toBe(first.at(-1));
  });

  it('counts the second of a pair as shown, and keeps what was shown across a new list', () => {
    const round = new Round({ order: 'album' });
    round.load(list('a', 'b', 'c'));
    round.mark(...round.upcoming().slice(0, 2));
    round.load(list('a', 'b', 'c', 'd'));
    expect(round.upcoming().map((p) => p.id)).toEqual(['c', 'd']);
  });

  it('shuffled keeps every item', () => {
    expect(shuffled(list('a', 'b', 'c'), seq(0.5)).map((p) => p.id).sort()).toEqual(['a', 'b', 'c']);
  });
});

describe('two portraits side by side (#55)', () => {
  const aspect = (entry) => Promise.resolve(entry.aspect);
  const p = (id, a) => ({ id, aspect: a });
  it('pairs a portrait with the next portrait on a wide screen', async () => {
    const rest = [p('l', 1.5), p('q', 0.66)];
    expect(await partnerFor(p('a', 0.75), rest, 16 / 9, aspect)).toEqual(p('q', 0.66));
  });
  it('never on a portrait screen, never for a landscape photo, never with no portrait near', async () => {
    expect(await partnerFor(p('a', 0.75), [p('q', 0.66)], 9 / 16, aspect)).toBeNull();
    // A child's drawing is shown whole (#240): never one of a pair.
    expect(await partnerFor({ ...p('a', 0.75), drawing: { by: 'Mia' } }, [p('q', 0.66)], 16 / 9, aspect)).toBeNull();
    expect(await partnerFor(p('a', 0.75), [{ ...p('q', 0.66), drawing: { by: 'Mia' } }], 16 / 9, aspect)).toBeNull();
    expect(await partnerFor(p('a', 1.5), [p('q', 0.66)], 16 / 9, aspect)).toBeNull();
    const far = [...Array(6)].map((_, i) => p(`l${i}`, 1.5)).concat(p('q', 0.66));
    expect(await partnerFor(p('a', 0.75), far, 16 / 9, aspect)).toBeNull();
  });
});

describe('date order and clips (#83)', () => {
  it('walks the server’s order by date, never shuffling it', () => {
    for (const order of ['newest', 'oldest']) {
      const round = new Round({ order, random: seq(0.9, 0.1) });
      round.load(list('new', 'mid', 'old'));
      const shown = [];
      for (let i = 0; i < 3; i += 1) { const [n] = round.upcoming(); shown.push(n.id); round.mark(n); }
      expect(shown).toEqual(['new', 'mid', 'old']);
    }
  });

  it('never pairs a clip with a portrait', async () => {
    const aspectOf = async () => 0.75;
    const clip = { id: 'v_a', video: '/v/a' };
    expect(await partnerFor(clip, list('p1'), 16 / 9, aspectOf)).toBeNull();
    const [p1] = list('p1');
    expect(await partnerFor(p1, [{ id: 'v_b', video: '/v/b' }, { id: 'p2' }], 16 / 9, aspectOf)).toEqual({ id: 'p2' });
  });
});

describe('a round in the server\'s order (#122)', () => {
  const list = ['a', 'b', 'c'].map((id) => ({ id }));

  it('does not shuffle once told the order is the server\'s to keep', () => {
    const round = new Round({ order: 'shuffle', random: () => 0 });
    round.setShuffle(false);
    round.load(list);
    expect(round.upcoming().map((photo) => photo.id)).toEqual(['a', 'b', 'c']);
    round.mark(list[0]);
    // A new list from the server: what was shown stays shown, the rest in its order.
    round.load([{ id: 'c' }, { id: 'a' }, { id: 'b' }]);
    expect(round.upcoming().map((photo) => photo.id)).toEqual(['c', 'b']);
  });

  it('knows when every photo has had its turn', () => {
    const round = new Round({ order: 'album' });
    expect(round.done()).toBe(false);
    round.load(list);
    round.mark(list[0], list[1]);
    expect(round.done()).toBe(false);
    round.mark(list[2]);
    expect(round.done()).toBe(true);
    round.upcoming();
    expect(round.done()).toBe(false);
  });
});
