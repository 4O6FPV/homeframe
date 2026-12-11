/**
 * A Frame's corner: the time, the date, the weather, the next event and the
 * photo's caption, each only when the Frame turned it on (models/frame.py
 * FrameExtras). Quiet by design: one corner, small, over a scrim that is a
 * shade of the photo under it (pages/frame-look.js `inkFor`).
 *
 * The words are the window's own (window-day.js), so a Frame and a wall say
 * the weather and the next event the same way.
 */

import { el, setText } from '../core/dom.js';
import { formatTime } from '../core/format.js';
import { formatLocale, t } from '../core/i18n.js';
import { captionText } from '../core/photo-caption.js';
import { nextEventLine, splitClock, weatherLine } from './window-day.js';
import { alertLine, alertsIn } from '../core/weather-alerts.js';

/** First `weather.` entity in view, when the Frame names none. */
function firstWeather(states) {
  return Object.keys(states ?? {}).find((id) => id.startsWith('weather.')) ?? null;
}

// The caption's words are shared with the resting wall (core/photo-caption.js).
export { captionText };

export function createCorner(extras = {}) {
  const time = el('div', { class: 'hd-frame__time' });
  const date = el('div', { class: 'hd-frame__date' });
  const weather = el('div', { class: 'hd-frame__line hd-frame__weather' });
  // An official weather alert in effect (core/weather-alerts.js), under the weather.
  const alert = el('div', { class: 'hd-frame__line hd-frame__alert is-blank', attrs: { role: 'status' } });
  const event = el('div', { class: 'hd-frame__line hd-frame__event' });
  const caption = el('div', { class: 'hd-frame__line hd-frame__caption' });
  const parts = [
    extras.time !== false && time,
    extras.date && date,
    extras.weather && weather,
    extras.weather && alert,
    extras.next_event && event,
    // Today's memories say so (#122) even on a Frame with no captions.
    (extras.caption || extras.memories) && caption,
  ].filter(Boolean);
  const root = el('div', {
    class: 'hd-frame__corner',
    // Read by nobody at the glass (nothing here is pressed), but a screen
    // reader on a plain browser hears what is shown, once, not every minute.
    attrs: { 'aria-live': 'off' },
    children: parts,
  });
  if (!parts.length) root.classList.add('is-empty');

  const state = { events: [], weatherState: null };

  return {
    root,
    /** The minute: time and date. */
    tick(now = new Date()) {
      if (extras.time !== false) {
        const [digits, meridiem] = splitClock(formatTime(now));
        time.replaceChildren(digits, ...(meridiem ? [el('span', { class: 'hd-frame__ampm', text: meridiem.toLowerCase() })] : []));
      }
      if (extras.date) {
        setText(date, now.toLocaleDateString(formatLocale(), { weekday: 'long', month: 'long', day: 'numeric' }));
      }
      if (extras.next_event) setText(event, nextEventLine(state.events, now));
      event.classList.toggle('is-blank', !event.textContent);
    },
    /** Live states: the weather. */
    states(states = {}, config = {}) {
      if (!extras.weather) return;
      const id = config.weather ?? firstWeather(states);
      setText(weather, weatherLine(id ? states[id] : null));
      weather.classList.toggle('is-blank', !weather.textContent);
      setText(alert, alertLine(alertsIn(states, id)));
      alert.classList.toggle('is-blank', !alert.textContent);
    },
    events(list) {
      state.events = Array.isArray(list) ? list : [];
      if (extras.next_event) {
        setText(event, nextEventLine(state.events));
        event.classList.toggle('is-blank', !event.textContent);
      }
    },
    caption(text) {
      if (!extras.caption && !extras.memories) return;
      setText(caption, text ?? '');
      caption.classList.toggle('is-blank', !caption.textContent);
      caption.setAttribute('aria-label', text ? t('frame.caption', { text }) : '');
    },
  };
}
