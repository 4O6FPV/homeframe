/* Album art on the real Media tab: how many covers, how many actually loaded,
 * and whether pressing one can do anything. Needs live Music Assistant, so it
 * runs against a panel rather than the e2e mock. */
import { chromium } from 'playwright';

const browser = await chromium.connectOverCDP(`http://127.0.0.1:${process.argv[2] ?? '9223'}`);
const page = browser.contexts()[0].pages().find((p) => p.url().includes('/dashboards/'))
  ?? browser.contexts()[0].pages()[0];

await page.mouse.click(5, 5);                       // wake, not measure
await page.waitForTimeout(1200);
const tab = page.locator('.hd-tabs__tab[data-page-id="media"]');
if (await tab.count()) { await tab.click(); await page.waitForTimeout(3500); }

const report = await page.evaluate(() => {
  const imgs = [...document.querySelectorAll('img')].filter((i) =>
    /art|cover|album|thumb/i.test(i.className + ' ' + (i.src || '')));
  const tappable = (n) => {
    for (let up = n; up; up = up.parentElement) {
      if (up.tagName === 'BUTTON' || up.tagName === 'A') return up.tagName;
      if (up.getAttribute?.('role') === 'button') return 'role=button';
      if (up.onclick) return 'onclick';
    }
    return null;
  };
  return {
    total: imgs.length,
    loaded: imgs.filter((i) => i.complete && i.naturalWidth > 0).length,
    broken: imgs.filter((i) => i.complete && i.naturalWidth === 0).length,
    pending: imgs.filter((i) => !i.complete).length,
    lazy: imgs.filter((i) => i.loading === 'lazy').length,
    offscreen: imgs.filter((i) => {
      const b = i.getBoundingClientRect();
      return b.bottom < 0 || b.top > innerHeight;
    }).length,
    notTappable: imgs.filter((i) => !tappable(i)).length,
    sampleClasses: [...new Set(imgs.map((i) => i.className))].slice(0, 6),
    sampleBroken: imgs.filter((i) => i.complete && i.naturalWidth === 0)
      .slice(0, 4).map((i) => (i.currentSrc || i.src || '').slice(0, 90)),
  };
});
console.log(JSON.stringify(report, null, 1));
await browser.close();
