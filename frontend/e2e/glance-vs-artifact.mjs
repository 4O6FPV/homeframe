/* The Doors strip on glass against the artifact's, item by item. */
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { chromium } from '@playwright/test';

import { openTab, putOnDevice } from './proto-device.mjs';

const b = await chromium.launch();
const p = await b.newPage({ viewport: { width: 873, height: 491 } });
await p.goto(pathToFileURL(resolve(import.meta.dirname, '../../docs/north-star/v2-prototype.html')).href,
  { waitUntil: 'load' });
await p.waitForTimeout(2000);
await putOnDevice(p, 'Desk', 'day');
await openTab(p, 'Office');

console.log('ARTIFACT', await p.evaluate(() => {
  const k = new DOMMatrixReadOnly(getComputedStyle(document.querySelector('.screen')).transform).a || 1;
  const d = (n) => Math.round(n / k);
  const tile = [...document.querySelectorAll('.tile')].find((t) => t.querySelector('.glanceitem'));
  if (!tile) return 'no glance tile';
  return {
    tile: `${d(tile.getBoundingClientRect().width)}x${d(tile.getBoundingClientRect().height)}`,
    itemPad: getComputedStyle(tile.querySelector('.glanceitem')).padding,
    itemGap: getComputedStyle(tile.querySelector('.glanceitem')).gap,
    items: [...tile.querySelectorAll('.glanceitem')].map((it) => ({
      w: d(it.getBoundingClientRect().width),
      ic: d(it.querySelector('.gic').getBoundingClientRect().width),
      tx: d(it.querySelector('.gtx').getBoundingClientRect().width),
      n: it.querySelector('.n').textContent,
      nFits: it.querySelector('.n').scrollWidth <= it.querySelector('.n').clientWidth + 1,
      s: it.querySelector('.s').textContent,
      sFits: it.querySelector('.s').scrollWidth <= it.querySelector('.s').clientWidth + 1,
    })),
  };
}));

const panel = await chromium.connectOverCDP('http://127.0.0.1:9225');
const live = panel.contexts().flatMap((c) => c.pages()).find((x) => x.url().includes('/dashboards/'));
await live.click('.hd-tabs__tab:has-text("Office")').catch(() => {});
await live.waitForTimeout(900);
console.log('PANEL', await live.evaluate(() => {
  const scale = Number(getComputedStyle(document.querySelector('.hd-canvas')).getPropertyValue('--hd-scale')) || 1;
  const d = (n) => Math.round(n / scale);
  const tile = document.querySelector('.hd-tile--glance');
  return {
    tile: `${d(tile.getBoundingClientRect().width)}x${d(tile.getBoundingClientRect().height)}`,
    itemPad: getComputedStyle(tile.querySelector('.hd-glance__item')).padding,
    itemGap: getComputedStyle(tile.querySelector('.hd-glance__item')).gap,
    items: [...tile.querySelectorAll('.hd-glance__item')].map((it) => ({
      w: d(it.getBoundingClientRect().width),
      ic: d(it.querySelector('.hd-glance__ic').getBoundingClientRect().width),
      tx: d(it.querySelector('.hd-glance__tx').getBoundingClientRect().width),
      n: it.querySelector('.hd-glance__n').textContent,
      nFits: it.querySelector('.hd-glance__n').scrollWidth <= it.querySelector('.hd-glance__n').clientWidth + 1,
      s: it.querySelector('.hd-glance__s').textContent,
      sFits: it.querySelector('.hd-glance__s').scrollWidth <= it.querySelector('.hd-glance__s').clientWidth + 1,
    })),
  };
}));
await b.close(); await panel.close();
