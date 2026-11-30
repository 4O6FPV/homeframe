/**
 * `IconButton`, and the one thing it must differ from the legacy builder in.
 *
 * The parity block is the point: batch 1b swaps the cover's verbs, the media
 * tile's transport and the dock onto this part, and a swap that changed
 * behaviour would be a redesign nobody asked for. So every field is compared
 * against the function it replaces, in this same file, and the single
 * difference is asserted rather than tolerated.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';

import { IconButton, iconButton } from './icon-button.js';
import { ICONS } from '../core/icons.js';

const PATH = ICONS.play;

/** The set holds both `{d, stroke: true}` outlines and bare path strings. */
const dOf = (glyph) => (glyph !== null && typeof glyph === 'object' ? glyph.d : glyph);

beforeEach(() => { document.body.replaceChildren(); });

describe('IconButton — the shape', () => {
  it('is a button carrying hd-iconbtn and its data-part', () => {
    const { root } = IconButton({ label: 'Play', path: PATH });
    expect(root.tagName).toBe('BUTTON');
    expect(root.classList.contains('hd-iconbtn')).toBe(true);
    expect(root.getAttribute('data-part')).toBe('icon-button');
    expect(root.getAttribute('type')).toBe('button');
  });

  it('stamps the size and the variant for CSS to read', () => {
    const { root } = IconButton({ label: 'Play', path: PATH, size: 'lg', variant: 'accent' });
    expect(root.getAttribute('data-size')).toBe('lg');
    expect(root.getAttribute('data-variant')).toBe('accent');
    expect(IconButton({ label: 'x', path: PATH }).root.getAttribute('data-size')).toBe('md');
    expect(IconButton({ label: 'x', path: PATH }).root.getAttribute('data-variant')).toBe('quiet');
  });

  it('names itself three ways: aria-label, title and a hidden label span', () => {
    const { root } = IconButton({ label: 'Play', path: PATH });
    expect(root.getAttribute('aria-label')).toBe('Play');
    expect(root.getAttribute('title')).toBe('Play');
    const label = root.querySelector('.hd-iconbtn__label');
    expect(label).not.toBeNull();
    expect(label.textContent).toBe('Play');
  });

  it('gives its glyph NO width and NO height attribute', () => {
    // The whole reason this part exists. `core/dom.js icon()` writes both in
    // raw pixels, which is why the same button reads 54.5% of its box on the
    // kitchen wall and 32.4% on the desk. CSS sizes it now.
    const svg = IconButton({ label: 'Play', path: PATH }).root.querySelector('svg');
    expect(svg.hasAttribute('width')).toBe(false);
    expect(svg.hasAttribute('height')).toBe(false);
    expect(svg.getAttribute('viewBox')).toBe('0 0 24 24');
  });
});

describe('IconButton — the behaviour', () => {
  it('fires onClick and stops the tile underneath from hearing it', () => {
    const onClick = vi.fn();
    const { root } = IconButton({ label: 'Play', path: PATH, onClick });
    document.body.append(root);
    const heard = vi.fn();
    document.body.addEventListener('click', heard);

    root.dispatchEvent(new window.MouseEvent('click', { bubbles: true }));
    expect(onClick).toHaveBeenCalledTimes(1);
    expect(heard).not.toHaveBeenCalled();
  });

  it('stops pointerdown too, and does not treat it as a press', () => {
    const onClick = vi.fn();
    const { root } = IconButton({ label: 'Play', path: PATH, onClick });
    document.body.append(root);
    const heard = vi.fn();
    document.body.addEventListener('pointerdown', heard);

    root.dispatchEvent(new window.Event('pointerdown', { bubbles: true }));
    expect(heard).not.toHaveBeenCalled();
    expect(onClick).not.toHaveBeenCalled();
  });

  it('lets a caller opt out of stopping propagation', () => {
    const { root } = IconButton({ label: 'Play', path: PATH, stopPropagation: false });
    document.body.append(root);
    const heard = vi.fn();
    document.body.addEventListener('click', heard);
    root.dispatchEvent(new window.MouseEvent('click', { bubbles: true }));
    expect(heard).toHaveBeenCalledTimes(1);
  });
});

