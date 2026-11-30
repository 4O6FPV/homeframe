/**
 * Every part, twice: once at the wall's density and once at the desk's.
 *
 * The parts library promises properties that only a layout engine can
 * confirm — a glyph that is a percentage of its box, a control on the touch
 * floor, a ring that draws the sweep it declares. jsdom can see none of them (it has no computed
 * values and no line boxes), so they are mounted here and measured in
 * `parts.spec.mjs`.
 */

import { IconButton } from '../../src/parts/icon-button.js';
import { Ring } from '../../src/parts/ring.js';
import { ICONS } from '../../src/core/icons.js';

const row = (...nodes) => {
  const wrap = document.createElement('div');
  wrap.className = 'row';
  for (const node of nodes) {
    const cell = document.createElement('div');
    cell.className = 'cell';
    cell.append(node);
    wrap.append(cell);
  }
  return wrap;
};

function mountStage(stage) {
  for (const size of ['sm', 'md', 'lg']) {
    const button = IconButton({ label: `Play ${size}`, path: ICONS.play, size });
    stage.append(button.root);
  }
  // The accent variant, mounted because its ink is the one thing in this
  // group a reader cannot check: `var(--hd-on-accent, #fff)` looked like a
  // token and was white, and only a computed colour says so.
  stage.append(IconButton({
    label: 'Play accent', path: ICONS.play, size: 'md', variant: 'accent',
  }).root);

  const ring = Ring({ caption: '68' });
  ring.set(0.5);
  // A second ring with a rim the token does not give, so "the rim comes from
  // the token" is a statement two different numbers can disagree with.
  const thick = Ring({ caption: '14', stroke: 14 });
  thick.set(0.5);
  stage.append(row(ring.root, thick.root));

  return Promise.resolve();
}

export function mountAll() {
  return Promise.all(
    ['wall', 'desk'].map((id) => mountStage(document.getElementById(id))),
  );
}
