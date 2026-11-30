/**
 * The help articles' Markdown, as React elements: never as HTML.
 *
 * docs/help/*.md use a small, fixed subset (headings, paragraphs, bulleted
 * and numbered lists, **bold**, `code`, links), so this renders exactly that
 * and treats everything else as text. No `dangerouslySetInnerHTML`, so an
 * article can never carry markup into the admin. Links to other articles
 * (`other-article.md`, `help:other-article`) open in the sheet; web links
 * open in a new tab.
 */

import type { ReactNode } from 'react';

type Block =
  | { kind: 'h'; level: number; text: string }
  | { kind: 'p'; text: string }
  | { kind: 'ul' | 'ol'; items: string[] }
  | { kind: 'table'; head: string[]; rows: string[][] };

const cells = (line: string) => line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((cell) => cell.trim());

export function parseBlocks(markdown: string): Block[] {
  const blocks: Block[] = [];
  let para: string[] = [];
  let list: { kind: 'ul' | 'ol'; items: string[] } | null = null;
  const flush = () => {
    if (para.length) blocks.push({ kind: 'p', text: para.join(' ') });
    para = [];
    if (list) blocks.push(list);
    list = null;
  };
  let table: { kind: 'table'; head: string[]; rows: string[][] } | null = null;
  for (const raw of markdown.split('\n')) {
    const line = raw.trimEnd();
    // A table: a head row, a |---| rule, then rows; anything else ends it.
    if (/^\s*\|.*\|\s*$/.test(line)) {
      if (!table) { flush(); table = { kind: 'table', head: cells(line), rows: [] }; }
      else if (!/^[\s|:-]+$/.test(line)) table.rows.push(cells(line));
      continue;
    }
    if (table) { blocks.push(table); table = null; }
    const heading = /^(#{1,4})\s+(.*)$/.exec(line);
    const bullet = /^\s*[-*]\s+(.*)$/.exec(line);
    const numbered = /^\s*\d+[.)]\s+(.*)$/.exec(line);
    if (!line.trim()) { flush(); continue; }
    if (heading) { flush(); blocks.push({ kind: 'h', level: heading[1]!.length, text: heading[2]! }); continue; }
    if (bullet || numbered) {
      const kind = bullet ? 'ul' : 'ol';
      if (para.length) { blocks.push({ kind: 'p', text: para.join(' ') }); para = []; }
      if (!list || list.kind !== kind) { if (list) blocks.push(list); list = { kind, items: [] }; }
      list.items.push((bullet ?? numbered)![1]!);
      continue;
    }
    if (list && /^\s{2,}/.test(raw)) { list.items[list.items.length - 1] += ` ${line.trim()}`; continue; }
    if (list) { blocks.push(list); list = null; }
    para.push(line.trim());
  }
  if (table) blocks.push(table);
  flush();
  return blocks;
}

/** The article an in-repo link points at, or null for a web link. */
export function articleOf(href: string): string | null {
  const help = /^help:([a-z0-9-]+)$/.exec(href);
  if (help) return help[1]!;
  const file = /^(?:\.\/)?([a-z0-9-]+)\.md(?:#.*)?$/.exec(href);
  return file ? file[1]! : null;
}

const INLINE = /(\*\*([^*]+)\*\*)|(`([^`]+)`)|(\[([^\]]+)\]\(([^)\s]+)\))/g;

export function inline(text: string, onArticle: (name: string) => void, key = ''): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  let n = 0;
  for (const match of text.matchAll(INLINE)) {
    const at = match.index ?? 0;
    if (at > last) out.push(text.slice(last, at));
    const k = `${key}-${n++}`;
    if (match[2] !== undefined) out.push(<strong key={k}>{inline(match[2], onArticle, k)}</strong>);
    else if (match[4] !== undefined) out.push(<code key={k} className="hda-help__code">{match[4]}</code>);
    else {
      const label = match[6]!;
      const href = match[7]!;
      const article = articleOf(href);
      if (article) {
        out.push(<a key={k} href={`#help/${article}`} onClick={(event) => { event.preventDefault(); onArticle(article); }}>{label}</a>);
      } else if (/^https?:\/\//.test(href)) {
        out.push(<a key={k} href={href} target="_blank" rel="noopener noreferrer">{label}</a>);
      } else {
        out.push(label);
      }
    }
    last = at + match[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

/** The article's body; its own `# Title` is left out (the sheet shows it). */
export function Markdown({ markdown, onArticle }: { markdown: string; onArticle: (name: string) => void }) {
  const blocks = parseBlocks(markdown).filter((block, index) => !(index === 0 && block.kind === 'h' && block.level === 1));
  return (
    <div className="hda-help__body">
      {blocks.map((block, index) => {
        const key = `b${index}`;
        if (block.kind === 'h') {
          const text = inline(block.text, onArticle, key);
          return block.level <= 2 ? <h3 key={key}>{text}</h3> : <h4 key={key}>{text}</h4>;
        }
        if (block.kind === 'p') return <p key={key}>{inline(block.text, onArticle, key)}</p>;
        if (block.kind === 'table') {
          return (
            <table key={key} className="hda-help__table">
              <thead><tr>{block.head.map((cell, at) => <th key={at} scope="col">{inline(cell, onArticle, `${key}-h${at}`)}</th>)}</tr></thead>
              <tbody>
                {block.rows.map((row, at) => (
                  <tr key={at}>{row.map((cell, col) => <td key={col}>{inline(cell, onArticle, `${key}-${at}-${col}`)}</td>)}</tr>
                ))}
              </tbody>
            </table>
          );
        }
        const items = block.items.map((item, at) => <li key={`${key}-${at}`}>{inline(item, onArticle, `${key}-${at}`)}</li>);
        return block.kind === 'ul' ? <ul key={key}>{items}</ul> : <ol key={key}>{items}</ol>;
      })}
    </div>
  );
}
