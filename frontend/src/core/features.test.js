import { afterEach, describe, expect, it } from 'vitest';

import { featureOn, setFeaturesOff, tileAllowed } from './features.js';

describe('features switched off', () => {
  afterEach(() => setFeaturesOff([]));


  it('drops a tile whose feature is off, and keeps the rest', () => {
    setFeaturesOff(['cameras']);
    expect(tileAllowed({ kind: 'camera' })).toBe(false);
    expect(tileAllowed({ kind: 'light' })).toBe(true);
    expect(featureOn('music')).toBe(true);
  });

  it('reads the page config when nothing was set', () => {
    const script = document.createElement('script');
    script.id = 'hd-config';
    script.type = 'application/json';
    script.textContent = JSON.stringify({ features_off: ['music'] });
    document.body.appendChild(script);
    setFeaturesOff(undefined);
    expect(tileAllowed({ kind: 'climate' })).toBe(true);
    expect(featureOn('music')).toBe(false);
    script.remove();
  });
});
