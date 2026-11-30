/**
 * The icon button, before it is a part.
 *
 * Moved verbatim out of tier1.js (was :1692-1712) so widgets/media.js and
 * tier1.js can both build one without an import cycle. B3 adds `IconButton`
 * beside it in this file, with the glyph-as-a-percentage rule; batch 1b
 * switches the cover, the media tile and the dock onto `IconButton` and
 * deletes this function. Nothing outside tier1.js imports it today, so no
 * re-export from tier1.js is added — the surface must not grow in a move.
 */

import { el, icon as iconEl } from '../core/dom.js';

/**
 * The glyph and the name, the two children every `.hd-iconbtn` has.
 *
 * The name is always in the DOM and usually hidden. A row of anonymous
 * glyphs is readable once you have learnt it and opaque before that, so
 * where a button has room for its name it should say it — but whether it
 * has room is a question about the strip it sits in, not about the button,
 * so CSS decides and the markup just makes it possible.
 *
 * It is a function because the move split the two builders of
 * `.hd-iconbtn__label` across two modules — this one and `repeatButton` in
 * widgets/tier1.js — and one class name is meant to have exactly one builder
 * (src/component-names.test.js). B3's `IconButton` builds the same pair.
 */
export function iconButtonChildren(label, path) {
  return [iconEl(path, { size: 24 }), el('span', { class: 'hd-iconbtn__label', text: label })];
}

export function iconButton(label, path, onClick) {
  return el('button', {
    class: ['hd-iconbtn'],
    attrs: { type: 'button', 'aria-label': label, title: label },
    children: iconButtonChildren(label, path),
    on: {
      click: (event) => {
        // The tile itself has a tap action; a control inside it must not also
        // trigger that.
        event.stopPropagation();
        onClick(event);
      },
      pointerdown: (event) => event.stopPropagation(),
    },
  });
}

/**
 * The icon button, as a part.
 *
 * One rule, and it is the reason this exists: **the glyph is a fraction of
 * its control box.** `core/dom.js icon()` writes `width`/`height` attributes
 * in raw pixels, and only the thermostat ever sized `.hd-iconbtn svg` in CSS
 * — which is why the same transport button reads 54.5 % of its box on the
 * kitchen wall and 32.4 % on the desk, where `--hd-scale` is 1.4667 and the
 * button grew while its glyph did not. On SVG2 `width`/`height` are
 * presentation attributes, so a CSS `inline-size` beats them; this part drops
 * them outright rather than relying on that, and `parts/icon-button.css`
 * sizes the glyph with `calc(var(--hd-glyph-ratio) * var(--hd-control))`.
 *
 * Not `calc(… * 100%)`: a percentage resolves against the CONTENT box, and
 * one fixed pixel of border from any other sheet then makes the ratio drift
 * across densities again — measured, 0.500 on the wall against 0.506 on the
 * desk. The consequence to know before adopting: **`--hd-control` is the box
 * authority.** A consumer that overrides `inline-size` directly without
 * re-setting `--hd-control` gets a glyph out of proportion to the box it
 * drew. Size the button by the token, or re-derive the rule.
 *
 * The second rule is the touch floor: the box is `var(--hd-control-…)`, which
 * is `max(var(--hd-touch-min), …)` — a floor, never a `clamp()` lower bound,
 * because the server writes `--hd-touch-min` in absolute pixels (52 on the
 * walls, 74 on the desk) and a clamp's lower bound loses to its upper one.
 *
 * It keeps the class `hd-iconbtn` deliberately: every existing rule, every
 * `design-rules.test.js` literal pin and `motion.css`'s press/low-tier/
 * reduced-motion block already name it, so a consumer switching over in batch
 * 1b keeps its press, its focus ring and its motion behaviour. It does NOT
 * keep its shape: the part declares its own border, radius and background at
 * a specificity that wins, so that the shape it renders today survives
 * buttons.css's retirement unchanged. That swap is visible in the commit that
 * makes it and measured by `e2e/parts.spec.mjs`, which is the trade — a
 * change you can see beats one that arrives on the glass a batch later.
 * Behaviour matches the legacy function above exactly — both `click` and
 * `pointerdown` stop propagation, because the tile underneath has its own tap
 * action — so the swap is a swap.
 *
 * @param {object} options
 * @returns {{root: HTMLButtonElement, setGlyph: Function, setLabel: Function,
 *   setPressed: Function, setDisabled: Function, setBusy: Function}}
 */
export function IconButton({
  label = '',
  path = '',
  size = 'md',
  variant = 'quiet',
  onClick = null,
  pressed = null,
  disabled = false,
  stopPropagation = true,
} = {}) {
  const glyph = iconEl(path);
  // The whole mechanism. `icon()` writes these in pixels; a part that kept
  // them would be the bug it exists to fix.
  glyph.removeAttribute('width');
  glyph.removeAttribute('height');
  const shape = glyph.querySelector('path');
  const name = el('span', { class: 'hd-iconbtn__label', text: label });

  const root = el('button', {
    class: ['hd-iconbtn'],
    attrs: {
      type: 'button',
      'data-part': 'icon-button',
      'data-size': size,
      'data-variant': variant,
      'aria-label': label,
      title: label,
    },
    children: [glyph, name],
    on: {
      click: (event) => {
        if (stopPropagation) event.stopPropagation();
        onClick?.(event);
      },
      pointerdown: (event) => {
        if (stopPropagation) event.stopPropagation();
      },
    },
  });

  const setPressed = (value) => {
    if (value === null || value === undefined) root.removeAttribute('aria-pressed');
    else root.setAttribute('aria-pressed', value ? 'true' : 'false');
  };
  const setLabel = (text) => {
    const value = String(text ?? '');
    name.textContent = value;
    root.setAttribute('aria-label', value);
    root.setAttribute('title', value);
  };
  const setDisabled = (value) => { root.disabled = Boolean(value); };

  setPressed(pressed);
  setDisabled(disabled);

  return {
    root,
    /** Swaps the drawn path in place; the node, and its drawing mode, stay. */
    setGlyph(next) {
      const d = next !== null && typeof next === 'object'
        ? (typeof next.d === 'string' ? next.d : '')
        : (typeof next === 'string' ? next : '');
      shape?.setAttribute('d', d);
    },
    setLabel,
    setPressed,
    setDisabled,
    /** `aria-busy` is what `tile/states.css:18-70` already styles. */
    setBusy(value) {
      if (value) root.setAttribute('aria-busy', 'true');
      else root.removeAttribute('aria-busy');
    },
  };
}
