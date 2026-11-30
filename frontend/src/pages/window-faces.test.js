// The window's faces (pages/window-menu.js faceImage): decoded before they are
// placed (UI-STANDARDS MOT-9). Put in still loading, the avatar circle drew
// empty and the face popped in a few frames later (UI audit 2026-11-27).
import { afterEach, describe, expect, it } from 'vitest';

const proto = HTMLImageElement.prototype;
const had = Object.prototype.hasOwnProperty.call(proto, 'decode');
const before = proto.decode;

afterEach(() => {
  if (had) proto.decode = before;
  else delete proto.decode;
  document.body.replaceChildren();
});

describe('a face in the quiet row', () => {
  it('holds the initial until the picture is decoded, then trades it in place', async () => {
    let done;
    proto.decode = () => new Promise((resolve) => { done = resolve; });
    const { default: widget } = await import('./window.js');
    const root = widget.render({
      states: {
        'person.alex': { state: 'home', attributes: { friendly_name: 'Alex', entity_picture: '/local/alex-face.png' } },
      },
      config: { tiles: [], people: { entities: ['person.alex'] } },
      api: {}, callService: () => {},
    });
    document.body.append(root);
    const face = root.querySelector('.hd-win__face');
    expect(face.querySelector('img')).toBeNull();
    expect(face.textContent).toContain('A');
    done();
    for (let i = 0; i < 4; i += 1) await Promise.resolve();
    expect(face.querySelector('img')).not.toBeNull();
    root._destroy();
  });
});
