/**
 * One setting for every test that waits on the UI.
 *
 * Testing Library's `findBy…`/`waitFor` give up after one second. The full
 * suite runs ~150 files in parallel forks, and on this machine an admin screen's
 * second round trip (re-reading a list after an action) intermittently lands
 * just past that — the TVs list failed at 1.18 s and passed every time alone.
 * The product had no race; the clock was too tight for a loaded box. Five
 * seconds still fails fast on a real hang.
 */
import { configure } from '@testing-library/dom';
import { beforeEach } from 'vitest';
import { resetClock } from './test-clock.js';

configure({ asyncUtilTimeout: 5000 });

/* Every test starts at the suite's instant, not the server's: see test-clock.js.
 * Registered first, so a file's own beforeEach can pin another time over it. */
beforeEach(() => resetClock());

/*
 * What jsdom lacks and Radix's popovers (the row "More…" menus) call: a size
 * observer and pointer capture. Stubs, not fakes — no test asserts on them.
 */
if (typeof window !== 'undefined') {
  window.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
  Element.prototype.hasPointerCapture ??= () => false;
  Element.prototype.releasePointerCapture ??= () => {};
  Element.prototype.scrollIntoView ??= () => {};
}
