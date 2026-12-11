/**
 * The window's glance (pages/window.js): the clock, the day's lines (weather,
 * calendar, what is playing, family notes), the next hours on a big screen, and
 * the quiet row of the lock pill, the faces and the house menu's button.
 */

import { alertLine, alertsOf } from '../core/weather-alerts.js';
import { previewPins } from '../runtime/preview-pins.js';
import { settleRepaint } from '../core/motion.js';
import { el, setText } from '../core/dom.js';
import { formatTime, friendlyName, isolate } from '../core/format.js';
import { t, formatLocale } from '../core/i18n.js';
import { getNotes } from '../core/notes.js';
import { haAway, needsHouse } from '../core/health.js';
import { pictureFor } from '../widgets/people.js';
import { glyph, idOf, idsOf } from './window-common.js';
import {
  briefLeaveLine, briefNames, dayWeatherLine, hourStrip, isMorningFor, joinNames, leaveByLine, nextEventLines,
  countdownLines, personBriefLines, roomBriefLines, splitClock, todayLines, trashLine, tripLine, weatherLine, withBriefEvents,
} from './window-day.js';
import { faceCircle, lineWords } from './window-parts.js';
import { contactName } from './window-sheets.js';
import { setDialTime } from './window-viz.js';

/**
 * The house's weather when the board names none: Home Assistant's default
 * Met.no entity (`weather.forecast_home`) when it has one, else its first
 * weather entity. It used to be that name or nothing, which is a new house's
 * name and not every house's.
 */
export function houseWeather(states = {}) {
  const ids = Object.keys(states ?? {}).filter((id) => id.startsWith('weather.')).sort();
  return ids.includes('weather.forecast_home') ? 'weather.forecast_home' : ids[0] ?? null;
}

