/**
 * Panel ↔ backend connection — FR-HA-3/4, FR-R-6, NFR-5.
 *
 * The panel holds no Home Assistant credential and never contacts HA (DESIGN
 * §3). It opens one WebSocket to the backend, receives the dashboard plus the
 * state of exactly its own entities, and sends service calls back up.
 *
 * Offline-first (NFR-5, FR-R-6) is the other half of this file's job. A panel
 * that white-screens because the server rebooted is worse than Lovelace, which
 * is the bar §11½ sets. So the last dashboard and last known states are cached
 * in localStorage and rendered immediately on boot — before the socket is even
 * open — then reconciled when it connects.
 */

import { noteServiceCall } from './interactionlog.js';
import { refusalWords } from './access.js';
import { glassOf } from './arrange.js';
import { FOLLOWS, screenWeather } from './weather-units.js';
import { wsUrl } from '../core/base.js';

/**
 * One shape for a state's timestamps: ISO 8601, as Home Assistant's REST API
 * and every reader here expect (`new Date(...)`, `Date.parse(...)`).
 *
 * The server holds what HA's compressed subscription sends, where
 * `last_changed`/`last_updated` are epoch *seconds* as numbers. Read as
 * milliseconds that is January 1970: the bedside's People page said "Away
 * since Wed" for somebody who left on Thursday (2026-11-26; 1970-01-21 was a
 * Wednesday), and every "since 8:05" showed a weekday. Normalized once, here,
 * as the states arrive, so no widget has to know.
 */
export function normaliseState(state) {
  if (!state || typeof state !== 'object') return state;
  // Homeframe's own weather in this screen's units, when the house left them
  // to the language (#95, core/weather-units.js).
  let out = state.attributes?.[FOLLOWS] ? screenWeather(state) : state;
  for (const key of ['last_changed', 'last_updated', 'last_reported']) {
    const value = state[key];
    if (typeof value === 'number' && Number.isFinite(value)) {
      if (out === state) out = { ...state };
      out[key] = new Date(value * 1000).toISOString();
    }
  }
  return out;
}

const normaliseAll = (states) => {
  const out = {};
  for (const [id, state] of Object.entries(states ?? {})) out[id] = normaliseState(state);
  return out;
};

const RECONNECT_INITIAL_MS = 500;
/* The longest wait between two attempts, before jitter (up to 30% more).
 * Under 5 s with it: a screen says it is back within 5 s of the server
 * coming back (UI-STANDARDS ERR-4). At 15 s the kitchen, cut off for 20 s,
 * still said "Offline since…" 15 s after the server answered (2026-11-27). */
export const RECONNECT_MAX_MS = 3500;
const CACHE_PREFIX = 'hadash.cache.';
const CACHE_VERSION = 1;
/* How long a state edge may sit unwritten. The backend flushes every 50ms, so
 * writing the cache from the state_changed handler meant stringifying the
 * whole ~59KB board up to twenty times a second — synchronous JSON + a
 * localStorage write on the same thread that is trying to paint the change.
 * The cache exists for one reader: a rebooting panel. Five seconds of
 * staleness is invisible to it, and the flush-on-hide below covers the
 * deliberate exits. */
const CACHE_WRITE_DELAY_MS = 5000;
/* How often the panel tells the server what the glass is actually showing.
 * The desk panel sat on its near-black night face all day while every
 * transport-level signal stayed green — uvicorn's protocol pings are answered
 * by Chromium's network process even when the page has stopped executing, so
 * "websocket connected" proves nothing about the glass. An application-level
 * heartbeat carrying the screensaver mode the page is REALLY in is the one
 * signal a wedged page cannot fake, and the server re-sends its directive
 * when the echo disagrees twice running. */
