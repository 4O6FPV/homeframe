#!/usr/bin/env node
/**
 * Runtime bundle budget — NFR-2, M1 exit gate.
 *
 * "Runtime bundle (excl. camera streams) <= a defined budget (target <= 300 KB
 * gzip); builder assets are **not** shipped to runtime."
 *
 * This runs as part of `npm run build` and exits non-zero over budget, so the
 * limit is enforced by the build rather than by remembering to look. Two
 * checks, because the requirement has two halves:
 *
 *   1. Total gzipped JS + CSS must fit the budget.
 *   2. No framework may appear in the runtime output at all. A gradual creep
 *      toward 300 KB is visible; `import React` sneaking into a shared widget
 *      module is not, and it is the specific failure §13.1 warns about.
 */

import { gzipSync } from 'node:zlib';
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join, resolve, extname } from 'node:path';

const OUT_DIR = resolve(import.meta.dirname, '../../backend/homeframe/web/runtime');
const ADMIN_DIR = resolve(import.meta.dirname, '../../backend/homeframe/web/admin');
// NFR-2's target is 300 KB. Held tighter, at what start-up needs plus the
// headroom it had: music mode, the kitchen's pages, the camera player, the
// generic detail screen, the calendar sheet and its event editor load on
// demand (issue 75).
// December 2026 (issue 201): start-up sat exactly on this, so the styles of
// three parts whose code already loads on demand left the start-up sheet for
// sheets of their own, linked with that code (src/core/lazy.js lazySheet):
// music mode's screen, the kitchen's Recipes and Meals pages, and the generic
// detail screen's own layout and history graph. About 6 KB of headroom then.
// Then more of what no screen needs for its first paint left start-up, code
// and styles: the music page and the media center (stand-ins until they load,
// widgets/on-demand.js), the ambient and photo resting faces, the bedside's
// Alarms and Sleep sounds sheets, the menu's Timers and Wi-Fi sheets. About
// 262 KB at start, 30 KB of headroom; the number stays where it was.
const BUDGET_BYTES = 292 * 1024;

// The admin's whole JS and CSS, gzipped: loaded at once by a browser on a
// laptop, so there is no start-up split, but it is held anyway so a heavy
// dependency or an unbounded catalog cannot arrive unseen (issue 192). Set a
// little above its size when the budget was added (586 KB gzipped, December
// 2026); raise it in the change that needs more, with the reason.
// The pages a person goes to for one errand (one screen's page, one TV's, a
// theme's editor and others: admin/lib/lazyPage.tsx) are chunks fetched after
// the admin shows, each under the on-demand cap below: about 470 KB at once.
const ADMIN_BUDGET_BYTES = 600 * 1024;
// One chunk the admin fetches later (a whole translated catalog is the big one).
const ADMIN_ON_DEMAND_CAP_BYTES = 150 * 1024;

// Substrings that must never appear in the runtime bundle. If one does, a
// builder-only dependency has leaked across the §13.1 boundary.
const FORBIDDEN = [
  { needle: 'react-dom', label: 'React DOM' },
  { needle: 'React.createElement', label: 'React' },
  { needle: 'jsxRuntime', label: 'React JSX runtime' },
  { needle: 'gridstack', label: 'Gridstack (builder-only)' },
  { needle: 'flowbite-react', label: 'Flowbite React (builder-only)' },
];

function walk(dir) {
  let files = [];
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) files = files.concat(walk(full));
    else files.push(full);
  }
  return files;
}

function kb(bytes) {
  return `${(bytes / 1024).toFixed(1)} KB`;
}

let files;
try {
  files = walk(OUT_DIR);
} catch {
  console.error(`Bundle budget: no build output at ${OUT_DIR}. Run the build first.`);
  process.exit(1);
}

// Source maps ship for debugging but are not parsed by the browser on load,
// so they are excluded from the budget the panel actually pays.
const code = files.filter((f) => ['.js', '.css'].includes(extname(f)));

