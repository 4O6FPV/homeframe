/**
 * Live presence switching, from the page's side of the wire.
 *
 * The backend promises to aim `presence_reroute` only at viewer keys, but a
 * promise on the other end of a socket is not a property of this code — so
 * the guards are asserted here, on the module that holds them: a wall stays
 * deaf whatever arrives, a phone goes back to `/panel` rather than trusting
 * the directive's own id, and the two entrances (directive and pocket-resume)
 * can never add up to two navigations.
 *
 * The gate is a pass-through in these tests; that a real finger actually
 * defers the navigation is proved in boot.test.js, where the directive runs
 * through the real socket handler and the real document.
 */

import { describe, expect, it, vi } from 'vitest';

import {
  RESUME_MIN_HIDDEN_MS,
  createPresenceReroute,
  isViewerSession,
  takeArrival,
  waitingLine,
} from './reroute.js';

/**
 * A document that can be pocketed. Only what the module reads: the visibility
 * state and the event; a private target per test keeps one test's hiding out
 * of another test's controller.
 */
function fakeDoc(state = 'visible') {
  const target = new EventTarget();
  return {
    visibilityState: state,
    addEventListener: target.addEventListener.bind(target),
    dispatchEvent: target.dispatchEvent.bind(target),
    hide() {
      this.visibilityState = 'hidden';
      this.dispatchEvent(new Event('visibilitychange'));
    },
    show() {
      this.visibilityState = 'visible';
      this.dispatchEvent(new Event('visibilitychange'));
    },
  };
}

/** A controller with every collaborator observable and a steerable clock. */
function build(overrides = {}) {
  const doc = overrides.doc ?? fakeDoc();
  const clock = { now: 0 };
  const navigate = vi.fn();
  const replace = vi.fn();
  const controller = createPresenceReroute({
    viewer: true,
    held: () => true,
    showing: 'phone',
    gate: { run: (_reason, fn) => fn() },
    navigate,
    replace,
    now: () => clock.now,
    doc,
    ...overrides,
  });
  return { controller, doc, clock, navigate, replace };
}

describe('isViewerSession', () => {
  it('a kiosk is identified by the panel_id the server injected for it', () => {
    // Exactly what api/runtime.py writes into the config blob for a
    // device-token load — the marker that must keep every wall out.
    expect(isViewerSession({ panelId: 'kitchen-wall', token: null })).toBe(false);
  });

  it('a first boot still carrying ?token= is a kiosk before the cookie exists', () => {
    expect(isViewerSession({ panelId: null, token: 'a-device-token' })).toBe(false);
  });

  it('a session load — panel_id null, no token — is a viewer', () => {
    // The server writes `"panel_id": null` for session loads; a phone has no
    // marker at all, and the absence is the identity.
    expect(isViewerSession({ panelId: null, token: null })).toBe(true);
    expect(isViewerSession({})).toBe(true);
  });
});

describe('the presence_reroute directive', () => {
  it('sends a viewer back to /panel, never to the directive’s own id', () => {
    const { controller, navigate } = build();
    controller.onDirective({ type: 'presence_reroute', dashboard_id: 'phone-home' });
    // The server re-resolves at /panel; a runtime that navigated to
    // `/dashboards/phone-home` would be a second resolver.
    expect(navigate.mock.calls).toEqual([['/panel']]);
  });

  it('is ignored entirely on a wall, whatever the server sends', () => {
    const { controller, navigate, replace } = build({ viewer: false });
    controller.onDirective({ type: 'presence_reroute', dashboard_id: 'phone-home' });
    expect(navigate).not.toHaveBeenCalled();
    expect(replace).not.toHaveBeenCalled();
  });

  it('a page already showing the resolved board drops it', () => {
    // The reconnect window: the watcher compared against a socket this page
    // has since replaced. Navigating would send the phone in a circle.
    const { controller, navigate } = build({ showing: 'phone-home' });
    controller.onDirective({ type: 'presence_reroute', dashboard_id: 'phone-home' });
    expect(navigate).not.toHaveBeenCalled();
  });

  it('a second directive cannot navigate a page that is already leaving', () => {
    const { controller, navigate } = build();
    controller.onDirective({ type: 'presence_reroute', dashboard_id: 'phone-home' });
    controller.onDirective({ type: 'presence_reroute', dashboard_id: 'phone' });
    expect(navigate).toHaveBeenCalledTimes(1);
  });
});

