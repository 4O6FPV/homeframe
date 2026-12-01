import { describe, expect, it } from 'vitest';

import { crc32, zipStored } from './zip';

describe('zipStored', () => {
  it('computes the standard CRC-32', () => {
    expect(crc32(new TextEncoder().encode('123456789'))).toBe(0xcbf43926);
  });

  it('writes local headers, a central directory and the end record', () => {
    const bytes = zipStored([
      { name: 'kitchen/gallery.json', data: '{"id":"kitchen"}\n' },
      { name: 'kitchen/kitchen.homeframe', data: '{}\n' },
    ]);
    const view = new DataView(bytes.buffer);
    expect(view.getUint32(0, true)).toBe(0x04034b50);
    const end = bytes.length - 22;
    expect(view.getUint32(end, true)).toBe(0x06054b50);
    expect(view.getUint16(end + 10, true)).toBe(2);
    const centralAt = view.getUint32(end + 16, true);
    expect(view.getUint32(centralAt, true)).toBe(0x02014b50);
    const text = new TextDecoder().decode(bytes);
    expect(text).toContain('kitchen/gallery.json');
    expect(text).toContain('{"id":"kitchen"}');
  });

  it('makes the same bytes for the same files', () => {
    const files = [{ name: 'a.txt', data: 'a' }];
    expect(zipStored(files)).toEqual(zipStored(files));
  });
});
