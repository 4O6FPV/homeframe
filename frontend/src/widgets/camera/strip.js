/**
 * Camera — the event strip's poller: whether the tile keeps a strip, fetching
 * and re-fetching Frigate's events, and painting them on either surface.
 * Installed onto the tile by `renderCamera`.
 */

import { restingInterval } from '../../core/rest.js';
import { renderEvents } from './events.js';
import { eventsBucket } from './memory.js';
import { EVENTS_FETCH_LIMIT, EVENTS_INTERVAL_MS } from './timing.js';

export function installStrip(t) {
  const { state, live, events } = t;

  const renderStrip = () =>
    renderEvents(events, state.events, live(), {
      expanded: state.expanded,
      onSelect: t.selectEvent,
    });

  /**
   * Does the *tile* keep an event strip? Only the tile asks: the expanded
   * view shows events unconditionally. `show_events: false` used to kill
   * both surfaces at once — the container was never mounted and loadEvents
   * refused to run — so turning the strip off on the Cameras tab also
   * emptied the full-screen view, when the request was the opposite split:
   * "on the main camera tab just show the cameras", events on the large
   * view only.
   */
  const stripEnabled = () => live().config?.show_events !== false;

  const loadEvents = async () => {
    // The strip config gates the tile only; an expanded camera loads its
    // events whatever the tile was told.
    if (state.destroyed || (!stripEnabled() && !state.expanded)) return;
    try {
      const recent = await live().frigate.getEvents(state.cameraName, EVENTS_FETCH_LIMIT);
      state.events = recent ?? [];
      eventsBucket(live().frigate)?.set(state.cameraName, state.events);
      renderStrip();
    } catch {
      /* events are supplementary; their absence is not an error state */
    }
  };

  /** Fetch now and keep fetching — the strip's poller, on either surface. */
  const startEvents = () => {
    stopEvents();
    events.hidden = false;
    // The previous mount's strip, painted before the fetch answers — stale
    // events beat an empty strip popping in, same doctrine as the poster.
    const remembered = eventsBucket(live().frigate)?.get(state.cameraName);
    if (!state.events.length && remembered?.length) {
      state.events = remembered;
      renderStrip();
    }
    loadEvents();
    /* A resting wall still ran this fetch every thirty seconds all night —
     * nine tiles of Frigate queries, decoding fresh thumbnails into a black
     * screen ("hidden is not stopped"). `restingInterval` skips ticks under
     * the saver and repays one on wake, the same way the calendar and
     * energy loaders already do; the immediate load above stays, because
     * the interval's first tick only comes one whole period in. */
    state.eventsTimer = restingInterval(loadEvents, EVENTS_INTERVAL_MS);
  };
  const stopEvents = () => {
    // The stop function restingInterval returned — it clears the interval
    // AND the wake subscription, where a bare clearInterval would leave a
    // wake listener refreshing a strip that no longer polls.
    state.eventsTimer?.();
    state.eventsTimer = null;
  };

  Object.assign(t, { renderStrip, stripEnabled, loadEvents, startEvents, stopEvents });
}