// What a panel loads at start: the files index.html names (its script, styles
// and module preloads). Everything else is fetched on demand (a language's
// catalog when a screen first says it), so it has its own, smaller cap per file
// instead of counting against the start-up budget.
const indexHtml = readFileSync(join(OUT_DIR, 'index.html'), 'utf8');
const named = new Set([...indexHtml.matchAll(/(?:src|href)="\.?\/?([^"]+\.(?:js|css))"/g)].map((m) => m[1]));
const counted = code.filter((f) => named.has(f.replace(OUT_DIR + '/', '')));
// The stylesheet for a browser without color-mix() (scripts/legacy-css.mjs):
// a whole second copy, fetched in place of the modern one by an old iPad only,
// so it is neither start-up nor on demand for a modern screen. Capped alone.
const legacy = code.filter((f) => f.endsWith('.legacy.css'));
const onDemand = code.filter((f) => !counted.includes(f) && !legacy.includes(f));
const ON_DEMAND_CAP_BYTES = 40 * 1024;
const LEGACY_CSS_CAP_BYTES = 96 * 1024;

let total = 0;
const rows = [];
for (const file of counted) {
  const raw = readFileSync(file);
  const gzipped = gzipSync(raw).length;
  total += gzipped;
  rows.push({ file: file.replace(OUT_DIR + '/', ''), raw: raw.length, gzipped });
}

const failures = [];
for (const file of code.filter((f) => extname(f) === '.js')) {
  const contents = readFileSync(file, 'utf8');
  for (const { needle, label } of FORBIDDEN) {
    if (contents.includes(needle)) {
      failures.push(`${label} found in runtime bundle (${file}) — builder assets must not ship to panels`);
    }
  }
  // A regex lookbehind does not compile before Safari 16.4: the one bundle
  // then stops at load and an older iPad shows nothing (src/pages/cook-time.js).
  if (/\(\?<[=!]/.test(contents)) {
    failures.push(`A regex lookbehind (?<= or (?<! is in ${file}: Safari before 16.4 cannot load the screens with it`);
  }
}

rows.sort((a, b) => b.gzipped - a.gzipped);
console.log('\nRuntime bundle (NFR-2)');
console.log('─'.repeat(58));
for (const row of rows) {
  console.log(`  ${row.file.padEnd(34)} ${kb(row.raw).padStart(9)} → ${kb(row.gzipped).padStart(9)} gz`);
}
console.log('─'.repeat(58));
console.log(`  ${'TOTAL (gzip)'.padEnd(34)} ${''.padStart(9)}   ${kb(total).padStart(9)}`);
console.log(`  ${'BUDGET'.padEnd(34)} ${''.padStart(9)}   ${kb(BUDGET_BYTES).padStart(9)}`);
console.log(`  ${'HEADROOM'.padEnd(34)} ${''.padStart(9)}   ${kb(BUDGET_BYTES - total).padStart(9)}\n`);

for (const file of onDemand) {
  const gz = gzipSync(readFileSync(file)).length;
  console.log(`  on demand: ${file.replace(OUT_DIR + '/', '').padEnd(34)} ${kb(gz).padStart(9)} gz`);
  if (gz > ON_DEMAND_CAP_BYTES) failures.push(`On-demand chunk ${file} is ${kb(gz)} gzipped, over the ${kb(ON_DEMAND_CAP_BYTES)} cap`);
}
for (const file of legacy) {
  const gz = gzipSync(readFileSync(file)).length;
  console.log(`  old browsers: ${file.replace(OUT_DIR + '/', '').padEnd(31)} ${kb(gz).padStart(9)} gz`);
  if (gz > LEGACY_CSS_CAP_BYTES) failures.push(`Legacy stylesheet ${file} is ${kb(gz)} gzipped, over the ${kb(LEGACY_CSS_CAP_BYTES)} cap`);
  if (readFileSync(file, 'utf8').includes('color-mix(')) failures.push(`Legacy stylesheet ${file} still has a color-mix() it could not replace`);
}
if (code.some((f) => f.endsWith('.css') && !f.endsWith('.legacy.css')) && legacy.length === 0) {
  failures.push('No legacy stylesheet beside the runtime one (vite.config.js legacyStylesheet)');
}
if (counted.length === 0) failures.push('index.html names no script or stylesheet: the budget would count nothing');

if (total > BUDGET_BYTES) {
  failures.push(`Runtime bundle is ${kb(total)} gzipped, over the ${kb(BUDGET_BYTES)} budget`);
}

// The admin's bundle (issue 192). Built by `npm run build:admin`; the budget
// needs it, so a missing build fails rather than skips (the deploy builds both).
let adminTotal = 0;
let adminFiles = [];
try {
  adminFiles = walk(ADMIN_DIR).filter((f) => ['.js', '.css'].includes(extname(f)));
} catch {
  adminFiles = [];
}
if (adminFiles.length === 0) {
  failures.push(`No admin build at ${ADMIN_DIR}: run \`npm run build:admin\` before this check`);
} else {
  console.log('Admin bundle (issue 192)');
  console.log('─'.repeat(58));
  // What the admin loads at once is what its index.html names; a chunk it
  // fetches later (a language's catalog, read only by an admin in that
  // language) has a cap of its own, so a growing translation is not charged
  // to every admin. With no index.html to read, everything counts.
  let adminNamed = null;
  try {
    const html = readFileSync(join(ADMIN_DIR, 'index.html'), 'utf8');
    adminNamed = [...html.matchAll(/(?:src|href)="[^"]*?([^"/]+\.(?:js|css))"/g)].map((m) => m[1]);
  } catch { /* count everything */ }
  for (const file of adminFiles) {
    const gz = gzipSync(readFileSync(file)).length;
    const later = adminNamed?.length > 0 && !adminNamed.some((name) => file.endsWith('/' + name));
    if (later) {
      if (gz > ADMIN_ON_DEMAND_CAP_BYTES) failures.push(`Admin on-demand chunk ${file} is ${kb(gz)} gzipped, over the ${kb(ADMIN_ON_DEMAND_CAP_BYTES)} cap`);
    } else {
      adminTotal += gz;
    }
    console.log(`  ${(later ? 'on demand: ' : '') + file.replace(ADMIN_DIR + '/', '').padEnd(34)} ${''.padStart(9)}   ${kb(gz).padStart(9)} gz`);
  }
  console.log('─'.repeat(58));
  console.log(`  ${'TOTAL (gzip)'.padEnd(34)} ${''.padStart(9)}   ${kb(adminTotal).padStart(9)}`);
  console.log(`  ${'BUDGET'.padEnd(34)} ${''.padStart(9)}   ${kb(ADMIN_BUDGET_BYTES).padStart(9)}\n`);
  if (adminTotal > ADMIN_BUDGET_BYTES) {
    failures.push(`Admin bundle is ${kb(adminTotal)} gzipped, over the ${kb(ADMIN_BUDGET_BYTES)} budget`);
  }
}

if (failures.length) {
  console.error('BUNDLE BUDGET FAILED');
  for (const failure of failures) console.error(`  ✗ ${failure}`);
  process.exit(1);
}

console.log(`✓ Runtime bundle within budget (${((total / BUDGET_BYTES) * 100).toFixed(1)}% used)`);
console.log(`✓ Admin bundle within budget (${((adminTotal / ADMIN_BUDGET_BYTES) * 100).toFixed(1)}% used)\n`);
