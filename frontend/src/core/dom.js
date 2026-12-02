/**
 * Safe DOM construction — FR-SEC-6.
 *
 * Every string a widget renders is untrusted. Not "probably fine" — untrusted.
 * A friendly name, a sensor's unit, an attribute value, and template output all
 * originate outside this system, and §8 requires that none of them can execute.
 *
 * The defense is structural rather than a sanitizer: this module exposes no way
 * to set `innerHTML`, so a widget author *cannot* accidentally open the hole.
 * Text goes in through `createTextNode`, which has no parsing step and
 * therefore no escaping to get wrong. Widgets that want markup build elements.
 *
 * URLs get a separate check because escaping does not help there: a perfectly
 * well-formed `javascript:` URL contains nothing that needs escaping, and
 * assigning it to `href` or `src` executes it.
 */

import { withBase } from '../core/base.js';

/** Attributes that carry a URL and therefore need scheme validation. */
const URL_ATTRIBUTES = new Set(['href', 'src', 'action', 'formaction', 'poster', 'data']);

/** Only these schemes may appear in an attribute we render. */
const SAFE_SCHEMES = new Set(['http:', 'https:', 'data:', 'blob:', 'mailto:', 'tel:']);

/**
 * `data:` deserves care: `data:text/html` is a script execution vector, while
 * `data:image/png` is exactly how we inline a camera snapshot.
 */
const SAFE_DATA_PREFIXES = ['data:image/', 'data:video/', 'data:audio/'];

/**
 * Reject attribute names that can execute or carry CSS we have not vetted.
 *
 * `on*` because even though we never eval strings, `setAttribute('onclick',
 * ...)` does. Raw `style` because a whole declaration block sourced from HA is
 * far more surface than we need — callers pass individual properties through
 * the `style` option instead, which cannot smuggle a second declaration.
 */
function isDangerousAttribute(name) {
  const lower = String(name).toLowerCase();
  return lower.startsWith('on') || lower === 'style';
}

/**
 * @param {string} value
 * @returns {string|null} the URL if safe to render, else null
 */