const HEARTBEAT_INTERVAL_MS = 15_000;
/* How long a ping may go unanswered before the socket is treated as dead.
 *
 * A socket can stay OPEN with nothing behind it: the server restarted behind
 * a proxy that kept the connection, Wi-Fi roamed, a NAT forgot it. The panel
 * then shows a confident board that has stopped changing, with no pill at all,
 * until TCP gives up minutes later. The server answers every ping with a pong
 * (panel_ws.py), and any frame at all proves the line is alive, so silence
 * this long after a ping means drop it and reconnect. */
export const PONG_TIMEOUT_MS = 5_000;
/** Sockets refused in a row before the sign-in is asked about, and how often. */
export const AUTH_PROBE_AFTER = 2;
export const AUTH_PROBE_EVERY_MS = 30_000;

export const ConnectionState = {
  CONNECTING: 'connecting',
  CONNECTED: 'connected',
  DISCONNECTED: 'disconnected',
};

export class PanelConnection {
  /**
   * @param {object} options
   * @param {string} options.dashboardId
   * @param {string|null} [options.pageId]
   * @param {Storage} [options.storage]
   */
  constructor({ dashboardId, pageId = null, storage = null, draft = false, as = null } = {}) {
    this.dashboardId = dashboardId;
    this.pageId = pageId;
    // The board editor's draft preview (runtime/preview-pins.js): the socket
    // asks for the draft, and nothing is cached, so the draft never becomes
    // what this browser paints first on a later, ordinary load.
    this.draft = draft;
    // An admin's Preview as (docs/PERMISSIONS.md): the server honors it for an admin only.
    this.as = as;
    this.storage = draft ? null : (storage ?? safeLocalStorage());

    this.state = ConnectionState.DISCONNECTED;
    this.dashboard = null;
    this.profile = null;
    this.states = {};
    // From the panel's own screen policy, over `hello`, and cached with the board
    // so a reboot at 3am does not paint the day screen first.
    this.nightWindow = null;
    // The household's clock format and palette, over `hello`, cached with the
    // board for the same reason as the night window: a cold boot that paints
    // the wrong clock face and then corrects it is what people notice.
    this.appearance = null;
    // Larger text (runtime/text-size.js): the screen's step and its person's,
    // cached for the same reason: a cold boot drawn at the wrong size reflows.
    this.textSize = null;
    // Unknown (null) until a hello says: nothing here knows the house is down,
    // and a cold boot (or a boot while the server is away) said "Home Assistant
    // unreachable" for whatever was really missing.
    this.haConnected = null;

    this._socket = null;
    this._reconnectDelay = RECONNECT_INITIAL_MS;
    this._reconnectTimer = null;
    this._nextRequestId = 1;
    this._pending = new Map();
    this._listeners = { hello: [], states: [], status: [], directive: [], auth: [] };
    // Sockets in a row refused before they opened, and when the sign-in was
    // last asked about (_probeAuth).
    this._refusedOpens = 0;
    this._authProbeAt = -Infinity;
    // widget id → handler, for template results routed back by the backend.
    this._templateHandlers = new Map();
    // widget id → template, the subscriptions this page WANTS — written even
    // while the socket is down, replayed on every hello. The server keeps its
    // side per socket, so each reconnect starts from nothing.
    this._templateSubs = new Map();
    // What the glass is showing, asked at send time — see setShownProvider.
    this._shownProvider = null;
    this._heartbeatTimer = null;
    this._pongTimer = null;
    /** This device's clock minus the server's, in ms; null until a pong says. */
    this.clockSkewMs = null;
    this._pingSentAt = null;
    /** When a frame last arrived, for "offline since" and the pong check. */
    this.lastMessageAt = null;
    this._stopped = false;

    // The trailing cache write (see CACHE_WRITE_DELAY_MS), plus the moments
    // that cannot wait for it: the page going away, and the tab going hidden —
    // a panel process being killed for a reboot passes through one of these,
    // and a reboot is the one reader the cache has.
    this._cacheDirty = false;
    this._cacheTimer = null;
    this._onPageHide = () => this._flushCache();
    /** When the page was last brought back on screen (a phone unlocked, a tab
     *  shown): silence before then was nobody looking (runtime/boot-status.js). */
    this.visibleSince = null;
    this._onVisibilityHidden = () => {
      if (typeof document === 'undefined') return;
      if (document.visibilityState === 'hidden') {
        this._flushCache();
        return;
      }
      this._onResume();
    };
    if (typeof window !== 'undefined') {
      window.addEventListener('pagehide', this._onPageHide);
      document.addEventListener('visibilitychange', this._onVisibilityHidden);
    }
  }

