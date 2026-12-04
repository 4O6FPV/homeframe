// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest';

import { qrSvg, wifiSheet } from './window-wifi.js';
import { hasWifiCard, setWifiCard } from '../core/wifi-card.js';

const flush = () => new Promise((r) => setTimeout(r, 0));

describe("the guests' Wi-Fi card", () => {
  it('is there only when hello says so (a Guest screen with the Wi-Fi set)', () => {
    setWifiCard({ profile: 'guest', wifi: true });
    expect(hasWifiCard()).toBe(true);
    setWifiCard({ profile: 'guest' });
    expect(hasWifiCard()).toBe(false);
    setWifiCard(undefined);
    expect(hasWifiCard()).toBe(false);
  });

  it('draws the code as SVG nodes: a white square and the dark modules', async () => {
    const svg = await qrSvg('WIFI:T:WPA;S:Guest;P:welcome-in;;');
    expect(svg.tagName.toLowerCase()).toBe('svg');
    expect(svg.getAttribute('viewBox')).toMatch(/^0 0 \d+ \d+$/);
    const [back, dark] = svg.children;
    expect(back.getAttribute('fill')).toBe('#fff');
    expect(dark.getAttribute('d').length).toBeGreaterThan(100);
  });

  it('shows the name, the password and the code when opened', async () => {
    const wifi = vi.fn(async () => ({ wifi: { ssid: 'Guest', password: 'welcome-in', security: 'WPA', qr: 'WIFI:T:WPA;S:Guest;P:welcome-in;;' } }));
    const sheet = wifiSheet({ live: { api: { wifi } } });
    sheet.start();
    for (let i = 0; i < 20 && !sheet.sections[0].querySelector('svg'); i += 1) await flush();
    const root = sheet.sections[0];
    expect(root.querySelector('.hd-wifi__name').textContent).toBe('Guest');
    expect(root.querySelector('.hd-wifi__password').textContent).toBe('welcome-in');
    expect(root.querySelector('svg.hd-wifi__code')).not.toBeNull();
  });

  it('says to ask the host when there is no card', async () => {
    const sheet = wifiSheet({ live: { api: { wifi: vi.fn(async () => { throw new Error('404'); }) } } });
    sheet.start();
    await flush();
    await flush();
    expect(sheet.sections[0].textContent).toContain('ask your host');
  });
});
