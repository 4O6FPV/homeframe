/**
 * Drag to set a level.
 *
 * The gesture is shared by the light tile and the group tile, so a bug here is
 * a bug on every card you can drag. It had no tests until a real one turned up
 * on the kitchen panel: dragging the blinds produced a flood of timeouts and a
 * blind that eventually moved, while the lights were fine.
 *
 * That difference is the thing these protect. A dimmer wants every intermediate
 * value — the light following your thumb is the point. A blind is a motor:
 * every `set_cover_position` interrupts the travel already under way and does
 * not return for seconds, so streaming them queues a dozen cancelled journeys
 * against a ten-second request timeout. Mechanical things commit on release.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';

import { attachDragLevel, DRAG_THRESHOLD_PX } from './dragcontrol.js';

/** An element with a real box, since jsdom gives everything zero size. */
function box() {
  const element = document.createElement('div');
  element.getBoundingClientRect = () => ({
    left: 0, top: 0, width: 200, height: 200, right: 200, bottom: 200, x: 0, y: 0,
  });
  document.body.append(element);
  return element;
}

function pointer(element, type, { x = 100, y = 100 } = {}) {
  const event = new MouseEvent(type, { bubbles: true, cancelable: true });
  Object.defineProperty(event, 'clientX', { value: x });
  Object.defineProperty(event, 'clientY', { value: y });
  Object.defineProperty(event, 'pointerId', { value: 1 });
  element.dispatchEvent(event);
}

/** Press, move through each point, and optionally lift. */
function drag(element, points, { release = false } = {}) {
  pointer(element, 'pointerdown', points[0]);
  for (const point of points.slice(1)) pointer(element, 'pointermove', point);
  if (release) pointer(element, 'pointerup', points[points.length - 1]);
}

const options = (extra = {}) => ({
  read: () => 50,
  onPreview: () => {},
  onCommit: () => {},
  ...extra,
});

beforeEach(() => {
  document.body.replaceChildren();
  vi.useRealTimers();
});

describe('telling a drag from a tap', () => {
  it('ignores a movement too small to be deliberate', () => {
    // A finger never lands perfectly still, and treating two pixels of wobble
    // as a drag turns every tap into a brightness change.
    const onPreview = vi.fn();
    const element = box();
    attachDragLevel(element, options({ onPreview }));

    drag(element, [{ y: 100 }, { y: 100 - (DRAG_THRESHOLD_PX - 2) }]);
    expect(onPreview).not.toHaveBeenCalled();
  });

  it('engages at exactly the threshold — the same pixel the tap refuses', () => {
    // The shared boundary (see actions.test.js): >= DRAG_THRESHOLD_PX is a
    // drag on both layers, so no distance exists where both fire.
    const onPreview = vi.fn();
    const element = box();
    attachDragLevel(element, options({ onPreview }));

    drag(element, [{ y: 100 }, { y: 100 - DRAG_THRESHOLD_PX }]);
    expect(onPreview).toHaveBeenCalled();
  });

  it('marks the card as being adjusted once it is a drag', () => {
    // The meter grows under the finger: a 10px bar is right for reading across
    // a room and wrong for setting at 40cm, where your fingertip covers it.
    const element = box();
    attachDragLevel(element, options());

    drag(element, [{ y: 100 }, { y: 40 }]);
    expect(element.classList.contains('is-adjusting')).toBe(true);

    pointer(element, 'pointerup', { y: 40 });
    expect(element.classList.contains('is-adjusting')).toBe(false);
  });

  it('does nothing at all when the gesture is disabled', () => {
    const onPreview = vi.fn();
    const element = box();
    attachDragLevel(element, options({ onPreview, enabled: () => false }));

    drag(element, [{ y: 100 }, { y: 20 }]);
    expect(onPreview).not.toHaveBeenCalled();
  });
});

describe('a control for something instant', () => {
  it('streams while the finger moves, which is the point of a dimmer', () => {
    const onCommit = vi.fn();
    const element = box();
    attachDragLevel(element, options({ onCommit }));

    drag(element, [{ y: 100 }, { y: 60 }]);
    expect(onCommit).toHaveBeenCalled();
  });
});

describe('a control for something mechanical', () => {
  it('sends nothing while the finger is moving', () => {
    // What the kitchen actually saw: a flood of timeouts and a blind that moved
    // anyway. The last command won and every one before it was noise that
    // delayed it.
    const onCommit = vi.fn();
    const element = box();
    attachDragLevel(element, options({ onCommit, stream: false }));

    drag(element, [{ y: 100 }, { y: 60 }, { y: 20 }]);
    expect(onCommit).not.toHaveBeenCalled();
  });

  it('sends one command on release, for where the finger left it', () => {
    const onCommit = vi.fn();
    const element = box();
    attachDragLevel(element, options({ onCommit, stream: false }));

    drag(element, [{ y: 100 }, { y: 60 }, { y: 20 }], { release: true });
    expect(onCommit).toHaveBeenCalledTimes(1);
    // 50 to start, dragged 80px up a 200px box — up is more.
    expect(onCommit.mock.calls[0][0]).toBeCloseTo(90, 0);
  });

  it('still previews every move, so the card follows the finger', () => {
    // Not sending is not the same as not responding. The card has to show
    // where the blind will end up while you are still choosing it.
    const onPreview = vi.fn();
    const element = box();
    attachDragLevel(element, options({ onPreview, stream: false }));

    drag(element, [{ y: 100 }, { y: 60 }, { y: 20 }]);
    expect(onPreview.mock.calls.length).toBeGreaterThan(1);
  });

  it('sends nothing at all if the gesture is cancelled', () => {
    // A cancelled pointer is a finger that slid off the screen or a system
    // gesture taking over. Committing then would move a blind the person was
    // in the middle of deciding against.
    const onCommit = vi.fn();
    const element = box();
    attachDragLevel(element, options({ onCommit, stream: false }));

    drag(element, [{ y: 100 }, { y: 20 }]);
    pointer(element, 'pointercancel', { y: 20 });
    expect(onCommit).not.toHaveBeenCalled();
  });
});
