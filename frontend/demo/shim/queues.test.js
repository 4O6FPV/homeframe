import { describe, expect, it, vi } from 'vitest';
import { createQueues } from './queues.js';

const TRACKS = [['One', 'A', 'x'], ['Two', 'B', 'x'], ['Three', 'C', 'y'], ['Four', 'D', 'y']];
const DEN = 'media_player.den_speaker';

function make(state = { state: 'playing', attributes: { media_title: 'Two' } }) {
  const push = vi.fn();
  const states = { [DEN]: state };
  return { push, states, queues: createQueues({ tracks: TRACKS, stateOf: (e) => states[e], push }) };
}

describe("the demo speakers' queues (#241)", () => {
  it('lists the songs after the one playing, and nothing for a speaker that is off', () => {
    const { queues } = make();
    const said = queues.read(DEN, 2);
    expect(said).toMatchObject({ available: true, queue_id: 'demo-den_speaker', current: { title: 'Two' } });
    expect(said.items.map((i) => i.title)).toEqual(['Three', 'Four']);
    expect(queues.read('media_player.nobody').available).toBe(false);
    const off = make({ state: 'off', attributes: {} });
    expect(off.queues.read(DEN).items).toEqual([]);
  });

  it('puts an added song at the end and a play-next song first, and nudges the screens', () => {
    const { queues, push } = make();
    queues.edit(DEN, 'add', 'library://track/9');
    queues.edit(DEN, 'next', 'library://track/8');
    const titles = queues.read(DEN, 10).items.map((i) => i.title);
    expect(titles).toHaveLength(7);
    expect(push).toHaveBeenCalledTimes(2);
    expect(push).toHaveBeenCalledWith({ type: 'up_next', queue_id: 'demo-den_speaker' });
  });

  it('starts a new list when the track changes', () => {
    const { queues, states } = make();
    queues.edit(DEN, 'add', 'u');
    states[DEN].attributes.media_title = 'Three';
    expect(queues.read(DEN, 10).items.map((i) => i.title).slice(0, 2)).toEqual(['Four', 'One']);
  });
});
