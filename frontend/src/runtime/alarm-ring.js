/**
 * An alarm ringing on this screen: the full-screen view, its sound, waking
 * the glass, and telling the tablet's own app that the page has it.
 *
 * Part of the runtime, not of a board: an alarm set for this panel rings
 * whatever board is on it, over the screensaver, the window's dark rest and
 * any open sheet. It rings only on the panels the alarm names (`panels`), by
 * the panel id the page was booted with; a phone or a browser (no panel id)
 * never rings.
 *
 * The server says what rings (core/alarms.js `ringing`). A tap on Snooze or
 * Dismiss silences this screen at once, before the reply, and the reply or
 * the push that follows silences every other screen ringing the same alarm.
 * A tap the server refuses rings again here and says so, rather than leaving
 * somebody believing an alarm is off that the house still holds. A tap that
 * cannot reach the server at all (it is away, or the network is) is kept and
 * sent again until it lands, with the time it was pressed, and holds here
 * meanwhile: a Dismiss stays dismissed, a Snooze rings again when it runs out
 * on this screen's clock (#86). The ring screen shows the time now, not the
 * alarm's: a snoozed ring that came back showed its first minute.
 *
 * The sound is the ring's own (`sound` on the ring record: an alarm with
 * several sounds takes one a day), from the house's library, rising over the
 * alarm's `rise_seconds` to its `volume` (core/alarm-sound.js, which falls back
 * to a synthesized pattern when the file cannot be had). The next ring's file
 * is fetched a couple of hours ahead, so the server need not answer at 6:30.
 *
 * The page and the tablet's native fallback share the job (contract: "Page <->
 * native coordination"): `window.__homeframeAlarmRinging` lists the alarms
 * this page is audibly ringing, and a `homeframe-alarm` event says so on every
 * change. A page whose audio the browser has not allowed lists none, so the
 * native side rings instead of both staying quiet.
 */

import {
  alarmById, alarmSkew, getAlarms, localRings, localTime, nextUpcoming, onAlarms, restoreAlarms, ringingOn, serverNow,
  setAlarms, setLocalSnoozes,
} from '../core/alarms.js';
import { alarmSound } from '../core/alarm-sound.js';
import { NAME, el } from '../core/dom.js';
import { formatTime, isolate } from '../core/format.js';
import { getSurfaceManager } from '../core/surface-manager.js';
import { splitClock } from '../pages/window-day.js';

export const RING_EVENT = 'homeframe-alarm';
export const RING_GLOBAL = '__homeframeAlarmRinging';
/**
 * Snoozes taken here that the server has not heard of, `[{ id, at }]` (`at`
 * on this screen's clock, when the snooze runs out): the tablet's app sets
 * its own alarm for them, so the ring comes back with the screen asleep and
 * the server away (tv-app/tablet AlarmScheduler.pageSnoozes).
 */
export const SNOOZE_GLOBAL = '__homeframeAlarmSnoozed';
/**
 * Alarms the tablet's own ring screen answered with the press still on its way
 * to the server (`string[]`, set by the app, with ANSWERED_EVENT on every
 * change): not rung here, so a native dismiss taken offline does not ring the
 * board for a second on reconnect before the queued press lands (#97).
 */
export const ANSWERED_GLOBAL = '__homeframeAlarmAnswered';
export const ANSWERED_EVENT = 'homeframe-alarm-answered';
/**
 * Where a tap that could not reach the server is kept (the page's offline
 * store, localStorage, as core/connection.js keeps the board), so a reload
 * with the server still away keeps a board snooze and still sends it (#97).
 */
export const UNSENT_KEY = 'hadash.alarms.unsent.';
/**
 * The last alarms body this panel heard and the clock skew with it, so a page
 * loaded again while the server is away (a kiosk browser restarted by its
 * watchdog, a power cut) still knows when to ring (#134).
 */
export const LAST_KEY = 'hadash.alarms.last.';
/** A kept body older than this is not trusted to say what rings. */
const LAST_KEEP_MS = 48 * 3600 * 1000;
/** A kept tap older than this is dropped on load rather than sent. */
const UNSENT_KEEP_MS = 12 * 3600 * 1000;
/** How often a ringing screen re-wakes the glass and re-checks a snooze running out. */
const TICK_MS = 5000;
const WAKE_EVERY_MS = 20_000;
/** How long before the next ring its sound file is fetched and held. */
const PREFETCH_MS = 2 * 3600 * 1000;

