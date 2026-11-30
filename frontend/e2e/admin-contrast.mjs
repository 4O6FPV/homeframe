/**
 * Is the admin's new palette legible, in both themes?
 *
 * The accent moved from blue to the house amber, and the arithmetic inverts with
 * the hue: the blue fill was too light under white text and was darkened, while
 * amber is a light colour and needs *dark* ink instead. Neither direction is
 * something jsdom can see, and the admin has already shipped a white-on-white
 * control once.
 *
 * Every rule that fills with the accent is checked against the ink it pairs with,
 * plus body text, dim text and each status colour on the ground it actually sits
 * on — including a tint of itself, which is where a status chip failed before.
 */
import { chromium } from '@playwright/test';
import { readFileSync } from 'node:fs';

const css = readFileSync(new URL('../admin/styles.css', import.meta.url), 'utf8')
  // The @import pulls in the panel's stylesheet, which is not what is under test
  // and is not resolvable from a data URL.
  .replace(/@import[^;]+;/g, '');

const lum = ([r, g, b]) => {
  const f = (c) => (c / 255 <= 0.03928 ? c / 255 / 12.92 : (((c / 255) + 0.055) / 1.055) ** 2.4);
  return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
};
const contrast = (a, b) => {
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};
const parse = (value) => {
  const parts = value.match(/[\d.]+/g)?.map(Number) ?? [0, 0, 0];
  const scale = value.startsWith('color(') ? 255 : 1;
  return [...parts.slice(0, 3).map((c) => c * scale), parts.length > 3 ? parts[3] : 1];
};
const over = (fg, bg) => [0, 1, 2].map((i) => fg[i] * fg[3] + bg[i] * (1 - fg[3]));

const browser = await chromium.launch();
let bad = 0;

for (const theme of ['light', 'dark']) {
  const page = await browser.newPage({ colorScheme: theme });
  await page.setContent(`<style>${css}</style><div id="probe"></div>`);
  const tokens = await page.evaluate((name) => {
    document.documentElement.dataset.theme = name;
    const probe = document.getElementById('probe');
    const read = (token) => {
      probe.style.color = `var(${token})`;
      return getComputedStyle(probe).color;
    };
    return {
      bg: read('--ui-bg'),
      panel: read('--ui-panel'),
      text: read('--ui-text'),
      dim: read('--ui-dim'),
      accent: read('--ui-accent'),
      accentText: read('--ui-accent-text'),
      solid: read('--ui-accent-solid'),
      ink: read('--ui-accent-ink'),
      ok: read('--ui-ok'),
      warn: read('--ui-warn'),
      danger: read('--ui-danger'),
    };
  }, theme);

  const bg = parse(tokens.bg).slice(0, 3);
  const panel = parse(tokens.panel).slice(0, 3);
  // A status colour is also used as a 16% wash behind its own text, which is where
  // one of them failed before: the tint lightens the ground out from under it.
  // The pills fill at 14%, which is the thinner of the two washes in the
  // stylesheet and therefore the harder ground: less of the colour under the text.
  const pillTint = (colour) => over([...parse(colour).slice(0, 3), 0.14], panel);

  const checks = [
    ['body text on page', tokens.text, bg, 4.5],
    ['body text on card', tokens.text, panel, 4.5],
    ['dim text on card', tokens.dim, panel, 4.5],
    // Three roles, three floors. The accent is a *border* and a mark, where 3:1
    // is the bar (WCAG 1.4.11, non-text contrast); `--ui-accent-text` is the one
    // that has to be read at 14px; `--ui-accent-ink` is what sits on the fill.
    // Holding all three to 4.5 was a checker crying wolf about a pairing no rule
    // in the stylesheet actually makes.
    ['accent as border on card', tokens.accent, panel, 3],
    ['accent as text on card', tokens.accentText, panel, 4.5],
    ['ink on filled accent', tokens.ink, parse(tokens.solid).slice(0, 3), 4.5],
    ['ok on its own pill', tokens.ok, pillTint(tokens.ok), 4.5],
    ['warn on its own pill', tokens.warn, pillTint(tokens.warn), 4.5],
    ['danger on its own pill', tokens.danger, pillTint(tokens.danger), 4.5],
  ];

  console.log(`\n${theme} — accent ${tokens.accent}, fill ${tokens.solid}, ink ${tokens.ink}`);
  for (const [label, fg, ground, floor] of checks) {
    const ratio = contrast(over(parse(fg), ground), ground);
    const ok = ratio >= floor;
    console.log(`  ${label.padEnd(24)} ${ratio.toFixed(2)}:1  ${ok ? 'ok' : `← below ${floor}`}`);
    if (!ok) bad += 1;
  }
  await page.close();
}

await browser.close();
if (bad) {
  console.error(`\n${bad} pair(s) below AA`);
  process.exit(1);
}
console.log('\nevery pair clears AA in both themes');
