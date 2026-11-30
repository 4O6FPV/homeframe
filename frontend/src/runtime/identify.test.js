import { afterEach, describe, expect, it, vi } from 'vitest';

import { showIdentify } from './identify.js';

describe('identify', () => {
  afterEach(() => { vi.useRealTimers(); document.body.replaceChildren(); });

  it('shows the screen and its room over everything, then goes', () => {
    vi.useFakeTimers();
    const wake = vi.fn();
    const card = showIdentify({ name: 'Hall screen', room: 'Hall', seconds: 5 }, { wake });
    expect(wake).toHaveBeenCalled();
    expect(card.textContent).toBe('Hall screenHall');
    expect(document.querySelectorAll('.hd-identify')).toHaveLength(1);
    vi.advanceTimersByTime(4000);
    showIdentify({ name: 'Hall screen', room: 'Hall', seconds: 5 });
    expect(document.querySelectorAll('.hd-identify')).toHaveLength(1);
    vi.advanceTimersByTime(4999);
    expect(document.querySelector('.hd-identify')).not.toBeNull();
    vi.advanceTimersByTime(1);
    expect(document.querySelector('.hd-identify')).toBeNull();
  });

  it('writes the name as text, never markup', () => {
    const card = showIdentify({ name: '<img src=x onerror=alert(1)>' });
    expect(card.querySelector('img')).toBeNull();
  });
});