/** A failed tap that is worth sending again: no answer at all, or a server (or its proxy) that is not there. */
export function unreachable(error) {
  const status = Number(error?.status) || 0;
  return status === 0 || status >= 500;
}

/** How an alarm's sound rises: its rise time and end volume (the contract's defaults when absent). */
export function soundSettings(alarm) {
  const rise = Number(alarm?.rise_seconds);
  const volume = Number(alarm?.volume);
  return {
    rise: Number.isFinite(rise) && rise >= 0 ? Math.min(rise, 1800) : 60,
    volume: Number.isFinite(volume) && volume > 0 ? Math.min(volume, 100) / 100 : 0.8,
  };
}

/** localStorage when it can be written (private mode and some WebViews refuse). */
function pageStorage() {
  try {
    const storage = globalThis.localStorage;
    const probe = '__hadash_alarm_probe__';
    storage.setItem(probe, '1');
    storage.removeItem(probe);
    return storage;
  } catch {
    return null;
  }
}

/**
 * The ringing part of a page. `wake` brings the glass up (the saver off, the
 * server told somebody is here); `notify` says a failed tap in a line.
 */
export function createAlarmRing({
  panelId,
  api,
  wake = () => {},
  notify = () => {},
  sound = alarmSound(),
  host = globalThis.document?.body,
  target = globalThis,
  every = setInterval,
  cancel = clearInterval,
  clock = () => Date.now(),
  manager = getSurfaceManager(),
  storage = pageStorage(),
}) {
  /* Alarms answered on this glass, by id: `{ revision, until }`, hidden until
   * the server's state moves past `revision` (its reply, or a push), or, for a
   * snooze the server has not heard of, until `until` on this clock. */
  const answered = new Map();
  /* Taps that did not reach the server, by id: `{ action, at, pressed }` (`at`
   * on the server's clock, `pressed` on this one), sent again on every tick and
   * every push until they land, and kept in `storage` meanwhile. */
  const unsent = new Map();
  /* Snoozes taken here that have run out, by id: `{ since, revision, now }` (`since`
   * on this clock). The ring that comes back gets its 30 minutes from there, as on
   * the server, not from the occurrence (core/alarms.js localRings, #151). */
  const resumed = new Map();
  const storeKey = panelId ? `${UNSENT_KEY}${panelId}` : null;
  let sending = false;
  let view = null;
  let shownKey = '';
  let claimed = [];
  let soundFor = null;
  let wokeAt = 0;
  let prefetched = '';
  /* The ring is the front's top entry with the arbiter (core/surface-manager.js,
   * `alarm`, urgent): a popup or an alert raised while it rings waits behind it
   * and comes after, and the sheet or page under it is covered (inert) rather
   * than taking the half-asleep taps that miss Snooze. It used to draw itself
   * over everything with no say in what came next. */
  let surface = null;
  const place = () => {
    if (view && !view.isConnected) host?.appendChild(view);
  };
  // Said from the start, so the native side reading it before any alarm sees "none", not undefined.
  target[RING_GLOBAL] = [];
  target[SNOOZE_GLOBAL] = [];

  function tellSnoozes() {
    const snoozes = [...answered]
      .filter(([id, entry]) => entry.until && unsent.get(id)?.action === 'snooze')
      .map(([id, entry]) => ({ id, at: entry.until }));
    target[SNOOZE_GLOBAL] = snoozes;
    // The bedside face says "Snoozed until 6:39" from these (#97).
    setLocalSnoozes(snoozes.map(({ id, at }) => ({ id, until: at })));
  }

  /** The unsent taps, written to the page's offline store; removed when none is left. */
  function keep() {
    if (!storage || !storeKey) return;
    try {
      if (!unsent.size) {
        storage.removeItem(storeKey);
        return;
      }
      storage.setItem(storeKey, JSON.stringify([...unsent].map(([id, tap]) => ({
        id, action: tap.action, at: tap.at, pressed: tap.pressed, until: answered.get(id)?.until || 0,
      }))));
    } catch {
      // Quota or a refusing store: the tap is still held for as long as the page lives.
    }
  }

  /** The taps a page before this one kept, held and sent again as if pressed here. */
  function restore() {
    if (!storage || !storeKey) return;
    let kept = [];
    try {
      kept = JSON.parse(storage.getItem(storeKey) ?? '[]');
    } catch {
      kept = [];
    }
    for (const tap of Array.isArray(kept) ? kept : []) {
      const action = tap?.action;
      const pressed = Number(tap?.pressed) || 0;
      if (typeof tap?.id !== 'string' || !tap.id || (action !== 'snooze' && action !== 'dismiss')) continue;
      if (!Number.isFinite(Number(tap.at)) || clock() - pressed > UNSENT_KEEP_MS) continue;
      unsent.set(tap.id, { action, at: Number(tap.at), pressed });
      // Any state the server sends after the tap lands is past it: revision -1.
      answered.set(tap.id, { revision: -1, until: Number(tap.until) || 0 });
    }
    keep();
    tellSnoozes();
  }

  /** The alarms the tablet's app answered and has not told the server of yet. */
  function nativeAnswered() {
    const list = target[ANSWERED_GLOBAL];
    return new Set(Array.isArray(list) ? list.map(String) : []);
  }

  function claim(ids) {
    const next = [...ids];
    if (next.join('|') === claimed.join('|')) return;
    claimed = next;
    target[RING_GLOBAL] = [...next];
    try {
      target.dispatchEvent?.(new CustomEvent(RING_EVENT, { detail: { ringing: [...next] } }));
    } catch {
      // A page without CustomEvent has no native side listening either.
    }
  }

  /* The server's state has moved past an answer: a later revision, or a server
   * that restarted and counts again from lower, stamped later (core/alarms.js
   * setAlarms). Only the revision was compared, so after a restart an answer
   * kept hiding the server's own ring of that alarm for good (#134). */
  function moved(state, entry) {
    if (state.revision > entry.revision) return true;
    return state.revision < entry.revision && Number(state.now) > Number(entry.now ?? Infinity);
  }

  function ringingNow(state) {
    for (const [id, entry] of [...answered]) {
      // A snooze run out here rings again; an answer still on its way holds
      // whatever the server's (older) state says.
      if (entry.until && clock() >= entry.until) {
        answered.delete(id);
        resumed.set(id, { since: entry.until, revision: entry.revision, now: entry.now });
      } else if (!unsent.has(id) && moved(state, entry)) answered.delete(id);
    }
    // The server's word replaces a ring this screen resumed itself.
    for (const [id, entry] of [...resumed]) if (moved(state, entry)) resumed.delete(id);
    tellSnoozes();
    const native = nativeAnswered();
    // The server's rings, then the ones this screen rings itself because the
    // server has not been heard since they came due (core/alarms.js localRings).
    const served = ringingOn(panelId, state, clock());
    const own = localRings(panelId, state, clock(), new Map([...resumed].map(([id, entry]) => [id, entry.since]))).filter((ring) => !served.some((r) => r.alarm_id === ring.alarm_id));
    return [...served, ...own]
      // An answer holds for the occurrence it was given to: a screen that rings
      // from the rules for days (#187) must ring tomorrow's, not stay hushed.
      .filter((ring) => (!answered.has(ring.alarm_id) || (ring.local && ring.occurrence_at > (answered.get(ring.alarm_id).occurrence || Infinity))) && !native.has(ring.alarm_id));
  }

  /**
   * The next ring on this panel has its file fetched a while before it, so a
   * network blip at the ring does not matter (core/alarm-sound.js holds it).
   */
  function prefetchNext(state) {
    const next = nextUpcoming(panelId, state);
    if (!panelId || !next) return;
    if (Number(next.at) - serverNow(clock()) > PREFETCH_MS) return;
    const id = next.sound || alarmById(next.alarm_id, state)?.sound;
    const key = `${next.alarm_id}|${next.at}|${id}`;
    if (!id || prefetched === key) return;
    prefetched = key;
    sound.prefetch?.(id);
  }

  function update(state = getAlarms()) {
    prefetchNext(state);
    const rings = ringingNow(state);
    if (!rings.length) {
      stopRinging();
      return;
    }
    const lead = rings[0];
    const leadAlarm = alarmById(lead.alarm_id, state) ?? { id: lead.alarm_id };
    const ids = rings.map((ring) => ring.alarm_id);
    // A fresh ring (or a new lead) wakes the glass at once; then every twenty
    // seconds, so a saver timer or the server's idle rule cannot put it back.
    if (!view || clock() - wokeAt >= WAKE_EVERY_MS) {
      wokeAt = clock();
      wake();
    }
    const key = JSON.stringify(rings.map((ring) => [ring.alarm_id, ring.occurrence_at, alarmById(ring.alarm_id, state)?.label]));
    if (key !== shownKey) {
      shownKey = key;
      show(rings, state);
    } else {
      showNow();
    }
    // The occurrence's own sound (an alarm with several takes one a day), its
    // rise and its volume; the alarm's settings when an older server sends less.
    const soundId = lead.sound || leadAlarm.sound || 'gentle';
    const soundKey = `${lead.alarm_id}|${soundId}`;
    if (soundFor !== soundKey) {
      soundFor = soundKey;
      sound.start(soundId, soundSettings(leadAlarm)).then((audible) => {
        if (soundFor !== soundKey) return;
        claim(audible ? ids : []);
      }, () => claim([]));
    } else if (claimed.length) {
      claim(ids);
    }
  }

  function stopRinging() {
    if (soundFor) sound.stop('alarm');
    soundFor = null;
    shownKey = '';
    view?.remove();
    view = null;
    const handle = surface;
    surface = null;
    handle?.end();
    claim([]);
  }

  async function answer(ring, action) {
    const state = getAlarms();
    const id = ring.alarm_id;
    answered.set(id, { revision: state.revision, now: state.now, until: 0, occurrence: ring.local ? Number(ring.occurrence_at) : 0 });
    resumed.delete(id);
    if (unsent.delete(id)) keep();
    // Silent and gone at once: the round trip is not something to lie awake through.
    update(state);
    const at = serverNow(clock());
    try {
      const reply = await api?.alarmAction?.(id, action, { at });
      if (reply) setAlarms(reply);
    } catch (error) {
      // 409: it was not ringing any more (another screen answered it first). Nothing to undo.
      if (error?.status === 409) return;
      if (unreachable(error)) {
        // No server to tell (#86): it holds here and is told when it is back.
        const minutes = Number(alarmById(id, state)?.snooze_minutes) || 9;
        const entry = answered.get(id);
        if (entry && action === 'snooze') entry.until = clock() + minutes * 60_000;
        unsent.set(id, { action, at, pressed: clock() });
        keep();
        tellSnoozes();
        return;
      }
      answered.delete(id);
      notify(action === 'snooze' ? 'Could not snooze: the alarm is still on' : 'Could not turn the alarm off', 'warning');
      update(getAlarms());
    }
  }

  /** Taps kept while the server was away, sent again in order; stops at the first that still cannot go. */
  async function sendUnsent() {
    if (sending || !unsent.size) return;
    sending = true;
    try {
      for (const [id, tap] of [...unsent]) {
        try {
          const reply = await api?.alarmAction?.(id, tap.action, { at: tap.at });
          if (unsent.get(id) === tap) unsent.delete(id);
          keep();
          if (reply) setAlarms(reply);
        } catch (error) {
          if (unreachable(error)) break;
          // Answered: 409 (not ringing any more) or refused. Either way nothing left to send.
          if (unsent.get(id) === tap) unsent.delete(id);
          keep();
        }
      }
    } finally {
      sending = false;
      update(getAlarms());
    }
  }

  /** The time now, as this screen's own clock shows it. */
  function nowClock() {
    return splitClock(formatTime(new Date(clock())));
  }

  function showNow() {
    const [time, ampm] = nowClock();
    const big = view?.querySelector('.hd-alarm-ring__time span');
    const small = view?.querySelector('.hd-alarm-ring__time small');
    if (big && big.textContent !== time) big.textContent = time;
    if (small && small.textContent !== ampm) small.textContent = ampm;
  }

  function timeOf(ring, alarm) {
    const at = Number(ring.occurrence_at);
    const text = at ? formatTime(new Date(localTime(at))) : alarm?.time ?? '';
    return splitClock(text);
  }

  function show(rings, state) {
    const [lead, ...rest] = rings;
    const alarm = alarmById(lead.alarm_id, state);
    const [time, ampm] = nowClock();
    const minutes = Number(alarm?.snooze_minutes) || 9;
    const button = (text, action, extra) => el('button', {
      class: ['hd-alarm-ring__btn', extra],
      attrs: { type: 'button', 'data-action': action },
      children: [el('span', { text })],
      on: { click: (event) => { event.stopPropagation(); answer(lead, action); } },
    });
    const others = rest.map((ring) => {
      const other = alarmById(ring.alarm_id, state);
      const [t, ap] = timeOf(ring, other);
      return el('div', {
        class: 'hd-alarm-ring__other',
        children: [
          el('span', { text: [`${t}${ap ? ` ${ap}` : ''}`, isolate(other?.label)].filter(Boolean).join(' · ') }),
          el('button', {
            class: 'hd-alarm-ring__small',
            attrs: { type: 'button', 'data-action': 'dismiss' },
            text: 'Dismiss',
            on: { click: (event) => { event.stopPropagation(); answer(ring, 'dismiss'); } },
          }),
        ],
      });
    });
    const node = el('div', {
      class: 'hd-alarm-ring',
      attrs: { role: 'alertdialog', 'aria-label': alarm?.label ? `Alarm: ${isolate(alarm.label)}` : 'Alarm', 'data-alarm': lead.alarm_id },
      children: [
        el('div', { class: 'hd-alarm-ring__time', children: [el('span', { text: time }), el('small', { text: ampm })] }),
        el('div', { class: 'hd-alarm-ring__label', text: alarm?.label || 'Alarm', attrs: { ...NAME } }),
        el('div', {
          class: 'hd-alarm-ring__actions',
          children: [
            button(`Snooze ${minutes} min`, 'snooze', 'is-snooze'),
            button('Dismiss', 'dismiss', 'is-dismiss'),
          ],
        }),
        ...(others.length ? [el('div', { class: 'hd-alarm-ring__others', children: others })] : []),
      ],
    });
    // Touches on the view are the view's: none reaches a board or a saver behind it.
    for (const type of ['pointerdown', 'touchstart', 'mousedown']) {
      node.addEventListener(type, (event) => event.stopPropagation());
    }
    if (view?.isConnected) view.replaceWith(node);
    view = node;
    if (!surface) {
      surface = manager?.request?.({
        key: 'alarm-ring',
        layer: 'alarm',
        // Over a held finger too: an alarm does not wait for somebody to let go.
        urgent: true,
        show: place,
        resume: place,
        suspend: () => {},
        // No Back: an alarm is answered by Snooze or Dismiss, never by a stray key.
        onEnd: () => { surface = null; },
      }) ?? null;
    }
    if (!surface || surface.front) place();
  }

  restore();
  /* The last body, kept for a page that loads again with the server away
   * (LAST_KEY), and taken back now if nothing newer has arrived. */
  const lastKey = panelId ? `${LAST_KEY}${panelId}` : null;
  if (storage && lastKey) {
    try {
      const kept = JSON.parse(storage.getItem(lastKey) ?? 'null');
      if (kept && clock() - (Number(kept.saved) || 0) < LAST_KEEP_MS) restoreAlarms(kept.body, kept.skew);
    } catch {
      // Unreadable: the first push says what rings.
    }
  }
  const unkeepLast = onAlarms((state) => {
    if (!storage || !lastKey) return;
    try {
      const { alarms, upcoming, ringing, revision, now, zone, covered_ms: coveredMs } = state;
      storage.setItem(lastKey, JSON.stringify({ body: { alarms, upcoming, ringing, revision, now, zone, covered_ms: coveredMs }, skew: alarmSkew(), saved: clock() }));
    } catch {
      // Quota or a refusing store: the page still rings for as long as it lives.
    }
  });
  // The app answering (or its press landing) moves what may ring here now.
  const onNative = () => update(getAlarms());
  target.addEventListener?.(ANSWERED_EVENT, onNative);

  // A snooze running out is a ring coming back: checked on the clock, not only
  // on a push. The next ring's file is fetched on the clock too, as it nears.
  const timer = every(() => {
    if (unsent.size) sendUnsent();
    const state = getAlarms();
    if (claimed.length || view || state.ringing.length || answered.size || localRings(panelId, state, clock()).length) update(state);
    else prefetchNext(getAlarms());
  }, TICK_MS);

  return {
    update(state = getAlarms()) {
      // A push is the server back: whatever it has not heard yet goes now.
      if (unsent.size) sendUnsent();
      update(state);
    },
    /** The alarm ids ringing (audibly) on this page now. */
    ringing: () => [...claimed],
    destroy() {
      cancel(timer);
      unkeepLast();
      target.removeEventListener?.(ANSWERED_EVENT, onNative);
      stopRinging();
    },
  };
}