  // --- events ------------------------------------------------------------

  on(event, handler) {
    if (!this._listeners[event]) this._listeners[event] = [];
    this._listeners[event].push(handler);
    return () => {
      this._listeners[event] = this._listeners[event].filter((h) => h !== handler);
    };
  }

  _emit(event, payload) {
    for (const handler of this._listeners[event] ?? []) {
      try {
        handler(payload);
      } catch (error) {
        // One broken widget listener must not stop the others updating.
        console.error(`homeframe: listener for "${event}" threw`, error);
      }
    }
  }

  // --- cache (NFR-5) -----------------------------------------------------

  get _cacheKey() {
    return `${CACHE_PREFIX}${this.dashboardId}.${this.pageId ?? 'all'}`;
  }

  /**
   * Load the cached dashboard so the panel renders something immediately,
   * even with the server down. Returns true if a usable cache was found.
   */
  loadCache() {
    if (!this.storage) return false;
    try {
      const raw = this.storage.getItem(this._cacheKey);
      if (!raw) return false;
      const cached = JSON.parse(raw);
      if (cached.version !== CACHE_VERSION || !cached.dashboard) return false;

      this.dashboard = cached.dashboard;
      this.profile = cached.profile ?? null;
      this.states = normaliseAll(cached.states);
      // The panel's asleep hours, which decide whether the cached paint is the
      // day board or the 2am one. Without them a bedroom panel that reboots at
      // 3am comes up bright and full next to somebody asleep, and stays that way
      // until the socket answers — which is longest in exactly the case the cache
      // exists for.
      this.nightWindow = cached.night_window ?? null;
      // The clock format and house palette, so the cached paint is not the
      // default look reflowing into the real one when hello lands.
      this.appearance = cached.appearance ?? null;
      this.textSize = cached.text_size ?? null;
      // Turned in the browser (runtime/rotation.js), before the first paint.
      this.rotation = cached.rotation ?? null;
      return true;
    } catch {
      return false; // corrupt cache is the same as no cache
    }
  }

  _saveCache() {
    if (!this.storage || !this.dashboard) return;
    try {
      this.storage.setItem(
        this._cacheKey,
        JSON.stringify({
          version: CACHE_VERSION,
          dashboard: this.dashboard,
          profile: this.profile,
          states: this.states,
          night_window: this.nightWindow ?? null,
          appearance: this.appearance ?? null,
          text_size: this.textSize ?? null,
          rotation: this.rotation ?? null,
          cachedAt: Date.now(),
        }),
      );
    } catch {
      // Quota exceeded or storage disabled: caching is best-effort, and a
      // panel that cannot cache should still run.
    }
  }

  /**
   * A trailing write, CACHE_WRITE_DELAY_MS after the first edge that asked.
   *
   * The write reads `this.states` at fire time, never a snapshot: whatever
   * lands in the meantime — later edges, even a whole new snapshot from a
   * replacement socket — is what gets written, so a stale timer cannot put an
   * old board back (the c0540de rule: a cached version must not outlive the
   * socket that produced it).
   */
  _saveCacheSoon() {
    this._cacheDirty = true;
    if (this._cacheTimer !== null) return;
    this._cacheTimer = setTimeout(() => {
      this._cacheTimer = null;
      this._flushCache();
    }, CACHE_WRITE_DELAY_MS);
  }

