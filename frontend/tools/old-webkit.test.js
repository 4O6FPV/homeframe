// @vitest-environment node
/**
 * The old-WebKit guard (tools/old-webkit.js, issue 77): the basic face's
 * files stay within what Safari on iOS 12 runs, and the guard catches each
 * thing it says it does.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { cssProblems, FILES, htmlProblems, PAGES, problems, scriptProblems } from './old-webkit.js';

describe('the basic face stays within what iOS 12 runs', () => {
  it('has nothing the guard refuses in basic.html, basic.css or basic.js', () => {
    expect(problems()).toEqual([]);
  });

  it('is small: a page an iPad Air can load over a slow link', () => {
    const size = Object.values(FILES).reduce((sum, name) => sum + readFileSync(join(PAGES, name)).length, 0);
    expect(size).toBeLessThan(40 * 1024);
  });

  it('does not rest its layout on a custom property: every color has a plain value first', () => {
    const css = readFileSync(join(PAGES, FILES.css), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
    for (const use of css.matchAll(/([a-z-]+)\s*:\s*[^;{}]*var\(--[a-z-]+\)[^;{}]*;/g)) {
      expect(['color', 'background', 'border-color'], use[0]).toContain(use[1]);
      const before = css.slice(0, use.index).trimEnd();
      expect(before.endsWith(';') && new RegExp(`${use[1]}\\s*:\\s*#[0-9a-f]{6};$`).test(before), `${use[0].trim()} has no plain fallback before it`).toBe(true);
    }
  });
});

describe('the guard: scripts', () => {
  const ok = "(function () { 'use strict'; var x = [1, 2]; for (var i = 0; i < x.length; i += 1) { window.setTimeout(function () {}, x[i]); } })();";

  it('passes ES5', () => {
    expect(scriptProblems(ok)).toEqual([]);
  });

  it.each([
    ['const', 'const x = 1;'],
    ['let', 'let x = 1;'],
    ['an arrow function', 'var f = function () {}; f(() => 1);'],
    ['a template string', 'var s = `a`;'],
    ['a class', 'function f() {} class A {}'],
    ['destructuring', 'var o = {}; var { a } = o;'],
    ['a default parameter', 'function f(a = 1) { return a; }'],
    ['spread', 'var a = []; var b = [...a];'],
    ['async', 'async function f() {}'],
    ['optional chaining', 'var o = {}; var v = o?.a;'],
    ['a trailing comma in a call', 'var f = function () {}; f(1,);'],
    ['an import', "import x from './x.js';"],
  ])('refuses %s', (_name, source) => {
    expect(scriptProblems(source)).not.toEqual([]);
  });

  it.each([
    ['fetch', "fetch('/x');"],
    ['Promise', 'var p = new Promise(function () {});'],
    ['Map', 'var m = new Map();'],
    ['ResizeObserver', 'var o = new ResizeObserver(function () {});'],
    ['IntersectionObserver', 'var o = new IntersectionObserver(function () {});'],
    ['requestAnimationFrame', 'requestAnimationFrame(function () {});'],
    ['localStorage by its bare name', "localStorage.getItem('x');"],
  ])('refuses the global %s', (name, source) => {
    expect(scriptProblems(source).join('\n')).toContain(`'${name.split(' ')[0]}' is not defined`);
  });

  it.each([
    ["var a = [].includes(1);", '.includes()'],
    ["var s = '1'.padStart(2, '0');", '.padStart()'],
    ["var n = document.body.closest('a');", '.closest()'],
    ['var o = Object.assign({}, {});', 'Object.assign()'],
    ['var a = Array.from([]);', 'Array.from()'],
    ["document.addEventListener('pointerdown', function () {}, false);", "'pointerdown'"],
  ])('refuses %s', (source, what) => {
    expect(scriptProblems(source).join('\n')).toContain(what);
  });

  it('does not mind a name in a comment or a feature test without a call', () => {
    expect(scriptProblems("// fetch and .includes( are not used\nvar modern = typeof [].at === 'function' && typeof Object.hasOwn === 'function';")).toEqual([]);
  });
});

describe('the guard: stylesheets', () => {
  it('passes what iOS 12 draws', () => {
    expect(cssProblems(`
      .a { display: -webkit-flex; display: flex; margin: 2%; min-width: 0; max-width: 560px; }
      .b { font-size: 150px; font-size: 21vmin; color: #fff; color: var(--ink); }
      [dir="rtl"] .c { margin-left: 0; margin-right: 12px; text-align: right; }
      @media (orientation: landscape) and (max-width: 560px) { .a { top: 0; right: 0; } }
      /* gap: 4px; clamp(1px, 2vw, 3px) in a comment is not a rule */
    `)).toEqual([]);
  });

  it.each([
    ['.a { gap: 8px; }', 'gap'],
    ['.a { display: flex; column-gap: 8px; }', 'gap'],
    ['.a { font-size: clamp(44px, 12vw, 96px); }', 'clamp()'],
    ['.a { width: min(100%, 560px); }', 'clamp()'],
    ['.a:is(.b, .c) { color: red; }', ':is()'],
    [':where(.a) .b { color: red; }', ':is()'],
    ['.a:has(.b) { color: red; }', ':is()'],
    ['.a:focus-visible { outline: 1px solid; }', ':focus-visible'],
    ['.a { margin-inline-start: 4px; }', 'logical properties'],
    ['.a { padding-block: 4px; }', 'logical properties'],
    ['.a { inset: 0; }', 'inset'],
    ['.a { inline-size: 10px; }', 'inline-size'],
    ['.a { aspect-ratio: 16 / 9; }', 'aspect-ratio'],
    ['.a { color: color-mix(in srgb, red 50%, blue); }', 'color-mix()'],
    ['.a { color: oklch(0.7 0.1 80); }', 'color-mix()'],
    ['.a { height: 100dvh; }', 'dynamic viewport'],
    ['.a { position: sticky; }', 'sticky'],
    ['@container (min-width: 10px) { .a { color: red; } }', '@container'],
    ['.a { color: red; & .b { color: blue; } }', 'nesting'],
    ['@media (width >= 600px) { .a { color: red; } }', 'range syntax'],
  ])('refuses %s', (css, what) => {
    expect(cssProblems(css).join('\n')).toContain(what);
  });
});

describe('the guard: the page', () => {
  it('refuses a module, an inline script and an inline style', () => {
    expect(htmlProblems('<script type="module" src="a.js"></script>')).not.toEqual([]);
    expect(htmlProblems('<script>var x = 1;</script>')).not.toEqual([]);
    expect(htmlProblems('<p style="gap: 1px"></p>')).not.toEqual([]);
    expect(htmlProblems('<script type="application/json" id="m">{}</script><script src="a.js"></script>')).toEqual([]);
  });
});
