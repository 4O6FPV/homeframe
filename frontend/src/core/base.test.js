import { afterEach, describe, expect, it } from 'vitest';
import { basePath, withBase, wsUrl } from './base.js';

function setBase(value) {
  document.head.querySelector('meta[name="hf-base"]')?.remove();
  if (value === null) return;
  const meta = document.createElement('meta');
  meta.name = 'hf-base';
  meta.content = value;
  document.head.append(meta);
}

describe('withBase (runtime)', () => {
  afterEach(() => setBase(null));

  it('is a no-op on a screen, which opens the server directly', () => {
    expect(basePath()).toBe('');
    expect(withBase('/api/alerts/live')).toBe('/api/alerts/live');
  });

  it('puts server paths under the ingress prefix in an admin preview', () => {
    setBase('/api/hassio_ingress/abc123XYZ');
    expect(withBase('/api/wallpapers/img/u/1?size=hd')).toBe('/api/hassio_ingress/abc123XYZ/api/wallpapers/img/u/1?size=hd');
    expect(withBase('/api/hassio_ingress/abc123XYZ/x')).toBe('/api/hassio_ingress/abc123XYZ/x');
    expect(withBase('https://example.com/a')).toBe('https://example.com/a');
    expect(withBase(null)).toBe(null);
    expect(wsUrl('/ws/panel?x=1')).toBe(`ws://${window.location.host}/api/hassio_ingress/abc123XYZ/ws/panel?x=1`);
  });
});