  /**
   * A text-size change the server sent with its reload (core/directives.py
   * `reload(text_size=...)`, hello's `{screen, person}` shape): written into
   * the offline cache now, so the reload's first paint, which comes from that
   * cache, is already at the new size instead of the old one until hello.
   * Nothing is applied live: the reload fits every card at the new size.
   */
  rememberTextSize(said) {
    if (!said || typeof said !== 'object' || Array.isArray(said)) return;
    this.textSize = { ...(this.textSize ?? {}), ...said };
    this._cacheDirty = true;
    this._flushCache();
  }

  /**
   * A change to the appearance hello carries, made while the screen runs (its
   * language: runtime/screen-language.js): kept with the connection and
   * written into the offline cache now, so a reboot paints with it before hello.
   */
  rememberAppearance(patch) {
    if (!patch || typeof patch !== 'object' || Array.isArray(patch)) return;
    this.appearance = { ...(this.appearance ?? {}), ...patch };
    this._cacheDirty = true;
    this._flushCache();
  }

  /**
   * The page's turn changed (core/directives.py `page_rotation`): kept for
   * the next cold boot, which paints from the cache before hello.
   */
  rememberRotation(transform) {
    this.rotation = typeof transform === 'string' ? transform : null;
    this._cacheDirty = true;
    this._flushCache();
  }

  /** Write now if anything is owed; the debounce timer stands down. */
  _flushCache() {
    clearTimeout(this._cacheTimer);
    this._cacheTimer = null;
    if (!this._cacheDirty) return;
    this._cacheDirty = false;
    this._saveCache();
  }

  // --- lifecycle ---------------------------------------------------------

  connect() {
    this._stopped = false;
    this._open();
  }

  close() {
    this._stopped = true;
    clearTimeout(this._reconnectTimer);
    this._stopHeartbeat();
    // Whatever the debounce still owes is settled before the transport goes:
    // nothing fresher is coming, and a timer left owing would be a write
    // pending against a connection that no longer exists.
    this._flushCache();
    if (typeof window !== 'undefined') {
      window.removeEventListener('pagehide', this._onPageHide);
      document.removeEventListener('visibilitychange', this._onVisibilityHidden);
    }
    if (this._socket) {
      this._socket.onclose = null;
      this._socket.close();
      this._socket = null;
    }
    this._setState(ConnectionState.DISCONNECTED);
  }

  _url() {
    const params = new URLSearchParams({ dashboard_id: this.dashboardId });
    if (this.pageId) params.set('page_id', this.pageId);
    if (this.draft) params.set('draft', '1');
    if (this.as) params.set('as', this.as);
    // A phone-sized glass says so (#240): a browser showing a wall's board
    // draws the phones' arrangement. Read at each open, so a turned or
    // resized glass is right from its next socket.
    const glass = glassOf();
    if (glass) params.set('glass', glass);
    return wsUrl(`/ws/panel?${params}`);
  }

  _open() {
    if (this._stopped) return;
    this._setState(ConnectionState.CONNECTING);

    let socket;
    try {
      socket = new WebSocket(this._url());
    } catch {
      this._scheduleReconnect();
      return;
    }
    this._socket = socket;

    let opened = false;
    socket.onopen = () => {
      opened = true;
      this._refusedOpens = 0;
      // The backoff starts over at hello, not here: a server that accepts and
      // then fails (a 1011 before hello) had every screen back every 0.5 s.
      this._startHeartbeat();
      this._setState(ConnectionState.CONNECTED);
    };

    socket.onmessage = (event) => {
      // Any frame proves the line is alive.
      this.lastMessageAt = Date.now();
      this._clearPongTimer();
      let message;
      try {
        message = JSON.parse(event.data);
      } catch {
        return; // a malformed frame is not a reason to drop the panel
      }
      this._handle(message);
    };

    socket.onclose = () => {
      this._socket = null;
      this._stopHeartbeat();
      // The last truth this socket delivered goes to disk with it. A drop is
      // how a power cut announces itself, and the debounce window is exactly
      // when the freshest board would otherwise be lost.
      this._flushCache();
      this._failPending('The connection dropped. It may still happen', 'closed');
      this._setState(ConnectionState.DISCONNECTED);
      this._scheduleReconnect();
      if (!opened && ++this._refusedOpens >= AUTH_PROBE_AFTER) this._probeAuth();
    };

    socket.onerror = () => {
      // `onclose` always follows; reconnect is handled there so we do not
      // schedule two.
    };
  }

