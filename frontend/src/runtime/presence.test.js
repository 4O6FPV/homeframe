import { describe, expect, it } from 'vitest';

import { createPresence, freeSpot, LIGHT_ORDER } from './presence.js';
import { createVoiceIndicator } from './voice-indicator.js';

const rect = (left, top, width, height) => ({ left, top, width, height, right: left + width, bottom: top + height });
const clear = (box, rects) => rects.every((r) => box.right <= r.left || r.right <= box.left || box.bottom <= r.top || r.bottom <= box.top);

describe('the spot', () => {
  // The bedside tablet, landscape (1006 x 601 CSS px): the glance down the left,
  // the header chips top right, the tiles along the bottom.
  const glance = rect(30, 30, 420, 410);
  const header = rect(550, 30, 430, 64);
  const tiles = rect(30, 468, 946, 110);

  it('sits beside the clock, below the header and above the tiles', () => {
    const box = freeSpot(1006, 601, [glance, header, tiles], 400, 60);
    expect(box).not.toBeNull();
    expect(clear(box, [glance, header, tiles])).toBe(true);
    expect(box.left).toBeGreaterThan(glance.right);
    expect(box.top).toBeGreaterThan(header.bottom);
    expect(box.bottom).toBeLessThan(tiles.top);
  });

  it('upright, it goes across the middle between the glance and the tiles', () => {
    const g = rect(30, 30, 540, 520);          // 601 x 1006: the glance fills the width
    const t = rect(30, 820, 540, 160);
    const box = freeSpot(601, 1006, [g, t, rect(420, 30, 160, 60)], 400, 60);
    expect(box).not.toBeNull();
    expect(clear(box, [g, t])).toBe(true);
    expect(box.top).toBeGreaterThan(g.bottom);
  });

  it('with a sheet open, it goes under the sheet, or over it when there is no room below', () => {
    const low = rect(170, 60, 666, 400);
    const under = freeSpot(1006, 601, [low], 400, 50);
    expect(under.top).toBeGreaterThan(low.bottom);
    const high = rect(170, 140, 666, 420);
    const over = freeSpot(1006, 601, [high], 400, 50);
    expect(over.bottom).toBeLessThan(high.top);
  });

  it('finds nothing on a full screen', () => {
    expect(freeSpot(400, 300, [rect(0, 0, 400, 300)], 300, 60)).toBeNull();
  });
});

describe('the edge light', () => {
  it('shows the most important state, and goes when everything is idle', () => {
    const p = createPresence({ host: document.body });
    p.setLight('voice', 'listening');
    expect(p.light.dataset.state).toBe('listening');
    p.setLight('intercom', 'ringing');
    expect(p.light.dataset.state).toBe('ringing');
    p.setLight('intercom', 'idle');
    expect(p.light.dataset.state).toBe('listening');
    p.setLight('voice', 'idle');
    expect(p.light.dataset.state).toBe('idle');
    p.destroy();
  });

  it('shows the doorbell over a call, and under a call that rings', () => {
    const p = createPresence({ host: document.body });
    p.setLight('voice', 'replying');
    p.setLight('intercom', 'door');
    expect(p.light.dataset.state).toBe('door');
    expect(LIGHT_ORDER.indexOf('door')).toBeLessThan(LIGHT_ORDER.indexOf('call'));
    expect(LIGHT_ORDER.indexOf('ringing')).toBeLessThan(LIGHT_ORDER.indexOf('door'));
    p.destroy();
  });

  it('follows the voice satellite, and the pill lives in the spot', () => {
    const p = createPresence({ host: document.body });
    const v = createVoiceIndicator({ host: document.body, presence: p });
    v.show({ state: 'listening' });
    expect(p.light.dataset.state).toBe('listening');
    expect(p.spot.hidden).toBe(false);
    expect(p.spot.contains(v.root)).toBe(true);
    v.show({ state: 'idle' });
    expect(p.light.dataset.state).toBe('idle');
    expect(p.spot.hidden).toBe(true);
    v.destroy();
    p.destroy();
  });
});
