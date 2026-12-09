/**
 * The bedside face (window config `face: "bedside"`; the bedside board
 * template, backend core/board_templates.py): the window's glance as a
 * bedside clock.
 *
 * The time very large in tabular figures, so the digits do not shuffle as
 * the minutes turn, and under it the next alarm on this screen ("Alarm 6:30
 * AM · Work", "No alarm", "Alarm skipped"). A tap on that line, or on the
 * Alarms button beside it, opens the Alarms sheet (window-alarms.js). The
 * room's tiles stay below as the bedroom board has them.
 *
 * At night (the window's own night: the sleep entity, else the clock window)
 * the face is the window's warm dark, with the clock in a deep red: the color
 * that disturbs dark-adapted eyes least, and the one a bedside clock is
 * expected to be (runtime/css/pages/alarms.css).
 *
 * Day and night, the album behind it differs: by day the pictures show as on
 * any window board; at night, awake, they stay but dimmed far down (the root's
 * `hd-bedside` class, held while a bedside face is mounted, lets alarms.css
 * lift the window's night "no photo" to a faint one), so the red clock leads
 * and the panel does not light the room. At rest at night it is all dark.
 *
 * Not a runtime of its own: rest, the saver, the sheets and the kept pages are
 * the window's, unchanged; this only adds to the glance.
 */

import {
  alarmById, getAlarms, getLocalSnoozes, localTime, nextRing, onAlarms, onLocalSnoozes, rawNextOccurrence, ringsOn, serverNow,
} from '../core/alarms.js';
import { el, setText } from '../core/dom.js';
import { formatTime, isolate } from '../core/format.js';
import { getSleepSound, onSleepSound, setSleepSound } from '../core/sleep-sound.js';
import { hasVolume, volumeSheet } from './window-volume.js';
import { wallSoundPart } from './window-menu.js';
import { chip } from './window-parts.js';
import { formatLocale, t } from '../core/i18n.js';
import { busyUntil, lazyPart } from '../core/lazy.js';

/* The alarms sheet (with its editor) and the sleep sounds sheet
 * (window-bedside-sheets.js): code loaded on demand, opened by a person at the
 * bedside and fetched ahead in idle time (core/lazy.js). */
export const bedsideSheets = lazyPart('alarms and sleep sounds', () => import('./window-bedside-sheets.js'));

const DAY = 24 * 3600 * 1000;

/**
 * The bedside faces mounted now. Counted, not toggled: the renderer mounts a
 * republished window before it destroys the old one (as pages/window.js keeps
 * its night windows).
 */
const bedsides = new Set();
function markRoot(doc) {
  doc.documentElement?.classList.toggle('hd-bedside', bedsides.size > 0);
}

/** "6:30 AM", or "Wed 6:30 AM" when it is more than a day away. */
function whenText(date, now) {
  const time = formatTime(date);
  if (date - now < DAY) return time;
  return `${date.toLocaleDateString(formatLocale(), { weekday: 'short' })} ${time}`;
}

/**
 * The next-alarm line for this panel: `{ text, kind }`, kind one of
 * `next`, `snoozed`, `skipped`, `none`. Pure, for the tests.
 */
export function nextAlarmLine(state, panelId, now = new Date(), local = getLocalSnoozes()) {
  const here = (entry) => !panelId || ringsOn(entry, panelId);
  // A snooze taken here while the server was away (#97): the server does not
  // know it yet, and this screen's own clock says when it rings again.
  const mine = local.find((entry) => Number(entry.until) > now.getTime());
  const snoozed = mine ? null : state.ringing.find((ring) => here(ring) && Number(ring.snoozed_until) > serverNow(now.getTime()));
  if (mine || snoozed) {
    const until = new Date(mine ? mine.until : localTime(snoozed.snoozed_until));
    return { text: `Snoozed until ${formatTime(until)}`, kind: 'snoozed' };
  }
  // The server's next ring; with the server away past it, the alarm's own rule (#217).
  const next = nextRing(panelId, state, now.getTime());
  const nextAt = next ? new Date(localTime(next.at)) : null;
  // An alarm whose next occurrence is skipped: said when that skipped one
  // would have come first, so "No alarm" is never shown over a skipped morning.
  const skipped = state.alarms
    .filter((alarm) => alarm.enabled !== false && alarm.skip_next && here(alarm))
    .map((alarm) => rawNextOccurrence(alarm, now))
    .filter(Boolean)
    .sort((a, b) => a - b)[0];
  if (skipped && (!nextAt || skipped < nextAt)) {
    return { text: nextAt ? `Alarm skipped · next ${whenText(nextAt, now)}` : 'Alarm skipped', kind: 'skipped' };
  }
  if (!next) return { text: 'No alarm', kind: 'none' };
  const label = alarmById(next.alarm_id, state)?.label;
  return { text: [`Alarm ${whenText(nextAt, now)}`, isolate(label)].filter(Boolean).join(' · '), kind: 'next' };
}