/** The glance part of a window face: `w` is the face's shared state (pages/window.js). */
export function installGlance(w) {
  const { config, root, timeNode, ampmNode, dateNode, linesNode, hoursNode, quietNode } = w;

  function paintClock() {
    const now = new Date();
    const [time, ampm] = splitClock(formatTime(now));
    const turned = timeNode.textContent !== time;
    setText(timeNode, time);
    setText(ampmNode, ampm);
    // The new minute into every buffer of the wall's swapchain (core/motion.js
    // settleRepaint): painted into one, the Pi 5 presented old and new digits
    // in turn, "11:00 11:01 11:00 11:01", until something else repainted the
    // corner (the kitchen, 2026-11-28 23:00). The saver's and ambient clocks
    // always did this; the window face's never had.
    if (turned) settleRepaint(timeNode.parentElement ?? timeNode);
    // The dial's hands (window-viz.js), drawn only where a theme shows the dial.
    if (turned) setDialTime(root, now);
    const morning = config.morning ?? { from: '05:00', until: '10:00' };
    const hhmm = now.toTimeString().slice(0, 5);
    // The brief's people by name: everyone in this room, or the one in front of it, or the phone's own.
    const name = joinNames(briefNames(w.brief));
    // The greeting is English (no catalog holds it yet): beside an Arabic
    // date it is isolated, so its words keep their order (format.js isolate;
    // a left-to-right page's line is unchanged).
    const greeting = previewPins().morning || (hhmm >= morning.from && hhmm < morning.until) ? ` · ${isolate(`Good morning${name ? `, ${name}` : ''}`)}` : '';
    setText(dateNode, now.toLocaleDateString(formatLocale(), { weekday: 'long', month: 'long', day: 'numeric' }) + greeting);
  }

  function line(iconName, text) {
    return el('div', { class: 'hd-win__line', children: [glyph(iconName), el('span', { text })] });
  }

  function paintLines(states) {
    const weatherId = idOf(config.weather) ?? w.live.dashboard?.chrome?.weather_entity ?? houseWeather(w.live.states);
    const out = [];
    const morning = isMorningFor(config, states);
    root.classList.toggle('is-morning', morning);
    if (morning && w.brief?.people?.length) {
      // Everyone in this room's brief together (both in bed in the bedroom),
      // named, in no more lines than one person's brief takes: six past the
      // weather on a big screen, four on the desk's.
      out.push(...roomBriefLines(w.brief, {
        dayWeather: dayWeatherLine(w.daily, w.hourly), budget: w.roomy() ? 6 : 4, events: w.events, states,
      }));
    } else if (morning && w.brief?.person) {
      // One person's morning brief (backend brief/): the server sends it only
      // to a screen in their room, one that recognized them, or their phone.
      out.push(...personBriefLines(w.brief, { dayWeather: dayWeatherLine(w.daily, w.hourly), count: w.roomy() ? 3 : 2, states }));
    } else if (morning) {
      // The morning brief: the day, not the hour. The house's brief adds the
      // events and leave-by of the people who share theirs on every screen.
      const day = dayWeatherLine(w.daily, w.hourly);
      if (day) out.push(['weather', day]);
      for (const text of todayLines(withBriefEvents(w.events, w.brief))) out.push(['calendar', text]);
      for (const id of idsOf(config.morning?.leave_by) ?? []) {
        const text = leaveByLine(id, states?.[id], new Date(), states);
        if (text) out.push(['car', text]);
      }
      for (const leave of w.brief?.leave_by ?? []) {
        const text = briefLeaveLine(leave, new Date(), states);
        if (text) out.push(['car', text]);
      }
    } else {
      const weather = weatherLine(states?.[weatherId], w.hourly);
      if (weather) out.push(['weather', weather]);
      // A big screen (the kitchen's and bedroom's 15") has room for more of
      // the day; the desk's 7" keeps one line of each.
      for (const next of nextEventLines(w.events, new Date(), w.roomy() ? 2 : 1)) out.push(['calendar', next]);
    }
    // An official weather alert (core/weather-alerts.js), under the weather.
    const alerts = alertsOf(states?.[weatherId]);
    if (alerts.length) out.splice(out.findIndex(([icon]) => icon === 'weather') + 1, 0, ['alert', alertLine(alerts)]);
    // The house's next trip, morning and evening: "Vietnam in 4 days".
    const trip = tripLine(w.trip, w.brief);
    if (trip) out.push(['airplane', trip]);
    // Birthdays and big days the household typed in (Household → Countdowns).
    for (const text of countdownLines(w.countdowns, w.roomy() ? 2 : 1)) out.push(['calendar', text]);
    // Trash day (Household → Countdowns → Trash day): the evening before and on the day.
    const trash = trashLine(w.trash);
    if (trash) out.push([w.trash.recycling ? 'autorenew' : 'calendar', trash]);
    // Tonight's dinner from the meal plan (window-meals.js), morning and evening.
    for (const text of w.mealLines?.(morning) ?? []) out.push(['food', text]);
    // What this room is playing leads the lines, at rest too.
    const np = w.nowPlaying(states);
    if (np) out.unshift(['music', [np.title, np.artist].filter(Boolean).map(isolate).join(' · ')]);
    // Family notes, the same ones the TVs show (backend tv/notes.py): quiet
    // lines, newest first, two on a big screen and one on the desk's.
    // A note the brief already gave its person ("Alex: call the plumber") is not said twice.
    const briefNotes = !morning ? []
      : w.brief?.people?.length ? w.brief.people.flatMap((person) => person.notes ?? [])
      : w.brief?.person ? w.brief.notes ?? [] : [];
    const notes = getNotes().filter((item) => !briefNotes.some((text) => String(item.text).endsWith(text)));
    for (const item of notes.slice(0, w.roomy() ? 2 : 1)) out.push(['textBox', isolate(item.text)]);
    for (const extra of config.lines ?? []) {
      const s = states?.[extra.entity];
      const said = lineWords(s);
      if (said) out.push([extra.icon ?? 'clockOutline', `${isolate(extra.label ?? friendlyName(s, {}, extra.entity))} ${said}`]);
    }
    const hours = w.roomy() ? hourStrip(w.hourly) : [];
    if (w.changed('hours', JSON.stringify(hours))) {
      hoursNode.hidden = !hours.length;
      hoursNode.replaceChildren(...hours.map((h) => el('div', {
        class: 'hd-win__hour',
        children: [el('span', { text: h.at }), el('b', { text: h.temp }), ...(h.wet ? [el('small', { text: h.wet })] : [])],
      })));
    }
    if (!w.changed('lines', JSON.stringify(out))) return;
    linesNode.replaceChildren(...out.map(([icon, text]) => line(icon, text)));
  }

  function paintQuiet(states) {
    const peopleIds = idsOf(config.people) ?? Object.keys(states ?? {}).filter((id) => id.startsWith('person.'));
    const lockIds = idsOf(config.locks) ?? Object.keys(states ?? {}).filter((id) => id.startsWith('lock.'));
    const signature = JSON.stringify([
      w.alerts.filter((a) => !a.popup).map((a) => a.name || a.text),
      lockIds.map((id) => states?.[id]?.state),
      peopleIds.map((id) => [states?.[id]?.state, pictureFor(id, states?.[id])]),
      haAway(),
    ]);
    if (!w.changed('quiet', signature)) return;
    const locks = idsOf(config.locks) ?? Object.keys(states ?? {}).filter((id) => id.startsWith('lock.'));
    // A lock is open when unlocked; a garage door (a cover) when it is not shut; a
    // door or gate contact when it reads on. The contacts were the old boards'
    // "Doors & gates": the window left them out and an open gate said "All
    // secure" (2026-10-28).
    const isOpen = (id) => (id.startsWith('cover.')
      ? !['closed', 'closing', 'unavailable', 'unknown'].includes(states?.[id]?.state)
      : id.startsWith('binary_sensor.') ? states?.[id]?.state === 'on'
      : states?.[id]?.state === 'unlocked');
    const open = locks.filter(isOpen);
    const openText = (id) => (id.startsWith('cover.')
      ? t('glance.open', { name: friendlyName(states[id], {}, id).replace(/^garage door garage door$/i, 'Garage door') })
      : id.startsWith('binary_sensor.') ? t('glance.open', { name: contactName(states[id], id) })
      : t('glance.unlocked', { name: friendlyName(states[id], {}, id).replace(/ lock$/i, '') }));
    const known = locks.filter((id) => states?.[id] && states[id].state !== 'unavailable');
    const needs = w.alerts.filter((a) => !a.popup);
    const pill = needs.length
      ? el('button', {
          class: ['hd-win__pill', 'is-attention'],
          attrs: { type: 'button', 'data-control': '' },
          children: [glyph('alert'), el('span', {
            text: t('glance.attention', { name: needs[0].name || needs[0].text, more: needs.length - 1 }),
          })],
          on: { click: w.openAttention },
        })
      /* Home Assistant away (#180): the doors' states are the last it sent,
       * and "All secure" from before is a claim nobody can make now. Unknown,
       * said calmly: its own words and glyph and a dashed edge (not color
       * alone), the reason as its description; a press opens the doors' sheet,
       * which says why. Back to the truth when Home Assistant is. */
      : known.length && haAway() && needsHouse(locks)
      ? el('button', {
          class: ['hd-win__pill', 'is-unknown'],
          attrs: { type: 'button', 'data-control': '', 'aria-description': t('house.away') },
          children: [glyph('helpCircle'), el('span', { text: t('glance.unknown') })],
          on: { click: w.openLocks },
        })
      : known.length
      ? el('button', {
          class: ['hd-win__pill', open.length ? 'is-attention' : 'is-ok'],
          attrs: { type: 'button', 'data-control': '' },
          children: [glyph(open.length ? 'lockOpen' : 'shieldHome'),
            el('span', { text: open.length ? openText(open[0]) : t('glance.allSecure') })],
          on: { click: w.openLocks },
        })
      : null;
    const everyone = idsOf(config.people) ?? Object.keys(states ?? {}).filter((id) => id.startsWith('person.'));
    // As many faces as the corner holds, whoever is home first, the rest a "+N"
    // that opens People: eight faces ran the row over the clock on the bedside
    // and squeezed the pill and ⋮ to slivers on a phone (UI sign-off, edge house).
    // And by the glass's width: faces are a finger wide (66 px on a 5-inch panel), and six
    // of them with the pill and the menu ran the row off an 800 px glass (#208).
    const narrow = (w.root?.clientWidth || globalThis.innerWidth || 1280) < 900;
    const room = w.phone || narrow ? 2 : w.roomy() && config.face !== 'bedside' ? 6 : 3;
    const ordered = everyone.length > room
      ? [...everyone].sort((a, b) => (states?.[b]?.state === 'home') - (states?.[a]?.state === 'home'))
      : everyone;
    const people = ordered.slice(0, room);
    const more = everyone.length - people.length;
    const faces = people.map((id) => {
      const s = states?.[id];
      const name = w.personName(id, s);
      const img = w.faceImage(id, s);
      return el('button', {
        class: ['hd-win__face', s?.state === 'home' ? 'is-home' : 'is-away'],
        attrs: { type: 'button', 'data-control': '', title: `${isolate(name)} · ${s?.state === 'home' ? 'home' : 'away'}` },
        children: [faceCircle([img])],
        on: { click: () => w.openPeople() },
      });
    });
    if (more > 0) {
      faces.push(el('button', {
        class: ['hd-win__face', 'is-more'],
        attrs: { type: 'button', 'data-control': '', 'aria-label': `${more} more people` },
        children: [faceCircle([el('span', { text: `+${more}` })])],
        on: { click: () => w.openPeople() },
      }));
    }
    quietNode.replaceChildren(...[pill, ...faces, w.moreButton].filter(Boolean));
  }

  async function refreshForecast() {
    const weatherId = idOf(config.weather) ?? w.live.dashboard?.chrome?.weather_entity ?? houseWeather(w.live.states);
    try {
      w.hourly = await w.live.api?.getForecast?.(weatherId, 'hourly') ?? [];
    } catch {
      w.hourly = [];
    }
    try {
      w.daily = await w.live.api?.getForecast?.(weatherId, 'daily') ?? [];
    } catch {
      w.daily = [];
    }
    paintLines(w.live.states);
  }

  async function refreshEvents() {
    const now = new Date();
    try {
      w.events = await w.live.api?.getCalendarEvents?.(
        config.calendars ?? [], now, new Date(now.getTime() + 2 * 86400_000),
      ) ?? [];
    } catch {
      w.events = [];
    }
    paintLines(w.live.states);
  }

  /* The brief for this screen (backend brief/): whose it is is the server's
   * call, from who is in the room or in front of the screen. Read with the
   * calendar, on wake, and when a face is recognized. */
  async function refreshBrief() {
    if (typeof w.live.api?.brief !== 'function') return;
    w.brief = await w.live.api.brief();
    paintClock();
    paintLines(w.live.states);
  }

  /* The trip countdown (backend trips/): the same line every screen says. Read
   * with the calendar and on wake; the server keeps its own read, so this is cheap. */
  async function refreshTrip() {
    if (typeof w.live.api?.trip !== 'function') return;
    w.trip = await w.live.api.trip();
    if (typeof w.live.api?.countdowns === 'function') w.countdowns = await w.live.api.countdowns();
    if (typeof w.live.api?.trashDay === 'function') w.trash = await w.live.api.trashDay();
    paintLines(w.live.states);
  }

  Object.assign(w, { paintClock, paintLines, paintQuiet, refreshForecast, refreshEvents, refreshBrief, refreshTrip });
}
