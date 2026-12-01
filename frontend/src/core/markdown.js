/**
 * Minimal markdown → DOM — FR-SEC-6.
 *
 * §8 names markdown as an injection surface explicitly: "the **template
 * widget**, **markdown**, and any entity-attribute or friendly-name we render
 * are untrusted → sanitize/escape before insertion (no raw `innerHTML` of
 * HA-sourced strings)."
 *
 * Rather than pull in a markdown library and a sanitizer (marked + DOMPurify is
 * ~40 KB gzip against NFR-2's 300 KB total, and pairs a parser that emits HTML
 * with a filter that has to catch everything it emits), this produces DOM nodes
 * directly. There is no HTML string at any point, so there is nothing for a
 * payload to break out of: `<script>` in the source becomes the literal text
 * `<script>`, because it goes through `createTextNode`.
 *
 * Supported: headings, bold, italic, inline code, links, unordered/ordered
 * lists, blockquotes, code blocks, horizontal rules, paragraphs. Raw HTML in
 * the source is deliberately *not* supported — it is rendered as text.
 */

import { NAME, el, safeUrl } from './dom.js';

/**
 * @param {string} source
 * @returns {HTMLElement[]}
 */
export function renderMarkdown(source) {
  const text = typeof source === 'string' ? source : '';
  if (!text.trim()) return [];

  const lines = text.replace(/\r\n?/g, '\n').split('\n');
  const blocks = [];
  let index = 0;

  while (index < lines.length) {
    const line = lines[index];

    if (!line.trim()) {
      index += 1;
      continue;
    }

    // Fenced code block
    if (/^```/.test(line)) {
      const body = [];
      index += 1;
      while (index < lines.length && !/^```/.test(lines[index])) {
        body.push(lines[index]);
        index += 1;
      }
      index += 1; // closing fence
      blocks.push(el('pre', { class: 'hd-md__pre',
        children: [el('code', { text: body.join('\n') })] }));
      continue;
    }

    // Horizontal rule
    if (/^(-{3,}|\*{3,}|_{3,})\s*$/.test(line)) {
      blocks.push(el('hr', { class: 'hd-md__hr' }));
      index += 1;
      continue;
    }

    // Heading
    const heading = /^(#{1,6})\s+(.*)$/.exec(line);
    if (heading) {
      const level = heading[1].length;
      blocks.push(el(`h${level}`, { class: 'hd-md__h', attrs: { ...NAME }, children: inline(heading[2]) }));
      index += 1;
      continue;
    }

    // Blockquote
    if (/^>\s?/.test(line)) {
      const body = [];
      while (index < lines.length && /^>\s?/.test(lines[index])) {
        body.push(lines[index].replace(/^>\s?/, ''));
        index += 1;
      }
      blocks.push(el('blockquote', { class: 'hd-md__quote',
        children: [el('p', { attrs: { ...NAME }, children: inline(body.join(' ')) })] }));
      continue;
    }

    // Lists
    if (/^\s*([-*+]|\d+\.)\s+/.test(line)) {
      const ordered = /^\s*\d+\.\s+/.test(line);
      const items = [];
      while (index < lines.length && /^\s*([-*+]|\d+\.)\s+/.test(lines[index])) {
        const content = lines[index].replace(/^\s*([-*+]|\d+\.)\s+/, '');
        items.push(el('li', { attrs: { ...NAME }, children: inline(content) }));
        index += 1;
      }
      blocks.push(el(ordered ? 'ol' : 'ul', { class: 'hd-md__list', children: items }));
      continue;
    }

    // Paragraph: consume until a blank line or the start of another block.
    const paragraph = [];
    while (
      index < lines.length &&
      lines[index].trim() &&
      !/^(#{1,6}\s|>|```|\s*([-*+]|\d+\.)\s)/.test(lines[index]) &&
      !/^(-{3,}|\*{3,}|_{3,})\s*$/.test(lines[index])
    ) {
      paragraph.push(lines[index]);
      index += 1;
    }
    // Author text: each block takes its direction from its own first letter.
    blocks.push(el('p', { class: 'hd-md__p', attrs: { ...NAME }, children: inline(paragraph.join(' ')) }));
  }

  return blocks;
}

/**
 * Inline spans → text and element nodes. Never returns markup.
 * @returns {Node[]}
 */
function inline(source) {
  const nodes = [];
  let remaining = String(source);

  // Ordered so that code wins over emphasis: `**not bold**` inside backticks
  // must stay literal.
  const patterns = [
    { regex: /`([^`]+)`/, build: (m) => el('code', { class: 'hd-md__code', text: m[1] }) },
    { regex: /\*\*([^*]+)\*\*/, build: (m) => el('strong', { children: inline(m[1]) }) },
    { regex: /__([^_]+)__/, build: (m) => el('strong', { children: inline(m[1]) }) },
    { regex: /\*([^*]+)\*/, build: (m) => el('em', { children: inline(m[1]) }) },
    { regex: /_([^_]+)_/, build: (m) => el('em', { children: inline(m[1]) }) },
    {
      regex: /\[([^\]]*)\]\(([^)\s]+)\)/,
      build: (m) => {
        const url = safeUrl(m[2]);
        // A link whose href we refuse degrades to its label as plain text,
        // rather than vanishing or rendering an inert-looking live link.
        if (!url) return document.createTextNode(m[1]);
        return el('a', {
          class: 'hd-md__link',
          text: m[1] || url,
          attrs: { href: url, target: '_blank', rel: 'noopener noreferrer' },
        });
      },
    },
  ];

  // Guard against a pathological document producing unbounded work.
  let iterations = 0;
  while (remaining && iterations < 2000) {
    iterations += 1;

    let earliest = null;
    for (const pattern of patterns) {
      const match = pattern.regex.exec(remaining);
      if (match && (earliest === null || match.index < earliest.match.index)) {
        earliest = { match, pattern };
      }
    }

    if (!earliest) break;

    const { match, pattern } = earliest;
    if (match.index > 0) {
      nodes.push(document.createTextNode(remaining.slice(0, match.index)));
    }
    nodes.push(pattern.build(match));
    remaining = remaining.slice(match.index + match[0].length);
  }

  if (remaining) nodes.push(document.createTextNode(remaining));
  return nodes;
}
