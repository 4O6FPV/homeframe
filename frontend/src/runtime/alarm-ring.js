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
 * A tap that does not reach the server rings again here and says so, rather
 * than leaving somebody believing an alarm is off that the house still holds.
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

import { getAlarms, alarmById, localTime, nextUpcoming, ringingOn, serverNow, setAlarms } from '../core/alarms.js';
import { alarmSound } from '../core/alarm-sound.js';
import { NAME, el } from '../core/dom.js';
import { formatTime, isolate } from '../core/format.js';
import { getSurfaceManager } from '../core/surface-manager.js';
import { splitClock } from '../pages/window-day.js';

export const RING_EVENT = 'homeframe-alarm';
export const RING_GLOBAL = '__homeframeAlarmRinging';
/** How often a ringing screen re-wakes the glass and re-checks a snooze running out. */
const TICK_MS = 5000;
const WAKE_EVERY_MS = 20_000;
/** How long before the next ring its sound file is fetched and held. */
const PREFETCH_MS = 2 * 3600 * 1000;

/** How an alarm's sound rises: its rise time and end volume (the contract's defaults when absent). */
export function soundSettings(alarm) {
  const rise = Number(alarm?.rise_seconds);
  const volume = Number(alarm?.volume);
  return {
    rise: Number.isFinite(rise) && rise >= 0 ? Math.min(rise, 1800) : 60,
    volume: Number.isFinite(volume) && volume > 0 ? Math.min(volume, 100) / 100 : 0.8,
  };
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
}) {
  /* Alarms answered on this glass, by id, with the revision they were answered
   * at: hidden until the server's state moves past it (its reply, or a push). */
  const answered = new Map();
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

  function ringingNow(state) {
    for (const [id, revision] of [...answered]) if (state.revision > revision) answered.delete(id);
    return ringingOn(panelId, state, clock()).filter((ring) => !answered.has(ring.alarm_id));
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
    answered.set(ring.alarm_id, state.revision);
    // Silent and gone at once: the round trip is not something to lie awake through.
    update(state);
    try {
      const reply = await api?.alarmAction?.(ring.alarm_id, action);
      if (reply) setAlarms(reply);
    } catch (error) {
      // 409: it was not ringing any more (another screen answered it first). Nothing to undo.
      if (error?.status === 409) return;
      answered.delete(ring.alarm_id);
      notify(action === 'snooze' ? 'Could not snooze: the alarm is still on' : 'Could not turn the alarm off', 'warning');
      update(getAlarms());
    }
  }

  function timeOf(ring, alarm) {
    const at = Number(ring.occurrence_at);
    const text = at ? formatTime(new Date(localTime(at))) : alarm?.time ?? '';
    return splitClock(text);
  }

  function show(rings, state) {
    const [lead, ...rest] = rings;
    const alarm = alarmById(lead.alarm_id, state);
    const [time, ampm] = timeOf(lead, alarm);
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

  // A snooze running out is a ring coming back: checked on the clock, not only
  // on a push. The next ring's file is fetched on the clock too, as it nears.
  const timer = every(() => {
    if (claimed.length || view || getAlarms().ringing.length) update(getAlarms());
    else prefetchNext(getAlarms());
  }, TICK_MS);

  return {
    update,
    /** The alarm ids ringing (audibly) on this page now. */
    ringing: () => [...claimed],
    destroy() {
      cancel(timer);
      stopRinging();
    },
  };
}