describe('surfacing after time in a pocket', () => {
  it('a short hide is a tab switch, not a commute', () => {
    const { doc, clock, replace } = build();
    doc.hide();
    clock.now += RESUME_MIN_HIDDEN_MS - 1;
    doc.show();
    expect(replace).not.toHaveBeenCalled();
  });

  it('a long hide re-resolves through /panel, without growing history', () => {
    const { doc, clock, replace, navigate } = build();
    doc.hide();
    clock.now += RESUME_MIN_HIDDEN_MS;
    doc.show();
    // `replace`, so the back gesture cannot return to the stale board.
    expect(replace.mock.calls).toEqual([['/panel']]);
    expect(navigate).not.toHaveBeenCalled();
  });

  it('a document born hidden counts its absence from birth', () => {
    // A browser restoring tabs in the background: hidden before any
    // visibilitychange this controller could have seen.
    const { doc, clock, replace } = build({ doc: fakeDoc('hidden') });
    clock.now += RESUME_MIN_HIDDEN_MS;
    doc.show();
    expect(replace.mock.calls).toEqual([['/panel']]);
  });

  it('never fires on a profile that is not in a hand', () => {
    // A desk browser's tab going to the back for an hour is not a commute,
    // and a wall profile never hides at all — neither may be navigated.
    const { doc, clock, replace } = build({ held: () => false });
    doc.hide();
    clock.now += RESUME_MIN_HIDDEN_MS * 2;
    doc.show();
    expect(replace).not.toHaveBeenCalled();
  });

  it('never fires on a wall, however long the hide', () => {
    const { doc, clock, replace } = build({ viewer: false });
    doc.hide();
    clock.now += RESUME_MIN_HIDDEN_MS * 2;
    doc.show();
    expect(replace).not.toHaveBeenCalled();
  });

  it('reads the profile at resume, not at construction', () => {
    // The profile arrives over `hello`; a phone hidden since before its first
    // hello must still be recognised as held when it surfaces.
    let deviceClass = null;
    const { doc, clock, replace } = build({ held: () => deviceClass === 'phone' });
    doc.hide();
    deviceClass = 'phone';
    clock.now += RESUME_MIN_HIDDEN_MS;
    doc.show();
    expect(replace.mock.calls).toEqual([['/panel']]);
  });
});

describe('the shared latch', () => {
  it('a directive that already fired keeps the resume check quiet', () => {
    // The pocket case where the reconnect wins the race: the socket comes
    // back, the watcher reroutes, and then visibility catches up. One
    // navigation, not one per entrance.
    const { controller, doc, clock, navigate, replace } = build();
    doc.hide();
    clock.now += RESUME_MIN_HIDDEN_MS;
    controller.onDirective({ type: 'presence_reroute', dashboard_id: 'phone-home' });
    doc.show();
    expect(navigate.mock.calls).toEqual([['/panel']]);
    expect(replace).not.toHaveBeenCalled();
  });

  it('a resume that already fired keeps a late directive quiet', () => {
    const { controller, doc, clock, navigate, replace } = build();
    doc.hide();
    clock.now += RESUME_MIN_HIDDEN_MS;
    doc.show();
    controller.onDirective({ type: 'presence_reroute', dashboard_id: 'phone-home' });
    expect(replace.mock.calls).toEqual([['/panel']]);
    expect(navigate).not.toHaveBeenCalled();
  });

  it('a hide with no consequence does not spend the latch', () => {
    // Short hides and not-held resumes must leave the latch untouched, or a
    // morning of tab switches would eat the one navigation the day gets.
    const { controller, doc, clock, navigate } = build();
    doc.hide();
    clock.now += 1000;
    doc.show();
    controller.onDirective({ type: 'presence_reroute', dashboard_id: 'phone-home' });
    expect(navigate.mock.calls).toEqual([['/panel']]);
  });
});

