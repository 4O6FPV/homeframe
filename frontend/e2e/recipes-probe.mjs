/**
 * The Recipes tab on glass.
 *
 * The tab was a cross-origin iframe, so the panel's own on-screen keyboard
 * could not reach the search box and typing silently did nothing. That is why
 * this probe types rather than merely looking: a page that renders and cannot
 * be typed into is exactly the failure that shipped last time.
 *
 *   node e2e/recipes-probe.mjs 9223 /tmp/recipes.png
 */
import { chromium } from '@playwright/test';

const port = Number(process.argv[2] ?? 9223);
const shotPath = process.argv[3] ?? '/tmp/recipes.png';

const browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
const page = browser.contexts().flatMap((c) => c.pages())
  .find((p) => p.url().includes('/dashboards/'));
if (!page) { console.error('no dashboard page on that endpoint'); process.exit(1); }
page.on('pageerror', (e) => console.error('[pageerror]', e.stack ?? String(e)));
page.on('console', (m) => { if (m.type() === 'error') console.error('[console]', m.text()); });

// The panel may be idle; a touch wakes it before anything is measured.
await page.mouse.click(400, 300);
await page.waitForTimeout(1200);

console.log('tabs:', await page.evaluate(() =>
  [...document.querySelectorAll('.hd-tabs__tab')].map((t) => t.textContent.trim())));

await page.evaluate(() => {
  const tab = [...document.querySelectorAll('.hd-tabs__tab')]
    .find((t) => /recipe/i.test(t.textContent));
  tab?.click();
});
await page.waitForTimeout(3000);

const drew = await page.evaluate(() => {
  const host = document.querySelector('.hd-recipeshost');
  const cards = [...document.querySelectorAll('.hd-recipecard')];
  const art = cards[0]?.querySelector('.hd-recipecard__art');
  const grid = document.querySelector('.hd-recipes__grid');
  return {
    iframeStillThere: !!document.querySelector('iframe'),
    host: !!host,
    ownPage: host?.dataset.ownPage,
    cards: cards.length,
    firstThree: cards.slice(0, 3).map((c) => ({
      name: c.querySelector('.hd-recipecard__name')?.textContent,
      meta: c.querySelector('.hd-recipecard__meta')?.textContent,
    })),
    artImage: art ? getComputedStyle(art).backgroundImage.slice(0, 64) : null,
    note: document.querySelector('.hd-search__note')?.textContent,
    fieldIsOurs: document.querySelector('.hd-search__field')?.tagName,
    keyboardButton: !!document.querySelector('.hd-search__keys'),
    grid: grid && (() => {
      const r = grid.getBoundingClientRect();
      return { bottom: Math.round(r.bottom), vh: innerHeight,
               scrolls: grid.scrollHeight > grid.clientHeight + 1,
               overflowY: getComputedStyle(grid).overflowY };
    })(),
  };
});
console.log('browse:', JSON.stringify(drew, null, 2));

// The keyboard, and typing through it — the whole point of owning the input.
await page.evaluate(() => document.querySelector('.hd-search__keys')?.click());
await page.waitForTimeout(800);
console.log('keyboard on screen:', await page.evaluate(() => {
  const kb = document.querySelector('.hd-kbd');
  if (!kb) return false;
  const r = kb.getBoundingClientRect();
  return { class: kb.className, w: Math.round(r.width), h: Math.round(r.height),
           keys: kb.querySelectorAll('button').length };
}));

// Press real keys on it, rather than setting .value — a keyboard whose buttons
// are wired to nothing would pass the lazier check.
const typed = await page.evaluate(async () => {
  const kb = document.querySelector('.hd-kbd');
  for (const letter of ['s', 'o', 'u', 'p']) {
    const key = [...(kb?.querySelectorAll('button') ?? [])]
      .find((b) => b.textContent.trim().toLowerCase() === letter);
    // pointerdown, not click: the keys are wired that way on purpose, so a
    // click would pass without proving anything a finger does.
    key?.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, cancelable: true }));
    await new Promise((r) => setTimeout(r, 60));
  }
  return document.querySelector('.hd-search__field')?.value;
});
console.log('typed on the keyboard ->', JSON.stringify(typed));
await page.waitForTimeout(2500);
console.log('results:', JSON.stringify(await page.evaluate(() =>
  [...document.querySelectorAll('.hd-recipecard__name')].map((n) => n.textContent))));

await page.evaluate(() => document.querySelector('.hd-recipecard')?.click());
await page.waitForTimeout(3000);
console.log('opened:', JSON.stringify(await page.evaluate(() => {
  const d = document.querySelector('.hd-recipe');
  if (!d || d.hidden) return { open: false };
  const steps = document.querySelector('.hd-recipe__steps');
  return {
    open: true,
    name: document.querySelector('.hd-recipe__name')?.textContent,
    meta: document.querySelector('.hd-recipe__meta')?.textContent,
    ingredients: document.querySelectorAll('.hd-recipe__ingredient').length,
    steps: document.querySelectorAll('.hd-recipe__step').length,
    method: steps && { overflowY: getComputedStyle(steps).overflowY,
                       scrollable: steps.scrollHeight > steps.clientHeight + 1 },
    // Nothing may hang off the glass. Scrollable regions are excluded: a
    // method longer than the card is the design, not an escape.
    escapes: [...document.querySelectorAll('.hd-recipe *')].filter((n) => {
      const r = n.getBoundingClientRect();
      if (!r.height) return false;
      for (let p = n.parentElement; p; p = p.parentElement) {
        if (/(auto|scroll)/.test(getComputedStyle(p).overflowY)) return false;
      }
      return r.bottom > innerHeight + 1 || r.right > innerWidth + 1;
    }).map((n) => n.className),
  };
})));

await page.screenshot({ path: shotPath });
await browser.close();