  /**
   * Refused before it opened, twice in a row: is it the network, or the
   * sign-in? A socket refused for a lapsed session (the server's 1008, or a
   * sign-in proxy's redirect on the upgrade) looks to the page exactly like a
   * dead server, so a phone whose proxy session had lapsed said "Offline" and
   * retried for ever with the server fine. The page itself is asked for, the
   * way a browser would, without following a redirect: a redirect or a 401
   * is the sign-in (`auth`); an answer is a server that is up; no answer is
   * the network. At most once every AUTH_PROBE_EVERY_MS.
   */
  _probeAuth() {
    const now = Date.now();
    if (now - this._authProbeAt < AUTH_PROBE_EVERY_MS || typeof fetch !== 'function') return;
    this._authProbeAt = now;
    const here = window.location;
    fetch(`${here.pathname}${here.search}`, {
      redirect: 'manual', cache: 'no-store', credentials: 'same-origin', headers: { Accept: 'text/html' },
    }).then((response) => {
      if (this._stopped) return;
      if (response.type === 'opaqueredirect' || response.status === 401 || response.status === 403) {
        this._emit('auth', { status: response.status, redirect: response.type === 'opaqueredirect' });
      }
    }).catch(() => {
      // No answer at all: the network, which the pill already says.
    });
  }

  _scheduleReconnect() {
    if (this._stopped) return;
    clearTimeout(this._reconnectTimer);
    // Jittered backoff: a whole-house power blip must not have every panel
    // retry in lockstep.
    const jitter = Math.random() * this._reconnectDelay * 0.3;
    this._reconnectTimer = setTimeout(() => this._open(), this._reconnectDelay + jitter);
    this._reconnectDelay = Math.min(this._reconnectDelay * 2, RECONNECT_MAX_MS);
  }

  _setState(state) {
    if (this.state === state) return;
    this.state = state;
    this._emit('status', { state, haConnected: this.haConnected });
  }

  // --- inbound -----------------------------------------------------------

