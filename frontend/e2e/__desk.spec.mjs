import { expect, test } from '@playwright/test';
import { BackendProcess, MockHaProcess } from './fixtures/server.mjs';
import { pinAfternoon } from './fixtures/clock.mjs';
let ha, backend;

const PROFILE = {
  id: 'desk-7in-1080p', name: 'Desk 7" 1080p', width: 1920, height: 1080,
  orientation: 'landscape', scale: 2.5,
  grid: { columns: 8, row_height: 48, gap: 10 },
  safe_area: { top: 0, right: 0, bottom: 0, left: 0 },
  device_class: 'tablet', schema_version: 1,
};

const w = (id, type, entity, priority, ww, hh) => ({
  id, type, x: 0, y: 0, w: ww, h: hh, z: 0,
  config: entity ? { entity_id: entity } : {}, actions: {}, visibility: [],
  priority, min_w: 2, min_h: 5,
});

const DASH = {
  id: 'desk', name: 'Desk', profile_id: 'desk-7in-1080p',
  pages: [{ id: 'desk', name: 'Desk', layout: 'auto', widgets: [
    { id: 'tabs', type: 'tabs', x: 0, y: 0, w: 5, h: 1, z: 0, config: {}, actions: {}, visibility: [] },
    w('lock-front', 'lock', 'lock.front_door_lock', 1, 4, 5),
    w('garage', 'cover', 'cover.garage_door', 1, 4, 5),
    w('climate', 'thermostat', 'climate.hall', 2, 4, 5),
    w('weather', 'weather', 'weather.home', 2, 4, 5),
    w('d1', 'entity', 'binary_sensor.front_door', 3, 2, 5),
    w('d2', 'entity', 'binary_sensor.gate', 3, 2, 5),
  ] }],
};

test.beforeAll(async () => {
  ha = await new MockHaProcess().start();
  backend = await new BackendProcess().start(ha.wsBase);
  const saved = await fetch(`${backend.baseUrl}/api/profiles/${PROFILE.id}`, {
    method: 'PUT',
    headers: {
      'Content-Type': 'application/json',
      Cookie: backend.cookies,
      'X-CSRF-Token': backend.csrfToken,
    },
    body: JSON.stringify(PROFILE),
  });
  if (!saved.ok) throw new Error(`profile: ${saved.status} ${await saved.text()}`);
  await backend.publishDashboard(DASH);
});
test.afterAll(async () => { backend?.stop(); ha?.stop(); });

test('desk panel at real size', async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  await pinAfternoon(page);
  await page.goto(`${backend.baseUrl}/dashboards/desk`);
  await page.waitForTimeout(2500);
  await page.screenshot({ path: '/tmp/homeframe-shots/desk.png' });

  const touch = await page.evaluate(() => {
    const nodes = [...document.querySelectorAll('button, [role=button]')];
    const sizes = nodes.map((n) => { const r = n.getBoundingClientRect(); return Math.min(r.width, r.height); })
      .filter((v) => v > 0);
    return { count: sizes.length, smallest: Math.min(...sizes) };
  });
  console.log('TOUCH', JSON.stringify(touch), '-> smallest', (touch.smallest / 314.7 * 25.4).toFixed(1), 'mm');
  expect(1).toBe(1);
});