describe('IconButton — the setters', () => {
  it('swaps the glyph in place rather than rebuilding the node', () => {
    const button = IconButton({ label: 'Play', path: PATH });
    const before = button.root.querySelector('path');
    button.setGlyph(ICONS.pause);
    const after = button.root.querySelector('path');
    expect(after).toBe(before);
    // Half the icon set is `{d, stroke: true}` — the v2 outline language —
    // and the other half a bare path string. `setGlyph` takes either and
    // writes the geometry, which is the only part that can be swapped in
    // place: the drawing mode is set on the node at build time.
    expect(after.getAttribute('d')).toBe(dOf(ICONS.pause));
    expect(after.getAttribute('d')).not.toBe(dOf(PATH));
  });

  it('takes a bare path string as readily as an outline object', () => {
    const button = IconButton({ label: 'Play', path: PATH });
    button.setGlyph('M1 1h2');
    expect(button.root.querySelector('path').getAttribute('d')).toBe('M1 1h2');
    button.setGlyph(null);
    expect(button.root.querySelector('path').getAttribute('d')).toBe('');
  });

  it('renames all three places at once', () => {
    const button = IconButton({ label: 'Play', path: PATH });
    button.setLabel('Pause');
    expect(button.root.getAttribute('aria-label')).toBe('Pause');
    expect(button.root.getAttribute('title')).toBe('Pause');
    expect(button.root.querySelector('.hd-iconbtn__label').textContent).toBe('Pause');
  });

  it('writes aria-pressed, and removes it for null', () => {
    const button = IconButton({ label: 'Shuffle', path: PATH, pressed: false });
    expect(button.root.getAttribute('aria-pressed')).toBe('false');
    button.setPressed(true);
    expect(button.root.getAttribute('aria-pressed')).toBe('true');
    button.setPressed(null);
    expect(button.root.hasAttribute('aria-pressed')).toBe(false);
  });

  it('writes aria-busy, which tile/states.css already styles', () => {
    const button = IconButton({ label: 'Play', path: PATH });
    expect(button.root.hasAttribute('aria-busy')).toBe(false);
    button.setBusy(true);
    expect(button.root.getAttribute('aria-busy')).toBe('true');
    button.setBusy(false);
    expect(button.root.hasAttribute('aria-busy')).toBe(false);
  });

  it('disables and re-enables', () => {
    const button = IconButton({ label: 'Play', path: PATH, disabled: true });
    expect(button.root.disabled).toBe(true);
    button.setDisabled(false);
    expect(button.root.disabled).toBe(false);
  });
});

describe('parity with the legacy iconButton, field by field', () => {
  // Not `outerHTML`: it cannot match, and a `legacy: true` flag that made it
  // match would defeat the part. Each field the batch-1b swap must preserve
  // is compared on its own, and the one difference is named below.
  const legacy = iconButton('Play', PATH, () => {});
  const part = IconButton({ label: 'Play', path: PATH, onClick: () => {} }).root;

  it('is the same element, with the same class and type', () => {
    expect(part.tagName).toBe(legacy.tagName);
    expect(part.classList.contains('hd-iconbtn')).toBe(legacy.classList.contains('hd-iconbtn'));
    expect(part.getAttribute('type')).toBe(legacy.getAttribute('type'));
  });

  it('names itself the same three ways', () => {
    expect(part.getAttribute('aria-label')).toBe(legacy.getAttribute('aria-label'));
    expect(part.getAttribute('title')).toBe(legacy.getAttribute('title'));
    expect(part.querySelector('.hd-iconbtn__label').textContent)
      .toBe(legacy.querySelector('.hd-iconbtn__label').textContent);
  });

  it('draws the same path, in the same two children', () => {
    expect(part.children.length).toBe(legacy.children.length);
    expect(part.children[0].tagName).toBe(legacy.children[0].tagName);
    expect(part.children[1].tagName).toBe(legacy.children[1].tagName);
    expect(part.querySelector('path').getAttribute('d'))
      .toBe(legacy.querySelector('path').getAttribute('d'));
  });

  it('stops the same two events', () => {
    for (const [name, make] of [
      ['click', () => new window.MouseEvent('click', { bubbles: true })],
      ['pointerdown', () => new window.Event('pointerdown', { bubbles: true })],
    ]) {
      for (const node of [legacy, part]) {
        document.body.replaceChildren(node);
        const heard = vi.fn();
        document.body.addEventListener(name, heard);
        node.dispatchEvent(make());
        document.body.removeEventListener(name, heard);
        expect(heard, `${name}`).not.toHaveBeenCalled();
      }
    }
  });

  it('DIFFERS in exactly one way: the part sizes its glyph in CSS', () => {
    // The legacy builder writes width="24" height="24" in pixels; the part
    // writes neither, so `parts/icon-button.css` can make the glyph a
    // percentage of the box. This is the regression the part exists to end.
    const old = legacy.querySelector('svg');
    const now = part.querySelector('svg');
    expect(old.getAttribute('width')).toBe('24');
    expect(old.getAttribute('height')).toBe('24');
    expect(now.hasAttribute('width')).toBe(false);
    expect(now.hasAttribute('height')).toBe(false);
  });
});
