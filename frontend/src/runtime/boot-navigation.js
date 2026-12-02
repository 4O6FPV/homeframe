/**
 * Moving about (runtime/index.js, `bootRuntime`): the mount gate, the activity
 * clock and what waits on it (reloads, a server-driven screen change, building
 * the pages nobody has visited yet), the page kept for a reload, and navigation.
 */

import { createActivity } from '../core/activity.js';
import { createReloader } from '../core/reload.js';
import { getSurfaceManager } from '../core/surface-manager.js';
import { closeAllDetails } from '../detail/screen.js';
import { createMountGate } from './mountgate.js';
import { withBase } from '../core/base.js';
import { noteWander } from './home-wander.js';

/** Wires navigation and the activity clock onto the boot's shared `rt` (runtime/index.js). */
export function wireNavigation(rt) {
  const { connection, renderer, dashboardId } = rt;

  // Everything below that remounts the board on a state edge goes through
  // this, so a batch arriving mid-tap cannot pull the button out from under
  // the finger.
  // The one arbiter of what is in front (core/surface-manager.js): its idea of
  // "somebody is mid-task" holds remounts and reloads too.
  const surfaces = getSurfaceManager();

  /* Is somebody using the panel (core/activity.js). First user: building the
   * pages nobody has visited yet, one at a time, once the panel has been left
   * alone for a few seconds — so the first visit to the Cameras page is a
   * flip like every later one rather than six tiles starting from black.
   * Each build is ~a frame's work on a Pi 5 and never runs under a finger. */
  const activity = createActivity(document, { busy: () => surfaces.busy() });
  /* The mount gate asks the same clock: something open holds a remount only
   * while somebody is at it (touched in the last few minutes, or typing), not
   * for as long as a screen happens to be left open. */
  const mountGate = createMountGate(document, {
    busy: () => activity.inTask(),
    onFree: (fn) => surfaces.onChange(() => { if (!surfaces.busy()) fn(); }),
  });
  // Every reload goes through here: idle-gated, jittered when house-wide,
  // and refused when it would be the fourth in ten minutes (core/reload.js).
  const reloader = createReloader({ activity });
  /* A server-driven screen change waits for the panel to be free, like a
   * reload. Somebody mid-way through a thermostat does not get yanked to
   * another board because a rule fired; an `urgent` directive (the doorbell
   * putting the porch camera up) is the exception and goes straight through. */
  /* The server's idle clock hears every input, not only the tap that wakes
   * the saver. It used to learn of use from service calls and the agent's
   * 30 s report — so reading a detail screen, flicking between tabs, or any
   * use of the tablet (no agent there at all) let the screensaver come down
   * on somebody mid-use. At most one message per 15 s. */
  const ACTIVITY_REPORT_MS = 15_000;
  let reportedAt = -Infinity;
  for (const type of ['pointerdown', 'keydown', 'wheel']) {
    document.addEventListener(type, () => {
      const t = Date.now();
      if (t - reportedAt < ACTIVITY_REPORT_MS) return;
      reportedAt = t;
      connection.noteActivity?.();
    }, { capture: true, passive: true });
  }
  const SWITCH_QUIET_MS = 90_000;
  const whenFree = (key, directive, fn) => {
    if (directive?.urgent) fn();
    else activity.whenIdle(key, fn, { quietMs: SWITCH_QUIET_MS, maxWaitMs: 30 * 60 * 1000 });
  };
  const PREBUILD_QUIET_MS = 4000;
  const prebuildNext = () => {
    activity.whenIdle('prebuild', () => {
      const next = connection.dashboard?.pages?.find((page) => !renderer.hasPage(page.id));
      if (next && renderer.prebuild(next.id, connection.states)) prebuildNext();
    }, { quietMs: PREBUILD_QUIET_MS });
  };
  /* Where you were, kept for a reload. A deploy, a recovery or the reloader
   * used to land every panel back on its first page — the recipe you were
   * halfway down, gone. The page is written to localStorage (read by
   * main.js on boot, honored for 10 minutes) and to the URL, so the kiosk's
   * own reload keeps it too. */
  const rememberPage = () => {
    const page = renderer.pageId;
    if (!page || !dashboardId) return;
    try {
      localStorage.setItem(`hd.page.${dashboardId}`, JSON.stringify({ page, at: Date.now() }));
    } catch {
      // Storage blocked: the URL still carries it.
    }
    try {
      const url = new URL(window.location.href);
      if (url.searchParams.get('page') !== page) {
        url.searchParams.set('page', page);
        window.history.replaceState(window.history.state, '', url);
      }
    } catch {
      // jsdom or an odd location: nothing to keep in sync.
    }
  };
  renderer.afterMount = () => {
    rememberPage();
    prebuildNext();
  };
  function navigateTo(target) {
    const page = connection.dashboard?.pages?.find((candidate) => candidate.id === target);
    if (page) {
      // A navigation means "leave", not "back": every open screen goes, or
      // the panel lands on the new page with the old page's light detail
      // still over it.
      closeAllDetails();
      renderer.mount(connection.dashboard, connection.profile, connection.states, page.id);
      return;
    }
    // Not a page on this dashboard: treat it as another dashboard. A person
    // tapped through to it, so a quiet spell brings the screen back to this
    // one (runtime/home-return.js).
    noteWander(dashboardId);
    window.location.assign(withBase(`/dashboards/${encodeURIComponent(target)}`));
  }

  Object.assign(rt, { mountGate, activity, reloader, whenFree, navigateTo, surfaces });
}
