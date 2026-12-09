import { afterEach, describe, expect, it } from 'vitest';
import { can, capability, setCapabilities } from './capabilities.js';

afterEach(() => setCapabilities(null));

describe('named capabilities', () => {
  it('allows nothing before the server has said', () => {
    expect(can('onscreen_video')).toBe(false);
    expect(capability('max_live_streams', 2)).toBe(2);
  });

  it('answers from the hello table', () => {
    setCapabilities({ tier: 'max', onscreen_video: true, camera_full_stream: true, max_live_streams: 12 });
    expect(can('onscreen_video')).toBe(true);
    expect(capability('max_live_streams')).toBe(12);
  });

  it('is on only for true, never for a truthy value', () => {
    setCapabilities({ onscreen_video: 'yes' });
    expect(can('onscreen_video')).toBe(false);
  });

  it('forgets the last table when a new hello says less', () => {
    setCapabilities({ onscreen_video: true });
    setCapabilities({ tier: 'high' });
    expect(can('onscreen_video')).toBe(false);
  });
});
