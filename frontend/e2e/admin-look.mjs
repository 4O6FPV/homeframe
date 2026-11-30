/**
 * What the admin actually looks like, and where it is broken.
 *
 * Same discipline as the panel audits: measure the rendered boxes rather than read
 * the JSX. Logs in with the real session so every screen is the one an admin sees.
 */
import { chromium } from '@playwright/test';
import { mkdirSync } from 'node:fs';

const base = process.argv[2] ?? 'http://127.0.0.1:8080';
const password = process.argv[3];
const out = '/tmp/homeframe-shots/admin';
mkdirSync(out, { recursive: true });

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
const problems = [];
page.on('pageerror', (e) => problems.push(`pageerror: ${e.message}`));
page.on('console', (m) => {
  if (m.type() === 'error') problems.push(`console: ${m.text().slice(0, 160)}`);
});

await page.goto(`${base}/admin`, { waitUntil: 'networkidle' });
if (password) {
  await page.fill('input[type=password]', password);
  await page.click('button[type=submit]');
  await page.waitForTimeout(2500);
}

const tabs = await page.evaluate(() =>
  [...document.querySelectorAll('nav button, nav a, [role=tablist] button')]
    .map((b) => b.textContent.trim()).filter(Boolean),
);
console.log('nav:', tabs.join(' | ') || '(none found)');

const MEASURE = () => {
  const boxes = [...document.querySelectorAll('button, input, select, a, h1, h2, h3, table, .ui-card, [class*=card]')]
    .map((el) => {
      const r = el.getBoundingClientRect();
      const style = getComputedStyle(el);
      return {
        tag: el.tagName.toLowerCase(),
        cls: (el.className || '').toString().slice(0, 40),
        text: (el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 28),
        w: Math.round(r.width), h: Math.round(r.height),
        x: Math.round(r.x), y: Math.round(r.y),
        color: style.color, bg: style.backgroundColor, size: style.fontSize,
        visible: !!(el.offsetWidth || el.offsetHeight),
      };
    });
  return {
    boxes,
    scrollsX: document.documentElement.scrollWidth > window.innerWidth + 1,
    fonts: [...new Set(boxes.map((b) => b.size))].sort(),
    docH: document.documentElement.scrollHeight,
  };
};

const rgb = (v) => (v.match(/\d+/g) ?? [0, 0, 0]).slice(0, 3).map(Number);
const lum = ([r, g, b]) => {
  const f = (c) => (c / 255 <= 0.03928 ? c / 255 / 12.92 : (((c / 255) + 0.055) / 1.055) ** 2.4);
  return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
};
const contrast = (a, b) => {
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};

for (const tab of tabs.length ? tabs : ['(single view)']) {
  if (tabs.length) {
    await page.evaluate((label) => {
      [...document.querySelectorAll('nav button, nav a, [role=tablist] button')]
        .find((b) => b.textContent.trim() === label)?.click();
    }, tab);
    await page.waitForTimeout(1400);
  }
  const m = await page.evaluate(MEASURE);
  const slug = tab.toLowerCase().replace(/[^a-z0-9]+/g, '-') || 'view';
  await page.screenshot({ path: `${out}/${slug}.png`, fullPage: true });

  // Touch/click targets that are unusably small, and text nobody can read.
  const tiny = m.boxes.filter((b) => b.visible && ['button', 'input', 'select'].includes(b.tag)
    && (b.h < 28 || b.w < 28));
  const faint = m.boxes.filter((b) => b.visible && b.text
    && b.bg !== 'rgba(0, 0, 0, 0)' && contrast(rgb(b.color), rgb(b.bg)) < 4.5);
  console.log(
    `${tab.padEnd(14)} boxes=${String(m.boxes.length).padEnd(4)} height=${String(m.docH).padEnd(5)}` +
    ` x-scroll=${m.scrollsX}  tiny-controls=${tiny.length}  low-contrast=${faint.length}` +
    `  font-sizes=${m.fonts.length}`,
  );
  for (const b of tiny.slice(0, 4)) console.log(`    tiny  ${b.tag}.${b.cls} "${b.text}" ${b.w}x${b.h}`);
  for (const b of faint.slice(0, 4)) {
    console.log(`    faint ${b.tag}.${b.cls} "${b.text}" ${contrast(rgb(b.color), rgb(b.bg)).toFixed(1)}:1`);
  }
}

if (problems.length) {
  console.log('\nerrors:');
  for (const p of [...new Set(problems)].slice(0, 10)) console.log(`  ${p}`);
}
console.log(`\nshots in ${out}`);
await browser.close();
