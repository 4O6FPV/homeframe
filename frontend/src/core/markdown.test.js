/**
 * Markdown rendering — FR-SEC-6.
 *
 * Markdown is an injection surface. The focused adversarial item for templates
 * is "XSS via template widget"; this is the same surface.
 */

import { describe, expect, it } from 'vitest';
import { renderMarkdown } from './markdown.js';

function render(source) {
  const host = document.createElement('div');
  host.append(...renderMarkdown(source));
  return host;
}

describe('markdown structure', () => {
  it('renders headings, emphasis, and code', () => {
    const host = render('# Title\n\nSome **bold** and *italic* and `code`.');
    expect(host.querySelector('h1').textContent).toBe('Title');
    expect(host.querySelector('strong').textContent).toBe('bold');
    expect(host.querySelector('em').textContent).toBe('italic');
    expect(host.querySelector('code').textContent).toBe('code');
  });

  it('renders lists', () => {
    const unordered = render('- one\n- two');
    expect(unordered.querySelectorAll('ul li')).toHaveLength(2);

    const ordered = render('1. one\n2. two');
    expect(ordered.querySelectorAll('ol li')).toHaveLength(2);
  });

  it('renders code blocks verbatim', () => {
    const host = render('```\n<script>x</script>\n```');
    expect(host.querySelector('pre code').textContent).toBe('<script>x</script>');
    expect(host.querySelector('script')).toBeNull();
  });

  it('renders blockquotes and rules', () => {
    expect(render('> quoted').querySelector('blockquote')).not.toBeNull();
    expect(render('---').querySelector('hr')).not.toBeNull();
  });

  it('returns nothing for empty input', () => {
    expect(renderMarkdown('')).toEqual([]);
    expect(renderMarkdown(null)).toEqual([]);
    expect(renderMarkdown(undefined)).toEqual([]);
  });

  it('keeps code content literal rather than emphasising inside it', () => {
    const host = render('`**not bold**`');
    expect(host.querySelector('strong')).toBeNull();
    expect(host.querySelector('code').textContent).toBe('**not bold**');
  });
});

describe('markdown safety', () => {
  it.each([
    '<script>window.__pwned=1</script>',
    '<img src=x onerror=window.__pwned=1>',
    '<iframe src="javascript:window.__pwned=1"></iframe>',
    '<svg onload=window.__pwned=1></svg>',
    '<a href="javascript:window.__pwned=1">click</a>',
    '<style>body{background:url("javascript:1")}</style>',
  ])('renders raw HTML as text: %s', (payload) => {
    const host = render(payload);
    expect(host.querySelector('script')).toBeNull();
    expect(host.querySelector('img')).toBeNull();
    expect(host.querySelector('iframe')).toBeNull();
    expect(host.querySelector('svg')).toBeNull();
    expect(host.querySelector('style')).toBeNull();
    expect(host.textContent).toContain('<');
    expect(window.__pwned).toBeUndefined();
  });

  it('drops a javascript: link but keeps its label', () => {
    const host = render('[click me](javascript:window.__pwned=1)');
    expect(host.querySelector('a')).toBeNull();
    expect(host.textContent).toContain('click me');
    expect(window.__pwned).toBeUndefined();
  });

  it('renders a safe link with noopener', () => {
    const link = render('[docs](https://example.com)').querySelector('a');
    expect(link.getAttribute('href')).toContain('example.com');
    expect(link.getAttribute('rel')).toContain('noopener');
  });

  it('terminates on pathological input rather than hanging', () => {
    const started = Date.now();
    render('*'.repeat(5000));
    render('['.repeat(2000) + ']'.repeat(2000));
    expect(Date.now() - started).toBeLessThan(2000);
  });
});