  _handle(message) {
    switch (message.type) {
      case 'hello': {
        this._reconnectDelay = RECONNECT_INITIAL_MS;
        this.dashboard = message.dashboard;
        this.profile = message.profile;
        this.appearance = message.appearance ?? null;
        this.textSize = message.text_size ?? null;
        this.rotation = message.rotation ?? null;
        /* The server keeps template subscriptions per socket, so they died
         * with the last one — and a subscribe sent before the socket opened
         * (every cache boot) was never sent at all. Hello is the point where
         * both sides agree which dashboard this panel shows, which is what
         * the server validates a subscribe against, so the desired set is
         * replayed here rather than on the raw socket open. */
        for (const [widgetId, template] of this._templateSubs) {
          this._socket?.send(
            JSON.stringify({ type: 'subscribe_template', widget_id: widgetId, template }),
          );
        }
        // The first heartbeat answers the hello at once, so a divergence is
        // noticed within one interval of connecting rather than two.
        this._beat();
        /* Whether the *house* is answering, which is not the same question as
         * whether this socket is up — and the answer nothing downstream ever
         * heard. It arrived here on every hello and stopped: the status event
         * carried it, but only when `state` itself changed, and a reconnect
         * that lands in the same state emits nothing at all. So a panel that
         * reconnected during a Home Assistant outage learned the house was
         * unreachable and told nobody.
         *
         * Emitted on the transition rather than every hello, for the same
         * reason the server announces the edge: repeating it would have every
         * subscriber rebuild on every reconnect. */
        const wasConnected = this.haConnected;
        this.haConnected = Boolean(message.ha_connected);
        this._emit('hello', message);
        if (this.haConnected !== wasConnected) {
          this._emit('status', { state: this.state, haConnected: this.haConnected });
        }
        break;
      }

      case 'states':
        this.states = normaliseAll(message.states);
        // The snapshot writes immediately, on purpose: it arrives once per
        // (re)connect, and it is the write that guarantees a panel rebooting
        // seconds later finds SOMETHING cached. Only the per-edge churn below
        // is debounced.
        this._cacheDirty = true;
        this._flushCache();
        this._emit('states', this.states);
        break;

      case 'state_changed': {
        const changed = normaliseAll(message.states);
        for (const [entityId, state] of Object.entries(changed)) {
          if (state === null) delete this.states[entityId];
          else this.states[entityId] = state;
        }
        this._saveCacheSoon();
        this._emit('states', changed);
        break;
      }

      case 'result': {
        const pending = this._pending.get(message.id);
        if (pending) {
          this._pending.delete(message.id);
          if (message.success) pending.resolve(message);
          else {
            // A profile's refusal says it in the screen's own words (core/access.js).
            const error = new Error(refusalWords(message) ?? (message.error || 'Service call failed'));
            // The server's reason, machine-readable: `pin_required` is what
            // the PIN retry keys on, `not_allowed` is what a scoped panel
            // sees for an off-board target. Without it every refusal was
            // the same string and nothing upstream could act on one.
            if (message.code) error.code = message.code;
            pending.reject(error);
          }
        }
        break;
      }

      case 'template_result': {
        // The server names the widget; only a handler a widget registered runs.
        const handler = this._templateHandlers.get(message.widget_id);
        if (typeof handler === 'function') handler({ result: message.result, error: message.error });
        break;
      }

      case 'pong':
        this._notePong(message);
        break;

      default:
        // Reactive directives (switch_dashboard, popup_widget, reassign, …)
        // are handled by the runtime rather than the transport.
        this._emit('directive', message);
        break;
    }
  }

  // --- heartbeat -----------------------------------------------------------

  /**
   * Who answers "what is the glass showing right now?".
   *
   * The runtime registers the screensaver's own live state here, and every
   * heartbeat carries it as `shown` — read at send time, never the last
   * commanded value, because a directive the page failed to apply is exactly
   * the divergence the server is listening for. Optional on the wire: an
   * older server ignores the field, and a runtime with no provider sends a
   * bare ping.
   */
  setShownProvider(provider) {
    this._shownProvider = provider;
  }

  /**
   * Back on screen: a phone's socket may have died in the pocket while it still
   * says OPEN, and the next heartbeat was up to 15 s away, so the board looked
   * live for up to ~20 s. Asked now (a dead line is known in 5 s), and a
   * reconnect waiting out its backoff goes at once.
   */
  _onResume() {
    if (this._stopped) return;
    this.visibleSince = Date.now();
    const socket = this._socket;
    if (socket && socket.readyState === WebSocket.OPEN) {
      if (this._pongTimer == null) this._beat();
    } else if (!socket && this._reconnectTimer !== null) {
      clearTimeout(this._reconnectTimer);
      this._reconnectTimer = null;
      this._open();
    }
  }

  _startHeartbeat() {
    this._stopHeartbeat();
    this._heartbeatTimer = setInterval(() => this._beat(), HEARTBEAT_INTERVAL_MS);
    this._heartbeatTimer?.unref?.();
  }

  _stopHeartbeat() {
    if (this._heartbeatTimer !== null) clearInterval(this._heartbeatTimer);
    this._heartbeatTimer = null;
    this._clearPongTimer();
  }

  _clearPongTimer() {
    if (this._pongTimer !== null) clearTimeout(this._pongTimer);
    this._pongTimer = null;
  }

