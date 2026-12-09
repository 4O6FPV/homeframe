/**
 * The hard-coded words ratchet (docs/TRANSLATING.md): no screen or admin file
 * holds more English sentences outside a catalog than i18n-baseline.json says.
 * New words go through t(); moving a file's words into the catalog lowers its
 * line here in the same commit (node frontend/tools/i18n-scan.js --write): a
 * count below its baseline fails as well, so the baseline never holds room a
 * later change could spend on new hard-coded words.
 */
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { BASELINE, scan, sentencesIn } from './i18n-scan.js';

describe('the scanner', () => {
  it('counts words a person reads and not code', () => {
    const src = `
      el('b', { text: 'Nothing playing' });            // counted
      el('div', { class: 'hd-win__row is-on' });        // code
      const url = 'https://example.org/Some Path';      // code
      // 'Turn it off' in a comment is not counted
      notify(\`Playing \${title} now\`);                 // counted
      t('window.lights.on', { count });                 // an id
    `;
    expect(sentencesIn(src)).toEqual(['Nothing playing', 'Playing ${title} now']);
    expect(sentencesIn('<p>Choose a room first</p>', { jsx: true })).toEqual(['Choose a room first']);
  });

  it('reads a comment mark inside a string as the string’s own', () => {
    // `image/*` opened a block comment that ran to the next `*/` in the file:
    // the words between were lost, and the quotes left over paired up wrongly,
    // so code between two strings was counted as a message.
    const src = `
      const input = el('input', { attrs: { type: 'file', accept: 'image/*', 'aria-label': t('photo.choose') } });
      const label = { builtin: 'Built in' };
      /** A real comment, with 'Words In It' and a quote that isn't closed. */
      const url = 'https://example.org/a//b';
      const glob = "audio/*"; notify("Choose a file");
    `;
    expect(sentencesIn(src)).toEqual(['Built in', 'Choose a file']);
    expect(sentencesIn("const a = { accept: 'image/*', title: tr('x') }; // 'Not This One'\nconst b = 'Send to';"))
      .toEqual(['Send to']);
  });
});

describe('the ratchet', () => {
  const baseline = JSON.parse(readFileSync(BASELINE, 'utf8'));
  const now = scan();

  it('no file holds more hard-coded words than its baseline', () => {
    const raised = Object.entries(now)
      .filter(([file, n]) => n > (baseline.files[file] ?? 0))
      .map(([file, n]) => `${file}: ${baseline.files[file] ?? 0} -> ${n}`);
    expect(raised, 'Put new words through t() (docs/TRANSLATING.md)').toEqual([]);
  });

  it('the baseline follows a count down (tightened in the same commit)', () => {
    const lowered = Object.entries(baseline.files)
      .filter(([file, n]) => (now[file] ?? 0) < n)
      .map(([file, n]) => `${file}: ${n} -> ${now[file] ?? 0}`);
    expect(lowered, 'Fewer hard-coded words: run `node tools/i18n-scan.js --write` in frontend/ and commit the baseline').toEqual([]);
  });

  it('the total is the sum of the files', () => {
    const total = Object.values(now).reduce((a, b) => a + b, 0);
    expect(total).toBe(baseline.total);
  });
});