/** The bedside part of a window face: `w` is the face's shared state (pages/window.js). */
export function installBedside(w) {
  if (w.config.face !== 'bedside') {
    Object.assign(w, { paintAlarm: () => {}, releaseBedside: () => {} });
    return;
  }
  const { root, timeNode, dateNode } = w;
  root.classList.add('hd-win--bedside');
  const doc = root.ownerDocument ?? document;
  bedsides.add(root);
  markRoot(doc);

  const lineText = el('span');
  const line = el('button', {
    class: 'hd-win__alarm',
    attrs: { type: 'button', 'data-control': '' },
    children: [lineText],
    on: { click: () => openAlarms(line) },
  });
  const button = chip('Alarms', () => openAlarms(button), { iconName: 'clockOutline' });
  button.classList.add('hd-win__alarms-btn');
  // Beside it, the sleep sounds: what the button says is what is playing.
  const sleepButton = chip('Sleep sounds', () => openSheet(({ sleepSheet }) => sleepSheet(w), sleepButton), { iconName: 'sleep' });
  sleepButton.classList.add('hd-win__alarms-btn', 'hd-win__sleep-btn');
  const sleepText = sleepButton.querySelector('span');
  const paintSleep = (state) => {
    sleepButton.classList.toggle('is-solid', Boolean(state.playing));
    setText(sleepText, state.playing ? 'Sleep sound on' : 'Sleep sounds');
  };
  const stopSleep = onSleepSound(paintSleep);
  paintSleep(getSleepSound());
  // What it is playing now, for a page that loaded after it started.
  if (w.live.panelId) w.live.api?.sleepSound?.(w.live.panelId).then(setSleepSound, () => {});
  // And the tablet's volume, on a screen that has one (a Pi's answer is a 409).
  let volumeNow = null;
  // Round, an icon only: with its words the row wrapped on the bedside tablet and
  // pushed the tiles off the bottom of the glass (2026-11-03).
  // A wall screen with a speaker or a microphone of its own (a Pi or a PC)
  // has the button too, over its own levels (window-sound.js, loaded on demand).
  let wallSound = null;
  const openVolume = () => {
    if (!wallSound) {
      w.openBuilt(volumeSheet(w, { levels: volumeNow, onChange: (l) => { volumeNow = l; } }));
      return;
    }
    wallSoundPart.load().then(
      (part) => w.openBuilt(part.wallSoundSheet(w, { sound: wallSound, onChange: (s) => { wallSound = s; } })),
      (error) => console.error('homeframe: the volume sheet could not be loaded', error),
    );
  };
  const askWallSound = () => {
    w.live.api?.wallSound?.(w.live.panelId).then((reply) => {
      if (!reply?.speaker && !reply?.microphone) return;
      wallSound = reply;
      volumeButton.hidden = false;
    }, () => {});
  };
  const volumeButton = chip('', openVolume, { iconName: 'volumeHigh', label: t('sound.title') });
  volumeButton.classList.add('hd-win__alarms-btn');
  volumeButton.hidden = true;
  if (w.live.panelId) {
    w.live.api?.volume?.(w.live.panelId).then((reply) => {
      volumeNow = reply?.levels ?? null;
      volumeButton.hidden = !hasVolume(reply);
      if (!hasVolume(reply)) askWallSound();
    }, askWallSound);
  }
  const row = el('div', { class: 'hd-win__alarm-row', children: [line, button, sleepButton, volumeButton] });
  // Straight under the time, above the date: the line a bedside clock is read for.
  const time = timeNode.parentNode;
  time.parentNode.insertBefore(row, dateNode);

  function paintAlarm() {
    const { text, kind } = nextAlarmLine(getAlarms(), w.live.panelId ?? null);
    if (!w.changed('alarm', `${kind}|${text}`)) return;
    setText(lineText, text);
    line.dataset.kind = kind;
    line.setAttribute('aria-label', `${text}. Open the alarms`);
  }

  /* The bedside's own sheets are code on demand (`bedsideSheets`), in memory
   * by now unless the tap beat the fetch ahead: then the sheet opens once the
   * code is here, the pressed control busy until then, unless the glass went
   * elsewhere meanwhile. */
  function openSheet(make, origin) {
    if (bedsideSheets.loaded) {
      w.openBuilt(make(bedsideSheets.loaded));
      return;
    }
    const at = w.nav?.path?.();
    busyUntil(origin, bedsideSheets.load().then((part) => {
      if (w.nav?.path?.() === at) w.openBuilt(make(part));
    }, (error) => console.error('homeframe: the sheet could not be loaded', error)));
  }

  function openAlarms(origin) {
    openSheet(({ alarmsSheet }) => alarmsSheet(w), origin);
  }

  const stop = onAlarms(paintAlarm);
  const stopLocal = onLocalSnoozes(() => paintAlarm());
  paintAlarm();
  const release = () => {
    stop();
    stopLocal();
    stopSleep();
    bedsides.delete(root);
    markRoot(doc);
  };
  Object.assign(w, { paintAlarm, openAlarms, releaseBedside: release });
}