  _beat() {
    if (this._socket?.readyState !== WebSocket.OPEN) return;
    const message = { type: 'ping' };
    // Which engine is drawing this panel, once per socket (models/panel.py
    // `browser_ua`): a tablet's WebView is not its Android's version.
    if (this._uaSentOn !== this._socket) {
      this._uaSentOn = this._socket;
      if (typeof navigator !== 'undefined' && navigator.userAgent) message.ua = navigator.userAgent.slice(0, 300);
    }
    const shown = this._shownProvider?.();
    if (shown) message.shown = shown;
    // How far this device's clock is from the server's, once measured: a Pi has
    // no clock of its own, and one that came up without NTP shows the wrong time
    // with nothing else noticing. The server logs it and the admin can say so.
    if (this.clockSkewMs !== null) message.clock_skew_s = Math.round(this.clockSkewMs / 1000);
    this._pingSentAt = { wall: Date.now(), mono: monoNow() };
    // Armed before sending, so an answer however fast always finds it.
    if (this._pongTimer === null) {
      const socket = this._socket;
      this._pongTimer = setTimeout(() => this._onPongTimeout(socket), PONG_TIMEOUT_MS);
      this._pongTimer?.unref?.();
    }
    this._socket.send(JSON.stringify(message));
  }

  /**
   * The server's clock rides each pong (`now`, epoch seconds). Compared with
   * the midpoint of the round trip, measured on the monotonic clock so a
   * jump while the ping is in flight cannot skew it.
   */
  _notePong(message) {
    const sent = this._pingSentAt;
    this._pingSentAt = null;
    if (!sent || typeof message.now !== 'number' || !Number.isFinite(message.now)) return;
    const rtt = monoNow() - sent.mono;
    if (rtt < 0 || rtt > 5_000) return; // a slow answer measures nothing
    this.clockSkewMs = Math.round(sent.wall + rtt / 2 - message.now * 1000);
  }

  /** Nothing came back: drop this socket ourselves rather than wait for TCP. */
  _onPongTimeout(socket) {
    this._pongTimer = null;
    if (socket !== this._socket) return;
    console.warn(`homeframe: no answer from the server in ${PONG_TIMEOUT_MS / 1000}s, reconnecting`);
    // Run the close path now: a dead socket's own close event can be minutes
    // away, and that wait is the outage this exists to end.
    const onclose = socket.onclose;
    socket.onclose = null;
    socket.onmessage = null;
    try {
      socket.close();
    } catch {
      // already gone
    }
    onclose?.call(socket);
  }

  // --- templates (FR-HA-7) ------------------------------------------------

  subscribeTemplate(widgetId, template) {
    // Recorded whatever the socket is doing: the widget subscribes exactly
    // once (its own template guard eats repeats), so a request dropped here
    // would never come again. The hello replay above reads this map.
    this._templateSubs.set(widgetId, template);
    if (this._socket?.readyState !== WebSocket.OPEN) return;
    this._socket.send(
      JSON.stringify({ type: 'subscribe_template', widget_id: widgetId, template }),
    );
  }

  /**
   * Tell the server somebody is here.
   *
   * Sent the moment the screensaver is dismissed rather than waiting for the
   * agent's next report, which is up to thirty seconds away. In that gap the
   * screen scheduler ticks, still believes the panel is idle, and can put it
   * straight back to sleep — a panel that appears to refuse to wake, which is
   * the worst thing the one control on a wall panel can do.
   */
  noteActivity() {
    if (this._socket?.readyState !== WebSocket.OPEN) return;
    this._socket.send(JSON.stringify({ type: 'activity' }));
  }

  /**
   * Arrange mode's preview (runtime/preview-arrange.js): ask for the entities
   * an unsaved rule reads, which the saved draft does not name yet. Only a
   * draft preview's socket is answered (an admin's session); their states
   * arrive as a change. Whether it was sent.
   */
  previewWatch(entityIds) {
    if (!entityIds?.length || this._socket?.readyState !== WebSocket.OPEN) return false;
    this._socket.send(JSON.stringify({ type: 'preview_watch', entity_ids: entityIds }));
    return true;
  }

