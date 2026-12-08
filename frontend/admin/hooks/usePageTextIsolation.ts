/**
 * English on a right-to-left admin page.
 *
 * The admin still says much of what it says in English, written into the
 * component rather than held in a catalog: a heading, a table cell, a hint, a
 * field's placeholder. core/i18n.js isolates a catalog's English (t() wraps a
 * sentence no catalog holds in LEFT-TO-RIGHT ISOLATE ... POP DIRECTIONAL
 * ISOLATE) and core/dom.js does the same for the runtime's boards (pageText,
 * watchPageText). React keeps its own text, so neither of them reaches the
 * admin: without it a right-to-left page moves an English sentence's leading
 * number and its trailing full stop to the wrong end: the PIN placeholder
 * "4 to 12 digits" reads "to 12 digits 4", and "Everything's working." starts
 * with its full stop.
 *
 * So the admin gets the same treatment at its own boundary: pageText() over
 * the rendered tree, and again whenever React re-renders a node. Isolation
 * only, no words changed. It does nothing on a left-to-right page, and it goes
 * quiet by itself as sentences move into catalogs, because pageText() leaves
 * text that already carries direction marks alone (which is what t() returns
 * for a translated sentence, and for an English one it has isolated already).
 *
 * It isolates a sentence only where the sentence is the whole of its element
 * (pieceOfSentence below says why).
 */
import { useEffect } from 'react';
import { pageText } from '../../src/core/dom.js';

/**
 * Elements whose text is not the page's own words: a script, a style, a
 * field's own text, and (in the admin, unlike a board) anything a person
 * copies out of the page or types into it. An API token, a command, a config
 * snippet must not arrive in a clipboard carrying invisible direction marks,
 * also when the words sit in an element inside the <code>.
 */
const NOT_PAGE_TEXT = 'script,style,textarea,title,noscript,code,pre,kbd,samp,[contenteditable]:not([contenteditable="false"])';

/** Elements that sit in a line of text, so a sentence can run through them. */
const IN_A_LINE = new Set(['A', 'ABBR', 'B', 'BDI', 'CITE', 'EM', 'I', 'MARK', 'Q', 'S', 'SMALL', 'SPAN', 'STRONG', 'SUB', 'SUP', 'TIME', 'U']);

function notPageText(element: Element): boolean {
  if (element.closest(NOT_PAGE_TEXT)) return true;
  // An <option> with no value of its own answers with its text: marks in it
  // would reach the form's state and the server.
  const option = element.closest('option');
  return Boolean(option && !option.hasAttribute('value'));
}

/**
 * Whether `node` is one piece of a sentence rather than all of it. React
 * writes "Pick a board for {name} to see it here." as three text nodes, and
 * "Open the <strong>Security</strong> tab." as text around an element.
 * Isolating one piece (the last has the full stop) makes it a block of its
 * own, which a right-to-left line then places before the sentence's start:
 * " to see it here.Pick a board for Kitchen". Such a sentence is left as it
 * is, to be said whole from a catalog.
 */
function pieceOfSentence(node: Text): boolean {
  if (node.previousSibling || node.nextSibling) return true;
  let element: Element | null = node.parentElement;
  for (let hops = 0; element && hops < 6 && IN_A_LINE.has(element.tagName); hops += 1) {
    const holder: Element | null = element.parentElement;
    if (!holder) return false;
    for (const sibling of holder.childNodes) {
      if (sibling !== element && sibling.nodeType === Node.TEXT_NODE) return true;
    }
    if (holder.childNodes.length > 1) return false;
    element = holder;
  }
  return false;
}

/** `text` as the page should hold it, when it is English on a right-to-left page. */
function isolateText(node: Text): void {
  const parent = node.parentElement;
  if (!parent || notPageText(parent) || pieceOfSentence(node)) return;
  const was = node.nodeValue ?? '';
  const now = pageText(was);
  if (now !== was) node.nodeValue = now;
}

/** A field's placeholder is a sentence too ("4 to 12 digits"), and it moves the same way. */
function isolatePlaceholders(element: Element): void {
  if (element.hasAttribute('placeholder')) isolatePlaceholder(element);
  for (const field of element.querySelectorAll('[placeholder]')) isolatePlaceholder(field);
}

function isolatePlaceholder(element: Element): void {
  const field = element as HTMLInputElement;
  const was = typeof field.placeholder === 'string' ? field.placeholder : '';
  if (!was) return;
  const now = pageText(was);
  if (now !== was) field.placeholder = now;
}

function isolateTree(node: Node): void {
  if (node.nodeType === Node.TEXT_NODE) {
    isolateText(node as Text);
    return;
  }
  if (node.nodeType !== Node.ELEMENT_NODE) return;
  const element = node as Element;
  if (element.closest(NOT_PAGE_TEXT)) return;
  isolatePlaceholders(element);
  const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT);
  for (let text = walker.nextNode(); text; text = walker.nextNode()) isolateText(text as Text);
}

/** A text or placeholder this hook (or t()) wrapped whole: one pair of marks around marks-free text. */
const WRAPPED = /^\u2066([^\u2066-\u2069]*)\u2069$/;

/**
 * Take the marks off again when the page stops being right to left. The words
 * were written into the tree by isolateTree, and React does not write a text
 * whose words have not changed, so without this the marks stay in the text
 * (and in the screen reader's and the clipboard's view of it) on a
 * left-to-right page.
 */
function clearTree(root: Node): void {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let text = walker.nextNode(); text; text = walker.nextNode()) {
    const parent = text.parentElement;
    if (!parent || notPageText(parent)) continue;
    const match = WRAPPED.exec(text.nodeValue ?? '');
    if (match) text.nodeValue = match[1] ?? '';
  }
  const fields = root instanceof Element ? root.querySelectorAll('[placeholder]') : [];
  for (const field of fields) {
    const input = field as HTMLInputElement;
    const match = typeof input.placeholder === 'string' ? WRAPPED.exec(input.placeholder) : null;
    if (match) input.placeholder = match[1] ?? '';
  }
}

/**
 * Keep the admin's English isolated while `dir` is right to left. `root` is the
 * element to watch: the whole body by default, because a dialog, a menu and a
 * tooltip are rendered beside the admin's root, not inside it.
 *
 * Only a text node's value and a placeholder are ever written, never a node
 * added, moved or removed, so React's own bookkeeping of the tree stays true;
 * React writes a text again only when its words change, and that write is
 * seen here and isolated again.
 */
export function usePageTextIsolation(dir: 'ltr' | 'rtl', root?: HTMLElement | null): void {
  useEffect(() => {
    if (dir !== 'rtl' || typeof MutationObserver === 'undefined' || typeof document === 'undefined') return;
    const target = root ?? document.body;
    if (!target) return;
    const observer = new MutationObserver((records) => {
      for (const record of records) {
        if (record.type === 'characterData') isolateText(record.target as Text);
        else if (record.type === 'attributes') isolatePlaceholder(record.target as Element);
        else for (const node of record.addedNodes) isolateTree(node);
      }
    });
    // Our own placeholder write is a mutation too: pageText() is idempotent, so
    // the next pass finds it already isolated and writes nothing.
    observer.observe(target, {
      subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ['placeholder'],
    });
    isolateTree(target);
    return () => {
      observer.disconnect();
      clearTree(target);
    };
  }, [dir, root]);
}
