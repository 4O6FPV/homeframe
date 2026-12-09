/**
 * The screen's own sunrise before an alarm (#85): a warm glow that rises over
 * the minutes before the ring, on the screens the alarm rings on, so a bedside
 * tablet with no smart bulb near it is the wake light.
 *
 * The alarm says so (`wake.screen`, with `wake.lead_minutes`; backend
 * alarms/wake.py ScreenRises). The server lights the glass and brings its
 * backlight from 1 % to full over the same minutes; a dark face at full
 * backlight lights nothing, so the page draws the light: deep red at first,
 * warm white by the alarm time, over the board, its sheets and the saver, and
 * under the ring (runtime/alarm-ring.js), which takes over at the alarm time.
 *
 * It is a function of the clock and the last alarms body, as the ring is
 * (core/alarms.js `nextRing`): a screen that lost the server during the night
 * still glows, as far as its backlight is on.
 *
 * A tap hides it until that alarm has rung: somebody is up and wants the
 * screen. The backlight goes on rising.
 *
 * A light only. It makes no sound and touches no volume, and it knows nothing
 * of the ring: whatever happens here, the alarm rings (alarm-ring.js listens
 * for itself). A screen whose backlight nobody can set (a browser tab, a wall
 * with no agent) shows the glow at the level it has, and that is all.
 *
 * Nothing moves: the two colors step every few seconds, with no transition or
 * animation, so there is nothing for reduced motion or the low tier to take
 * out.
 *
 * On demand (alarm-sunrise-boot.js fetches it on a screen that has such an
 * alarm): not in the start-up bundle, and neither are its styles.
 */

import cssUrl from './alarm-sunrise.css?url';
import { alarmById, getAlarms, localTime, nextRing, onAlarms, ringingOn, serverNow } from '../core/alarms.js';
import { el } from '../core/dom.js';
import { formatTime } from '../core/format.js';
import { t } from '../core/i18n.js';
import { lazySheet } from '../core/lazy.js';
import { splitClock } from '../pages/window-day.js';

/** How often the glow moves on a step: the server's own step is 30 s. */
export const TICK_MS = 5000;
/** How often a glowing screen says it is in use, so no idle rule rests it. */
const WAKE_EVERY_MS = 20_000;

/**
 * The rise this panel is in now: `{ alarm_id, at, progress }` (`at` on the
 * server's clock, `progress` 0 at the start of the lead time and 1 at the
 * alarm), or null. Only for the next ring here, and only when its alarm asks
 * for the screen. Pure.
 */
export function sunriseOf(panelId, alarms = getAlarms(), nowMs = Date.now()) {
  if (!panelId) return null;
  const next = nextRing(panelId, alarms, nowMs);
  const wake = next ? alarmById(next.alarm_id, alarms)?.wake : null;
  const lead = Number(wake?.lead_minutes) || 0;
  if (!wake?.screen || lead <= 0) return null;
  const at = Number(next.at);
  const now = serverNow(nowMs);
  const start = at - lead * 60_000;
  if (!(now >= start && now < at)) return null;
  return { alarm_id: next.alarm_id, at, progress: (now - start) / (at - start) };
}

/**
 * The light at `progress`: the glow's two colors (its heart, low on the glass,
 * and its edge) and whether the type on it should be dark. Deep red to warm
 * white, as a sky does. Pure.
 */
export function sunriseLight(progress) {
  const p = Math.min(1, Math.max(0, Number(progress) || 0));
  const hsl = (h, s, l) => `hsl(${Math.round(h)} ${s}% ${Math.round(l)}%)`;
  return {
    core: hsl(18 + 24 * p, 95, 6 + 84 * p),
    edge: hsl(8 + 26 * p, 90, 2 + 68 * p),
    bright: p >= 0.6,
  };
}

/**
 * The glowing part of a page. `wake` brings the glass up, as the ring's does;
 * `busy` says somebody is mid-task, and the glow waits for them.
 */
export function createAlarmSunrise({
  panelId,
  wake = () => {},
  busy = () => false,
  sheet = () => lazySheet(cssUrl),
  host = globalThis.document?.body,
  every = setInterval,
  cancel = clearInterval,
  clock = () => Date.now(),
}) {
  let view = null;
  /* The occurrence somebody hid the light for: `${alarm_id}|${at}`. */
  let hidden = '';
  let wokeAt = 0;
  /* Not drawn before its own sheet applies (or has had its chance): unstyled,
   * it would be a line of text under the board. */
  let styled = false;

  function remove() {
    view?.remove();
    view = null;
  }

  function build() {
    const node = el('div', {
      class: 'hd-sunrise',
      attrs: { role: 'region', 'aria-label': t('alarm.sunrise.name') },
      children: [
        el('div', { class: 'hd-sunrise__time', children: [el('span'), el('small')] }),
        el('div', { class: 'hd-sunrise__next' }),
        el('button', { class: 'hd-sunrise__hide', attrs: { type: 'button' }, text: t('alarm.sunrise.hide') }),
      ],
    });
    // A tap anywhere: the glow covers the board, so the whole of it is the way out.
    node.addEventListener('click', () => {
      hidden = node.dataset.rise ?? '';
      remove();
    });
    return node;
  }

  function update(state = getAlarms()) {
    try {
      draw(state);
    } catch (error) {
      // A light that cannot be drawn is no light; nothing else may notice.
      console.warn('homeframe: alarm sunrise failed', error);
      remove();
    }
  }

  function draw(state) {
    if (!styled) return;
    const rise = sunriseOf(panelId, state, clock());
    const key = rise ? `${rise.alarm_id}|${rise.at}` : '';
    // Ringing here: the ring has the glass (it draws over this anyway).
    if (!rise || key === hidden || ringingOn(panelId, state, clock()).length) {
      remove();
      return;
    }
    if (!view) {
      // Somebody mid-task (a finger down, typing, a sheet they are in): the
      // glow does not come down over it. It asks again at the next step.
      if (busy()) return;
      view = build();
      wokeAt = 0;
    }
    if (clock() - wokeAt >= WAKE_EVERY_MS) {
      wokeAt = clock();
      wake();
    }
    const light = sunriseLight(rise.progress);
    view.dataset.rise = key;
    view.style.setProperty('--hd-sunrise-core', light.core);
    view.style.setProperty('--hd-sunrise-edge', light.edge);
    view.classList.toggle('is-bright', light.bright);
    const [time, ampm] = splitClock(formatTime(new Date(clock())));
    const big = view.querySelector('.hd-sunrise__time span');
    const small = view.querySelector('.hd-sunrise__time small');
    if (big.textContent !== time) big.textContent = time;
    if (small.textContent !== ampm) small.textContent = ampm;
    const next = t('alarm.sunrise.next', { time: formatTime(new Date(localTime(rise.at))) });
    const line = view.querySelector('.hd-sunrise__next');
    if (line.textContent !== next) line.textContent = next;
    if (!view.isConnected) host?.appendChild(view);
  }

  const stop = onAlarms(update);
  const timer = every(() => update(), TICK_MS);
  Promise.resolve().then(sheet).catch(() => {}).then(() => {
    styled = true;
    update();
  });

  return {
    update,
    /** Whether the glow is on the glass now. */
    get shown() {
      return Boolean(view?.isConnected);
    },
    destroy() {
      cancel(timer);
      stop();
      remove();
    },
  };
}