  unsubscribeTemplate(widgetId) {
    this._templateHandlers.delete(widgetId);
    this._templateSubs.delete(widgetId);
    if (this._socket?.readyState !== WebSocket.OPEN) return;
    this._socket.send(JSON.stringify({ type: 'unsubscribe_template', widget_id: widgetId }));
  }

  onTemplateResult(widgetId, handler) {
    this._templateHandlers.set(widgetId, handler);
    return () => this._templateHandlers.delete(widgetId);
  }

  _failPending(reason, code) {
    for (const pending of this._pending.values()) pending.reject(Object.assign(new Error(reason), { code }));
    this._pending.clear();
  }

  // --- outbound ----------------------------------------------------------

  /**
   * Call a Home Assistant service through the backend.
   *
   * Rejects when offline rather than queueing: replaying a "turn the lights
   * on" from three minutes ago when the socket returns is worse than not
   * doing it, and the widget's optimistic update reverts on rejection
   * (FR-HA-4).
   *
   * `pin` and `requirePin` ride the frame only when given (FR-SEC-5): the
   * server decides from the published board whether an entity is guarded,
   * so the flag can ask for *more* checking than the board demands, never
   * less — and a frame that omits both is an ordinary call, not a bypass.
   */
  callService(domain, service, { target = {}, serviceData = {}, pin, requirePin, customTile } = {}) {
    if (!this._socket || this._socket.readyState !== WebSocket.OPEN) {
      return Promise.reject(Object.assign(new Error('Not connected to Homeframe. Try again in a moment'), { code: 'not_connected' }));
    }
    /* The flight recorder's other half, at the one place every caller passes.
     *
     * `noteServiceCall` was written, documented and exported, and then called
     * by nothing — so `interactionlog.js` promised to record "what went out on
     * the wire and how long it took to answer" while every row's `calls` array
     * stayed empty. A recorder that quietly records half of what it claims is
     * the same failure as the version a reload used to wipe: it produces a
     * confident report about something it never saw.
     *
     * Here rather than at the six call sites in the runtime, because six places
     * to remember is five too many, and the widgets that call this directly
     * would each have been missed. Free when the log is off — noteServiceCall
     * returns a no-op the moment it finds no armed recorder. */
    const done = noteServiceCall(`${domain}.${service}`);
    const id = this._nextRequestId++;
    const promise = new Promise((resolve, reject) => {
      this._pending.set(id, { resolve, reject });
      setTimeout(() => {
        if (this._pending.has(id)) {
          this._pending.delete(id);
          reject(Object.assign(new Error('No answer. It may still happen'), { code: 'timeout' }));
        }
        // Past the server's own wait on Home Assistant (10 s, ha/client.py), so
        // its answer, which says what happened, arrives before this gives up.
      }, 12_000);
    });
    const frame = {
      type: 'call_service',
      id,
      domain,
      service,
      target,
      service_data: serviceData,
    };
    if (pin != null) frame.pin = String(pin);
    if (requirePin) frame.require_pin = true;
    // A custom tile's call (#42): the server holds it to that tile's grant.
    if (customTile) frame.custom_tile = String(customTile);
    this._socket.send(JSON.stringify(frame));
    // Stamp the answer whichever way it lands. A rejected call is the more
    // interesting row of the two — that is a tap the house refused.
    promise.then(() => done(null), (error) => done(error));
    return promise;
  }

  refresh() {
    if (this._socket?.readyState === WebSocket.OPEN) {
      this._socket.send(JSON.stringify({ type: 'refresh' }));
    }
  }
}

function monoNow() {
  return typeof performance !== 'undefined' && typeof performance.now === 'function'
    ? performance.now() : Date.now();
}

function safeLocalStorage() {
  try {
    const probe = '__hadash_probe__';
    window.localStorage.setItem(probe, '1');
    window.localStorage.removeItem(probe);
    return window.localStorage;
  } catch {
    return null; // private mode or storage disabled
  }
}