/** A sheet that can be opened and closed, with the watcher the boot wires. */
function fakeSheets(open = false) {
  const listeners = new Set();
  return {
    open,
    busy() { return this.open; },
    watch: (changed) => {
      listeners.add(changed);
      return () => listeners.delete(changed);
    },
    nudge() {
      for (const changed of [...listeners]) changed();
    },
    close() {
      this.open = false;
      this.nudge();
    },
    get watching() { return listeners.size; },
  };
}

/** sessionStorage, as much of it as the module touches. */
function fakeStorage() {
  const data = new Map();
  return {
    getItem: (key) => (data.has(key) ? data.get(key) : null),
    setItem: (key, value) => data.set(key, String(value)),
    removeItem: (key) => data.delete(key),
  };
}

describe('a sheet in use (TCH-7)', () => {
  it('waits for the sheet to close, saying why, then moves once', () => {
    const sheets = fakeSheets(true);
    const note = vi.fn();
    const { controller, navigate } = build({
      busy: () => sheets.busy(), watchBusy: sheets.watch, note,
    });
    controller.onDirective({ type: 'presence_reroute', dashboard_id: 'phone-away', why: 'away' });
    expect(navigate).not.toHaveBeenCalled();
    expect(note.mock.calls).toEqual([[waitingLine('away')]]);
    expect(note.mock.calls[0][0]).toMatch(/left home/);

    sheets.close();
    expect(navigate.mock.calls).toEqual([['/panel']]);
    expect(sheets.watching).toBe(0);
  });

  it('a change that leaves a sheet open keeps waiting', () => {
    const sheets = fakeSheets(true);
    const { controller, navigate } = build({ busy: () => sheets.busy(), watchBusy: sheets.watch });
    controller.onDirective({ type: 'presence_reroute', dashboard_id: 'phone-away' });
    sheets.nudge(); // a DOM change with the sheet still up
    expect(navigate).not.toHaveBeenCalled();
  });

  it('the answer coming back to this page calls the wait off', () => {
    // A flap, or a quick return while the camera sheet was still open: the
    // page is already right, so closing the sheet must not move it.
    const sheets = fakeSheets(true);
    const { controller, navigate } = build({
      showing: 'phone-home', busy: () => sheets.busy(), watchBusy: sheets.watch,
    });
    controller.onDirective({ type: 'presence_reroute', dashboard_id: 'phone-away', why: 'away' });
    controller.onDirective({ type: 'presence_reroute', dashboard_id: 'phone-home', why: 'home' });
    sheets.close();
    expect(navigate).not.toHaveBeenCalled();
    expect(sheets.watching).toBe(0);
    // …and a later real move still goes.
    controller.onDirective({ type: 'presence_reroute', dashboard_id: 'phone-away', why: 'away' });
    expect(navigate.mock.calls).toEqual([['/panel']]);
  });

  it('with nothing open it moves at once and says nothing before', () => {
    const note = vi.fn();
    const { controller, navigate } = build({ note });
    controller.onDirective({ type: 'presence_reroute', dashboard_id: 'phone-away', why: 'away' });
    expect(navigate).toHaveBeenCalledTimes(1);
    expect(note).not.toHaveBeenCalled();
  });
});

describe('the line on the page it lands on (ERR-7)', () => {
  it('says why, once', () => {
    const storage = fakeStorage();
    const { controller } = build({ storage });
    controller.onDirective({ type: 'presence_reroute', dashboard_id: 'phone-away', why: 'away' });
    expect(takeArrival(storage, 1000)).toMatch(/away board/);
    expect(takeArrival(storage, 1000)).toBeNull();
  });

  it('says nothing for a move the person’s presence did not make', () => {
    const storage = fakeStorage();
    const { controller } = build({ storage });
    controller.onDirective({ type: 'presence_reroute', dashboard_id: 'phone-other' });
    expect(takeArrival(storage, 0)).toBeNull();
  });

  it('a stale reason does not greet a later load', () => {
    const storage = fakeStorage();
    storage.setItem('hd.reroute', JSON.stringify({ why: 'home', at: 0 }));
    expect(takeArrival(storage, 5 * 60 * 1000)).toBeNull();
  });

  it('survives storage that throws', () => {
    const storage = { getItem: () => { throw new Error('blocked'); } };
    expect(takeArrival(storage, 0)).toBeNull();
  });
});