export function safeUrl(value) {
  if (typeof value !== 'string' || value.trim() === '') return null;
  const trimmed = value.trim();

  // Relative URLs cannot carry a scheme, so they are safe by construction.
  // Guard against protocol-relative `//evil.com` which is *not* relative.
  if (trimmed.startsWith('/') && !trimmed.startsWith('//')) return trimmed;
  if (/^[.#?]/.test(trimmed)) return trimmed;

  let parsed;
  try {
    parsed = new URL(trimmed, window.location.origin);
  } catch {
    return null;
  }

  if (!SAFE_SCHEMES.has(parsed.protocol)) return null;
  if (parsed.protocol === 'data:') {
    const lower = trimmed.toLowerCase();
    if (!SAFE_DATA_PREFIXES.some((prefix) => lower.startsWith(prefix))) return null;
  }
  return parsed.href;
}

/**
 * An `entity_picture` the panel can actually load.
 *
 * Home Assistant hands pictures out as HASS-host-relative paths —
 * `/api/media_player_proxy/…?token=…` — which resolve against *this* origin on
 * a panel and get a 404 from the Homeframe server (curl-verified). The attribute
 * being truthy had already removed every fallback glyph by then, and a failed
 * background paint says nothing, so the whole house showed empty squares where
 * album art and avatars belonged. A host-relative picture therefore goes
 * through the backend's proxy, which fetches it from HA with HA's own
 * credentials; the raw picture value rides along as `v` so a track change
 * busts the cache without the client ever reading the token. Absolute URLs
 * pass through `safeUrl` untouched — a CDN cover is loadable from anywhere.
 */
export function resolvePicture(entityId, picture) {
  const url = safeUrl(picture ?? '');
  if (url === null) return null;
  // `safeUrl` normalizes protocol-relative `//host` to an absolute URL, so a
  // leading slash here really does mean "relative to the HASS host".
  return url.startsWith('/')
    ? withBase(`/api/ha/picture?entity_id=${encodeURIComponent(entityId)}&v=${encodeURIComponent(url)}`)
    : url;
}

/**
 * Build an element. The only way this module creates DOM.
 *
 * @param {string} tag
 * @param {object} [options]
 * @param {string|string[]} [options.class] class name(s)
 * @param {string} [options.text] text content (inserted as a text node)
 * @param {object} [options.attrs] attributes (URL-bearing ones are validated)
 * @param {object} [options.dataset]
 * @param {object} [options.style] individual style properties
 * @param {Array<Node|null|undefined|false>} [options.children]
 * @param {object} [options.on] event listeners
 * @returns {HTMLElement}
 */
export function el(tag, options = {}) {
  const node = document.createElement(tag);

  if (options.class) {
    // Accept 'a', 'a b', ['a', 'b'], ['a b', null], and nested arrays alike:
    // `classList.add` throws on a token containing whitespace, and making
    // callers remember which form is allowed is a trap rather than a rule.
    //
    // Flattened BEFORE stringifying, because `String(['a', null])` is "a," —
    // one token with a trailing comma that no CSS selector will ever match.
    // That is not hypothetical: `createTile` passes `['hd-tile', extraClass]`
    // and entity-group's extraClass is itself an array, so every group tile in
    // the house carried the class `hd-tile--group,` — and the entire
    // `.hd-tile--group` stylesheet (the container query included) silently
    // never applied. The tile LOOKED fine, because its layout came from the
    // generic .hd-tile rules; only the styles addressed to the modifier were
    // dead, which is the worst kind of wrong.
    const raw = (Array.isArray(options.class) ? options.class : [options.class]).flat(3);
    for (const entry of raw) {
      if (!entry) continue;
      for (const name of String(entry).split(/\s+/)) {
        if (name) node.classList.add(name);
      }
    }
  }

  if (options.text !== undefined && options.text !== null) {
    node.appendChild(document.createTextNode(pageText(String(options.text))));
  }

  if (options.attrs) {
    for (const [name, value] of Object.entries(options.attrs)) {
      if (value === null || value === undefined || value === false) continue;
      if (isDangerousAttribute(name)) continue;

      if (URL_ATTRIBUTES.has(name.toLowerCase())) {
        const url = safeUrl(String(value));
        if (url === null) continue; // drop it; never render an unsafe URL
        node.setAttribute(name, url);
      } else {
        node.setAttribute(name, String(value));
      }
    }
  }

  if (options.dataset) {
    for (const [key, value] of Object.entries(options.dataset)) {
      if (value !== undefined && value !== null) node.dataset[key] = String(value);
    }
  }

  if (options.style) {
    if (typeof options.style === 'string') {
      // A string used to fall into Object.entries below, enumerate as single
      // characters, and silently apply nothing — the media scrub bar read
      // 100% at every position and the ambient temperature bands never
      // painted. Both were "working" as far as any log could tell.
      node.style.cssText = options.style;
    } else {
      for (const [property, value] of Object.entries(options.style)) {
        if (value !== undefined && value !== null) {
          // `setProperty` speaks CSS, not JavaScript: `backgroundImage` is not
          // a property name and setting it does nothing at all, silently. That
          // is the second time this option has applied nothing while reporting
          // success — the recipe cards drew a gray rectangle where every
          // photograph should have been — so the name is normalized here
          // rather than left as a rule every caller has to remember.
          //
          // Custom properties are exempt and case-sensitive: `--hd-Scale` and
          // `--hd-scale` are two different properties, and folding the case
          // would quietly write to the wrong one.
          const name = property.startsWith('--')
            ? property
            : property.replace(/[A-Z]/g, (c) => `-${c.toLowerCase()}`);
          node.style.setProperty(name, String(value));
        }
      }
    }
  }

  if (options.children) {
    for (const child of options.children) {
      if (child) node.appendChild(child);
    }
  }

  if (options.on) {
    for (const [event, handler] of Object.entries(options.on)) {
      if (typeof handler === 'function') node.addEventListener(event, handler);
    }
  }

  return node;
}

/*
 * English on a right-to-left page. A board in Arabic still says in English
 * what no catalog holds yet ("1 of 2 on", "54°, partly cloudy", "Done."), and
 * a right-to-left paragraph moves a sentence's leading number and its
 * trailing full stop to the wrong end ("of 2 on 1"). Such a sentence is
 * isolated left to right (LEFT-TO-RIGHT ISOLATE ... POP DIRECTIONAL ISOLATE),
 * as core/i18n.js t() isolates a catalog's English: it reads as English, in
 * a box that still lines up right to left. Only on a right-to-left page, and
 * only a text with a left-to-right letter, no right-to-left one outside an
 * isolated name, and something besides letters and spaces that could move (a
 * number, a stop, a name);
 * text that already carries direction marks is left as it is.
 */
const RTL_LETTER = /[֐-ࣿיִ-﷿ﹰ-ﻼ]|\uD802[\uDC00-\uDFFF]|\uD803[\uDC00-\uDFFF]|\uD83A[\uDC00-\uDFFF]|\uD83B[\uDC00-\uDEFF]/;
const LTR_LETTER = /[^\P{L}֐-ࣿיִ-﷿ﹰ-ﻼ]/u;
const ISOLATED_NAME = /⁨[^⁦-⁩]*⁩/g;
const DIRECTION_MARK = /[‎‏‪-‮⁦-⁩]/;
const ONLY_WORDS = /^[\p{L}\p{M}\s]*$/u;

/** `text` as it should go on the page: isolated left to right when it is English on a right-to-left page. */
export function pageText(text) {
  if (!text || typeof document === 'undefined' || document.documentElement?.getAttribute('dir') !== 'rtl') return text;
  const outside = text.replace(ISOLATED_NAME, ' ');
  if (DIRECTION_MARK.test(outside) || RTL_LETTER.test(outside) || !LTR_LETTER.test(outside)) return text;
  if (outside === text && ONLY_WORDS.test(text)) return text;
  return `⁦${text}⁩`;
}

/** Text nodes whose words are not the page's (a script, a style, a field's own text). */
const NOT_PAGE_TEXT = new Set(['SCRIPT', 'STYLE', 'TEXTAREA', 'TITLE', 'NOSCRIPT']);
let textWatch = null;

function fixText(node) {
  const parent = node.parentNode;
  if (!parent || NOT_PAGE_TEXT.has(parent.nodeName)) return;
  const was = node.nodeValue;
  const now = pageText(was);
  if (now !== was) node.nodeValue = now;
}

function fixTree(node) {
  if (node.nodeType === 3) fixText(node);
  else if (node.nodeType === 1 && !NOT_PAGE_TEXT.has(node.nodeName)) {
    const walker = document.createTreeWalker(node, 4 /* NodeFilter.SHOW_TEXT */);
    for (let text = walker.nextNode(); text; text = walker.nextNode()) fixText(text);
  }
}

/**
 * pageText() for every word on a right-to-left page, also the ones a widget
 * writes straight into `textContent` rather than through el() and setText():
 * core/i18n.js turns this on while a board is laid out right to left, and off
 * again. A left-to-right page never runs it.
 *
 * @param {boolean} on
 */
export function watchPageText(on) {
  if (typeof document === 'undefined' || typeof MutationObserver === 'undefined') return;
  if (!on) {
    textWatch?.disconnect();
    textWatch = null;
    return;
  }
  if (textWatch) return;
  textWatch = new MutationObserver((records) => {
    for (const record of records) {
      if (record.type === 'characterData') fixText(record.target);
      else for (const node of record.addedNodes) fixTree(node);
    }
  });
  textWatch.observe(document.documentElement, { subtree: true, childList: true, characterData: true });
  if (document.body) fixTree(document.body);
}

/**
 * Attributes for an element that holds only a name a person gave something
 * (a room, a device, a person, a song): `dir="auto"` reads its direction from
 * the name's first strong letter, so "שירה (אורחת)" keeps its brackets and an
 * Arabic name ellipsises at its own end; the runtime's `[dir=auto]` rule
 * (tokens/root.css) keeps it aligned with its neighbors. Spread it into
 * `attrs`: `el('b', { text: name, attrs: { ...NAME } })`.
 */
export const NAME = Object.freeze({ dir: 'auto' });

/**
 * A name inside a sentence or a row of other text ("{person} is home",
 * "{room} · 21°"): a `<bdi>`, isolated from the text around it so neither
 * reorders the other (UI sign-off, right-to-left names). `options` as `el()`.
 */
export function bdi(name, options = {}) {
  return el('bdi', { ...options, text: name === null || name === undefined ? '' : String(name) });
}

/**
 * A word space between two elements that hold separate words, the name and
 * the state of a chip ("Front door", "Locked"), inside a flex or block box
 * where a space between the boxes draws nothing. Without it the text read off
 * the element runs the words together ("Front doorLocked"): axe-core reads
 * the visible text as the text nodes joined with nothing between them and
 * compares it with the accessible name word by word (label-content-name-
 * mismatch, WCAG 2.5.3), and copy and find-in-page see the same run-on word.
 */
export function wordGap() {
  return document.createTextNode(' ');
}

/** Replace an element's children without ever touching innerHTML. */
export function replaceChildren(parent, ...children) {
  while (parent.firstChild) parent.removeChild(parent.firstChild);
  for (const child of children) {
    if (child) parent.appendChild(child);
  }
  return parent;
}

/** Set text content safely; no-op if unchanged, to avoid needless layout. */
export function setText(node, value) {
  const text = pageText(value === null || value === undefined ? '' : String(value));
  if (node.textContent !== text) node.textContent = text;
  return node;
}

/**
 * Build an inline SVG icon from path data.
 *
 * Two dialects share one renderer. A plain string is legacy filled geometry
 * (MDI silhouettes), painted with `fill: currentColor`. An object
 * `{ d, stroke: true }` is the v2 artifact's outline language — a light line
 * drawing at `stroke-width: 1.8, fill: none` with round caps and joins
 * (tile_anatomy.icon: "full-hue 24px stroke glyph"). Round caps also make a
 * zero-length segment ("h.01") paint as a dot, which is how the outline set
 * draws keyholes and indicator points.
 *
 * Either way, `createElementNS` + `setAttribute('d')` keeps the data out of
 * the HTML parser entirely, so a malformed or hostile path string is inert
 * geometry rather than markup.
 */
export function icon(pathData, { size = 24, class: className } = {}) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('width', String(size));
  svg.setAttribute('height', String(size));
  svg.setAttribute('aria-hidden', 'true');
  svg.setAttribute('focusable', 'false');
  // An icon that points along the reading direction mirrors right to left (css/rtl.css).
  const flips = pathData !== null && typeof pathData === 'object' && pathData.flip === true;
  if (className || flips) svg.setAttribute('class', [className, flips ? 'hd-icon--flip' : ''].filter(Boolean).join(' '));

  const stroked = pathData !== null && typeof pathData === 'object' && pathData.stroke === true;
  const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
  path.setAttribute(
    'd',
    stroked
      ? (typeof pathData.d === 'string' ? pathData.d : '')
      : (typeof pathData === 'string' ? pathData : ''),
  );
  if (stroked) {
    path.setAttribute('fill', 'none');
    path.setAttribute('stroke', 'currentColor');
    path.setAttribute('stroke-width', '1.8');
    path.setAttribute('stroke-linecap', 'round');
    path.setAttribute('stroke-linejoin', 'round');
  } else {
    path.setAttribute('fill', 'currentColor');
  }
  svg.appendChild(path);
  return svg;
}
