/**
 * The connection's own status (runtime/index.js, `bootRuntime`): the pill, and
 * the board dimmed once it has been unable to hear the server for a while.
 */

import { ConnectionState } from '../core/connection.js';
import { formatTime } from '../core/format.js';
import { t } from '../core/i18n.js';
import { HOUSE_AFTER_MS, haConnected, haDownSince, onHaAway, onHaConnected, setHaConnected } from '../core/health.js';

/** Subscribes the status pill to the connection, from the boot's shared `rt` (runtime/index.js). */
export function wireStatus(rt) {
  const { connection, status } = rt;

  /* Two connections, and the panel only ever knew about one.
   *
   * `state` is this panel's socket to the *server*. `haConnected` is the
   * server's socket to the *house*, and it is the outage that hides: the
   * backend stays up, this socket stays open, and every tile keeps its last
   * value forever with nothing on the glass to say the numbers are from before
   * dinner. It reads exactly like a quiet house.
   *
   * The value arrived in every `hello` and was destructured away — the handler
   * took `{ state }` — so an unreachable Home Assistant was, structurally,
   * invisible. It is now recorded where the status strip can see it (see
   * `core/health.js`), because a corner pill is not where you look to find out
   * whether the house is answering; the strip is.
   */
  /* How long the board has been unable to hear the server, said in time.
   *
   * "Reconnecting…" over a board that looks perfectly current is how a
   * stale panel lies: the pill is small, the numbers are big. The pill now
   * says since when ("Offline since 2:04 PM"), and after two minutes the
   * board itself dims (`data-stale` on the root, runtime.css) so the
   * numbers stop looking live from across the room. Back to normal the
   * moment the socket is.
   *
   * And not for a blip. A panel on weak Wi-Fi (the desk's Pi 3, -67 dBm on one
   * 2.4 GHz access point) drops and rejoins within seconds a dozen times an hour;
   * the pill flashing "Reconnecting…" each time was all anyone saw of it, while
   * the board caught up by itself on the next frame. The full notice waits
   * SHOW_AFTER_MS of silence; the dimming keeps its own two minutes.
   *
   * But ERR-4 (docs/UI-STANDARDS.md) wants *something* within five seconds:
   * fifteen seconds of a board that looks live and is not is long enough to
   * press a light that will not answer. So in between, from QUIET_AFTER_MS, a
   * quiet "Reconnecting…" in the same place (the pill is fixed: nothing
   * moves), dim and borderless, which a blip of five to fifteen seconds is
   * allowed to show without anybody being alarmed. */
  const STALE_AFTER_MS = 2 * 60 * 1000;
  const QUIET_AFTER_MS = 5 * 1000;
  const SHOW_AFTER_MS = 15 * 1000;
  let offlineSince = null;
  const countFrom = () => Math.max(offlineSince ?? 0, connection.visibleSince ?? 0);
  let staleTimer = null;
  let showTimer = null;
  let lastState = null;
  /* The board dims once it has been silent STALE_AFTER_MS since anybody could
   * have seen it (countFrom): armed when the silence starts, and again when
   * the page comes back on screen, which starts the count over. */
  const armStale = () => {
    clearTimeout(staleTimer);
    const left = STALE_AFTER_MS - (Date.now() - countFrom());
    if (left > 0) delete document.documentElement.dataset.stale;
    staleTimer = setTimeout(() => {
      document.documentElement.dataset.stale = 'true';
    }, Math.max(0, left));
  };
  /* Only this module's own notices (they carry a level): the cached first
   * paint's "Showing last known state…" stays until the socket answers. */
  const hidePill = () => {
    if (status.hidden || !status.dataset.level) return;
    delete status.dataset.level;
    status.textContent = '';
    status.hidden = true;
  };
  const repaintIn = (ms) => {
    if (showTimer !== null) return;
    showTimer = setTimeout(() => {
      showTimer = null;
      if (offlineSince !== null) paintStatus(lastState);
    }, ms);
  };
  /* Home Assistant down while this panel hears the server fine: the board's
   * tiles keep their last values and a tap answers "isn't answering", and
   * nothing on a window board said why (only the classic status strip did;
   * every board is a window now). The same pill, quiet, once it has lasted
   * HOUSE_AFTER_MS (a restart of Home Assistant takes a few seconds; the
   * controls that need it gray after the same wait, core/health.js), saying
   * since when. */
  let houseDownSince = null;
  let houseTimer = null;
  const paintHouse = () => {
    clearTimeout(houseTimer);
    houseTimer = null;
    if (haConnected()) {
      houseDownSince = null;
      delete status.dataset.level;
      status.textContent = '';
      status.hidden = true;
      return;
    }
    houseDownSince ??= haDownSince() ?? Date.now();
    const waited = Date.now() - houseDownSince;
    if (waited < HOUSE_AFTER_MS) {
      status.hidden = true;
      houseTimer = setTimeout(() => { if (lastState === ConnectionState.CONNECTED) paintHouse(); }, HOUSE_AFTER_MS - waited);
      return;
    }
    status.dataset.level = 'quiet';
    const text = t('house.pill', { time: formatTime(new Date(houseDownSince)) });
    if (status.textContent !== text) status.textContent = text;
    status.hidden = false;
  };
  onHaConnected(() => { if (lastState === ConnectionState.CONNECTED) paintHouse(); });
  /* The tiles gray, and come back, with the pill (widgets/base.js
   * tileHouseAway): with Home Assistant away no state batch arrives to
   * repaint them, so every mounted widget is updated on that edge. */
  onHaAway(() => rt.renderer?.refresh?.(connection.states));

  /* A screen whose device token the server refused (revoked, or the screen
   * re-added elsewhere): it keeps its last board, and "Reconnecting…" for ever
   * was a lie about the network that nobody could fix by waiting (resilience
   * drill 2026-11-30). Said once the sign-in check has answered
   * (core/connection.js `auth`), on screens only: a person's browser reloads
   * into the sign-in instead (boot-connection.js). */
  let signInRefused = false;
  if (rt.panelId) {
    connection.on('auth', () => {
      signInRefused = true;
      if (lastState !== ConnectionState.CONNECTED) paintStatus(lastState);
    });
  }

  const paintStatus = (state) => {
    lastState = state;
    status.dataset.state = state;
    if (state !== ConnectionState.CONNECTED && signInRefused) {
      status.dataset.level = 'full';
      const text = 'This screen was signed out · add it again under Screens in the admin';
      if (status.textContent !== text) status.textContent = text;
      status.hidden = false;
      return;
    }
    if (state === ConnectionState.CONNECTED) {
      signInRefused = false;
      offlineSince = null;
      clearTimeout(staleTimer);
      staleTimer = null;
      clearTimeout(showTimer);
      showTimer = null;
      delete document.documentElement.dataset.stale;
      paintHouse();
      return;
    }
    if (offlineSince === null) {
      // From the last frame actually heard, when there was one: that is when
      // the board stopped being current, not when the socket noticed.
      offlineSince = connection.lastMessageAt ?? Date.now();
      armStale();
    }
    // The notices count from when somebody could have seen the board: a phone
    // back from the pocket after ten minutes painted the full "Offline since
    // …" and dimmed the board at once, for a reconnect that landed 0.5 s later.
    // "Since" still says when it was last heard.
    let silent = Date.now() - countFrom();
    if (silent < 0) {
      /* The device clock went back (NTP correcting a Pi with no RTC): "since"
       * is in the future, and waiting QUIET_AFTER_MS minus a negative number
       * held the notice back for as long as the jump. Counted from now. */
      offlineSince = Date.now();
      if ((connection.visibleSince ?? 0) > offlineSince) connection.visibleSince = null;
      silent = 0;
    }
    if (silent < QUIET_AFTER_MS) {
      // Not yet: if the socket is back before then, nobody needed to know.
      // Taken down too, when it is up: a notice painted while the phone was in
      // the pocket (its timers ran as it woke) was the first thing seen on it.
      hidePill();
      repaintIn(QUIET_AFTER_MS - silent);
      return;
    }
    if (silent < SHOW_AFTER_MS) {
      status.dataset.level = 'quiet';
      if (status.textContent !== 'Reconnecting…') status.textContent = 'Reconnecting…';
      status.hidden = false;
      repaintIn(SHOW_AFTER_MS - silent);
      return;
    }
    status.dataset.level = 'full';
    const since = formatTime(new Date(offlineSince));
    /* By how long, never by the socket's state: the state flips between
     * connecting and disconnected on every try (every ~4 s), and the pill
     * flipped its wording with it, "Reconnecting… · as of" / "Offline since",
     * all through a Wi-Fi drop (resilience drill 2026-11-30). "Offline since"
     * once the board has dimmed as stale, which is when it is the truth. */
    const text = silent < STALE_AFTER_MS
      ? `Reconnecting… · as of ${since}`
      : `Offline since ${since} — showing last known state`;
    if (status.textContent !== text) status.textContent = text;
    status.hidden = false;
    if (silent < STALE_AFTER_MS) repaintIn(STALE_AFTER_MS - silent);
  };
  /* Back on screen after a while away (a phone out of the pocket): what was
   * painted while nobody could see it is judged again from now, before the
   * first frame, as `countFrom` says. The connection's own listener, added
   * first, has already set `visibleSince` and started the reconnect. Without
   * this the pill kept the "Offline since …" its timers painted in the
   * pocket until the socket was back (WebKit phone check WK-2, 2026-12-01). */
  if (typeof document !== 'undefined') {
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'hidden' || lastState === null || lastState === ConnectionState.CONNECTED) return;
      if (offlineSince === null) return;
      clearTimeout(showTimer);
      showTimer = null;
      armStale();
      paintStatus(lastState);
    });
  }
  connection.on('status', ({ state, haConnected }) => {
    // Only what the server has said (hello, ha_status), and only while we can
    // hear it: with this socket down nothing is known about the house, and a
    // value carried over from before would blame Home Assistant for our own
    // outage, or clear its warning during a Wi-Fi blip.
    if (state === ConnectionState.CONNECTED && typeof haConnected === 'boolean') setHaConnected(haConnected);
    paintStatus(state);
  });
}
