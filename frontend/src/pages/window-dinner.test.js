import { describe, expect, it, vi } from 'vitest';

import { callDinner } from './window-dinner.js';

const face = (dinnerReady) => ({ live: { api: { dinnerReady } }, closeSheet: vi.fn(), showNote: vi.fn() });

describe("Dinner's ready", () => {
  it('closes the menu and says who heard', async () => {
    const w = face(vi.fn(async () => ({ ok: true, said: 'Told Sam and Jamie.' })));
    await callDinner(w);
    expect(w.closeSheet).toHaveBeenCalled();
    expect(w.live.api.dinnerReady).toHaveBeenCalledTimes(1);
    expect(w.showNote).toHaveBeenCalledWith('Told Sam and Jamie.', 'info');
  });

  it('says why not when nobody was told', async () => {
    const w = face(vi.fn(async () => ({ ok: false, said: "There's nobody else home to tell." })));
    await callDinner(w);
    expect(w.showNote).toHaveBeenCalledWith("There's nobody else home to tell.", 'warning');
  });

  it('says it did not go through when the server refused', async () => {
    const w = face(vi.fn(async () => { throw new Error('offline'); }));
    await callDinner(w);
    expect(w.showNote).toHaveBeenCalledWith('offline', 'warning');
  });
});
