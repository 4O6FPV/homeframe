/**
 * A whole sentence with elements in it (#74, docs/TRANSLATING.md): the
 * catalog holds one message with placeholders, so a translator can put the
 * words in their language's order, and the elements (a code, a link, an
 * address in bold) go where their placeholders land.
 *
 *   sentence('admin.solo.acct.code', { code: <strong>{flow.user_code}</strong> })
 *   // "Code: {code}" -> ["Code: ", <strong>…</strong>]
 *
 * Strings and numbers are put in by `t` as usual (plurals, selects). The
 * result is the same text nodes and elements JSX written in pieces gave, so
 * the English page reads word for word as it did.
 */

import { Fragment, isValidElement, type ReactNode } from 'react';

import { t } from '../../src/core/i18n.js';

/** Private-use characters stand in for the elements while `t` formats. */
const FIRST = 0xe000;

export function sentence(id: string, values: Record<string, unknown> = {}): ReactNode {
  const nodes: ReactNode[] = [];
  const plain: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(values)) {
    if (isValidElement(value)) {
      plain[key] = String.fromCharCode(FIRST + nodes.length);
      nodes.push(value);
    } else {
      plain[key] = value;
    }
  }
  const text = t(id, plain);
  if (!nodes.length) return text;
  const out: ReactNode[] = [];
  let run = '';
  for (const ch of text) {
    const at = ch.charCodeAt(0) - FIRST;
    if (at >= 0 && at < nodes.length) {
      if (run) out.push(run);
      run = '';
      out.push(<Fragment key={`n${at}`}>{nodes[at]}</Fragment>);
    } else {
      run += ch;
    }
  }
  if (run) out.push(run);
  return <>{out}</>;
}
