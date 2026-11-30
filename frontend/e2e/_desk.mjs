import { chromium } from '@playwright/test';
const b = await chromium.connectOverCDP('http://127.0.0.1:9225');
const pages = b.contexts().flatMap((c) => c.pages());
console.log('pages:', pages.map((p) => p.url()));
const p = pages.find((x) => x.url().includes('/dashboards/')) ?? pages[0];
p.on('pageerror', (e) => console.error('[pageerror]', e.stack ?? String(e)));
console.log(JSON.stringify(await p.evaluate(() => ({
  url: location.href,
  saver: document.querySelector('.hd-screensaver')?.className ?? null,
  idleClass: document.documentElement.className,
  tiles: document.querySelectorAll('.hd-tile').length,
  canvasVis: document.querySelector('.hd-canvas')
    ? getComputedStyle(document.querySelector('.hd-canvas')).visibility : 'no canvas',
  bodyBg: getComputedStyle(document.body).backgroundColor,
  rootChildren: [...(document.querySelector('.hd-root')?.children ?? [])].map((n) => n.className),
  bodyText: document.body.innerText.slice(0, 200),
})), null, 1));
await p.screenshot({ path: process.argv[2] });
await b.close();
