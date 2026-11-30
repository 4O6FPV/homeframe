import { afterEach, describe, expect, it } from 'vitest';
import { basePath, withBase, wsUrl } from './base';

function setBase(value: string | null): void {
  document.head.querySelector('meta[name="hf-base"]')?.remove();
  if (value === null) return;
  const meta = document.createElement('meta');
  meta.name = 'hf-base';
  meta.content = value;
  document.head.append(meta);
}

describe('withBase', () => {
  afterEach(() => setBase(null));

  it('leaves paths alone when the admin is opened directly', () => {
    expect(basePath()).toBe('');
    expect(withBase('/api/status')).toBe('/api/status');
  });

  it('puts every rooted path under the ingress prefix', () => {
    setBase('/api/hassio_ingress/abc123XYZ');
    expect(withBase('/api/status')).toBe('/api/hassio_ingress/abc123XYZ/api/status');
    expect(withBase('/dashboards/kitchen?phase=day')).toBe('/api/hassio_ingress/abc123XYZ/dashboards/kitchen?phase=day');
    expect(wsUrl('/ws/admin')).toBe(`ws://${window.location.host}/api/hassio_ingress/abc123XYZ/ws/admin`);
  });

  it('never prefixes twice, nor anything that is not a server path', () => {
    setBase('/api/hassio_ingress/abc123XYZ');
    expect(withBase('/api/hassio_ingress/abc123XYZ/api/x')).toBe('/api/hassio_ingress/abc123XYZ/api/x');
    for (const other of ['blob:http://x/1', 'data:image/png;base64,AA', 'https://example.com/a', '//cdn/x', 'rel/x']) {
      expect(withBase(other)).toBe(other);
    }
    expect(withBase(undefined)).toBeUndefined();
  });
});
