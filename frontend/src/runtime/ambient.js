/**
 * Ambient mode — the panel's resting state.
 *
 * A wall panel spends almost all of its life untouched, so what it looks like
 * idle *is* what the product looks like. Ours looked like a screen saver from
 * 2004: pure black, or a clock centered on pure black. Every product in this
 * category — Echo Show, Nest Hub, the Apple Home hub — treats the idle screen
 * as the primary one, because it is the only screen most people ever see.
 *
 * So this is not a screensaver with extras. It is a *second dashboard*, built
 * from the handful of things worth reading from across a room without touching
 * anything:
 *
 *   - the time, large enough to read from the doorway
 *   - the weather, because that is the other reason to glance at a wall
 *   - who is home, because on a family panel it is the question that gets
 *     asked out loud
 *   - anything genuinely wrong — a door left unlocked, a window left open —
 *     and *only* when it is wrong, so that the absence of a warning means
 *     something
 *
 * Two constraints shape the rest. It has to cost almost nothing, because it
 * runs for twenty hours a day on a Pi: one repaint a minute — on the minute
 * boundary, the same moment every other clock on the wall turns — and no
 * animation beyond a slow drift. And it has to move, because an OLED or an
 * IPS panel showing the same pixels for months will keep them — so the whole
 * block repositions itself every few minutes, the same reason a Nest Hub's
 * clock wanders.
 */

import { onAlerts, sinceText, visibleAlerts } from '../core/alerts.js';
import { chooseActive, liveProgressOf, whereText as roomsText } from './nowplaying.js';
import { NAME, el, icon as iconEl, resolvePicture, safeUrl, setText } from '../core/dom.js';
import { loadIgnored, withoutIgnored } from '../core/ignored.js';
import { formatState, friendlyName, isUnavailable, formatTime, firstChars, isolate } from '../core/format.js';
import { everyMinute } from '../core/minute.js';
import { settleRepaint } from '../core/motion.js';
import { ICONS, iconForEntity } from '../core/icons.js';
import { conditionLabel, isNightNow } from '../core/weather.js';
import { avatarStyle, loadPeople, onPeopleLoaded, personFor } from '../core/people.js';
import { formatLocale } from '../core/i18n.js';

/** How often the whole block moves, for burn-in. */
const DRIFT_MS = 5 * 60 * 1000;

/**
 * Nine resting places on a 3x3 grid, walked in an order that never puts the
 * block in the same third twice running — a drift that shuffles between two
 * neighboring spots is not a drift.
 */
/* Centered, and the drift is a nudge around center rather than a walk.
 *
 * This used to anchor in the left-hand third, by request, because the v1
 * composition wandered into the middle and read as accidentally centered. The
 * v2 artifact's resting face *is* centered — one column, the clock over the
 * date over the weather over who is home over what is next — so the reason for
 * anchoring left went away with the composition that caused it.
 *
 * Burn-in did not go away, though: this is a panel that is showing this screen
 * most of its life. So the offsets stay, small and in both directions, and the
 * order never repeats a neighbor.
 *
 * In pixels, not percent. 1ede087 brought in the full-glass wrap (`inset: 0`)
 * and these anchors as percentages together, and a percentage of the wrap is
 * a percentage of the GLASS: ±2.5% was ±48px on the kitchen's 1920x1080 and
 * the anchor-to-anchor hop up to 86x70px over three seconds — "the time and
 * the screen bounce around" (owner-reported, MEASURED 2026-09-15). Pixels of
 * the glyphs are what burn-in is about, so they are not multiplied by
 * `--hd-scale` either: |x| ≤ 22, |y| ≤ 20, every hop ≤ 48px, never the same
 * place twice running. A 259px clock's strokes are well over 8px wide, so
 * this still moves every pixel off its ink; the wrap's six-second ease keeps
 * the peak under ~12px/s, which nobody catches from across a room.
 */
const ANCHORS = [
  { x: -20, y: -14 }, { x: 12, y: 18 }, { x: -8, y: 8 },
  { x: 22, y: -10 }, { x: -14, y: 20 }, { x: 8, y: -20 },
];

export class AmbientScreen {
  /**
   * @param {object} options
   * @param {() => object} options.getStates  the live entity map
   * @param {() => object} options.config     `ambient` block from the dashboard
   */
  constructor({ getStates = () => ({}), config = () => ({}), api = null } = {}) {
    this._getStates = getStates;
    this._config = config;
    this._api = api;
    this._events = null;
    this._anchor = 0;
    this._tick = null;
    this._drift = null;
    this._root = null;
  }

  /** Build the layer. The caller mounts and owns it. */
  render() {
    const time = el('div', { class: 'hd-ambient__time' });
    const date = el('div', { class: 'hd-ambient__date' });
    const weather = el('div', { class: 'hd-ambient__wx' });
    // `__people`, matching the stylesheet and the resting-screen test — this
    // briefly read `__who`, and the row rendered unstyled on every wall while
    // the e2e red pointing at it was filed under fixture drift.
    const people = el('div', { class: 'hd-ambient__people' });
    const alerts = el('div', { class: 'hd-ambient__exrow' });
    const aside = el('div', { class: 'hd-ambient__cal' });

    /* One centered column, in the artifact's order.
     *
     * The resting face is most of the panel's life, so it answers the five
     * questions you glance up to ask, in the order you ask them: what time,
     * what day, what is it like out, who is here, and what is next. Anything
     * wrong goes last, as chips, because it is the exception.
     *
     * This replaced a two-column block anchored in the left-hand third. That
     * composition put a 770px arrangement in the top-left corner of a 1920x1080
     * wall with two thirds of the glass empty — reported from the kitchen as
     * "not aligned", and then, correctly, as not the design we agreed.
     */
    const playing = el('div', { class: 'hd-ambient__np' });
    const days = el('div', { class: 'hd-ambient__days' });

    const wrap = el('div', {
      class: 'hd-ambient__wrap',
      children: [time, date, weather, people, aside, days, alerts, playing],
    });

    this._root = el('div', {
      class: 'hd-ambient',
      children: [
        wrap,
        // Nothing on this screen is a control — the first touch wakes the
        // panel and is swallowed — so the one instruction it owes you is that
        // touching it does something at all.
        el('div', { class: 'hd-ambient__tapnote', text: 'Tap to wake' }),
      ],
    });
    this._refs = { wrap, time, date, weather, people, alerts, aside, days, playing };

    // The "what's playing" line auto-surfaces a player the same way the dock
    // does, so it owes the same house-wide ignore list — the car's player
    // the owner hid must not reappear on the resting screen. Kick the load once
    // here; `_paintPlaying` reads the shared cache it fills.
    loadIgnored();
    // Faces arrive after the first paint; the screen does not wait on them.
    loadPeople();
    this._offPeople = onPeopleLoaded(() => this.paint());
    // Repainted when the server's alert set changes, not on the minute
    // tick: a door unlocking at 3am should show up now, not in 59
    // seconds, and the tick is what everything else here runs on.
    this._offAlerts = onAlerts(() => this.paint());

    this.paint();
    this._place();
    // The real event list, fetched like the calendar widget fetches it. A
    // calendar *entity* only ever carries its own single next event, and the
    // resting screen was asked to show "the next few things" — that takes the
    // events API. The per-entity fallback still paints when this cannot.
    this._fetchEvents();
    this._eventsTimer = setInterval(() => this._fetchEvents(), 5 * 60 * 1000);
    this._eventsTimer?.unref?.();
    // On the boundary, like every other clock on the wall: a tick on a phase
    // of its own turned the minute up to twenty seconds late (core/minute.js).
    this._tick = everyMinute(() => this.paint());
    this._drift = setInterval(() => {
      this._anchor = (this._anchor + 1) % ANCHORS.length;
      this._place();
    }, DRIFT_MS);
    this._drift?.unref?.();

    return this._root;
  }

  destroy() {
    if (this._eventsTimer) {
      clearInterval(this._eventsTimer);
      this._eventsTimer = null;
    }
    this._offPeople?.();
    this._offAlerts?.();
    this._offPeople = null;
    this._tick?.();
    clearInterval(this._drift);
    this._tick = null;
    this._drift = null;
    this._root?.remove();
    this._root = null;
  }

  _place() {
    const anchor = ANCHORS[this._anchor] ?? ANCHORS[0];
    if (!this._refs) return;
    // A translate off center, not a position: the wrap is centered by the
    // flexbox and this only nudges it, so nothing has to be measured and the
    // composition cannot drift off the glass however small the panel is.
    // Pixels — see ANCHORS for why not percent.
    this._refs.wrap.style.transform = `translate(${anchor.x}px, ${anchor.y}px)`;
  }

  paint() {
    if (!this._refs) return;
    const now = new Date();
    const states = this._getStates() ?? {};
    const config = this._config() ?? {};

    // The meridiem set small beside the digits. As one string it rendered at
    // the full display size, and the P of PM leant into the date below.
    const clock = formatTime(now);
    const meridiem = clock.match(/^(.*?)\s*(AM|PM)$/i);
    if (meridiem) {
      this._refs.time.replaceChildren(
        meridiem[1],
        el('span', { class: 'hd-ambient__ampm', text: meridiem[2].toLowerCase() }),
      );
    } else {
      setText(this._refs.time, clock);
    }
    setText(
      this._refs.date,
      now.toLocaleDateString(formatLocale(), { weekday: 'long', month: 'long', day: 'numeric' }),
    );

    this._paintWeather(states, config);
    this._paintPeople(states, config);
    this._paintAlerts();
    this._paintAside(states, config);
    this._paintDays(states, config);
    this._paintPlaying(states);
    // The idle clock's last digit flashed old/new on the kitchen: the
    // stale-buffer class (c3a2339), mitigated at the source since the Vulkan
    // cure is blocklisted (tiers.py). The whole wrap, not the time node: this
    // paint rebuilds seven regions and any of them can be presented from a
    // stale buffer; the wrap's transparency group is exactly their union, and
    // settleRepaint spends nothing on a tier without a swapchain.
    settleRepaint(this._refs.wrap);
  }

  /**
   * What it is like, as blocks rather than a sentence.
   *
   * The artifact reads outside and inside side by side — a value and a key
   * under an icon each — because those are two answers to the same question
   * and comparing them is the point ("64 out, 71 in" is why you do or do not
   * open a window). The v1 face ran them together as one line with the day's
   * range appended, which reads as prose from three meters away.
   */
  _paintWeather(states, config) {
    const blocks = [];

    const entityId = config.weather ?? findFirst(states, 'weather.');
    const state = entityId ? states[entityId] : null;
    if (state && !isUnavailable(state)) {
      const unit = state.attributes?.temperature_unit ?? '°';
      const temperature = state.attributes?.temperature;
      blocks.push(el('div', {
        class: 'hd-ambient__b',
        children: [
          iconEl(iconForEntity(entityId, state), { size: 22 }),
          el('span', {
            class: 'hd-ambient__v',
            text: temperature === undefined ? '—' : `${Math.round(temperature)}${unit}`,
          }),
          el('span', {
            class: 'hd-ambient__k',
            // `conditionLabel`, not the raw state: it is the one place that
            // turns "partlycloudy" into "Partly cloudy" and knows "sunny"
            // after dark is "Clear". Two spellings of the weather on two
            // surfaces is the drift the shared helper exists to stop.
            text: `outside · ${conditionLabel(state.state,
              { isNight: isNightNow(states) }).toLowerCase()}`,
          }),
        ],
      }));
    }

    // The room's own thermometer, where the board names one. Not guessed:
    // this house has dozens of temperature sensors and the first found would
    // be a freezer as often as a room.
    const insideId = config.inside ?? config.inside_entity ?? null;
    const inside = insideId ? states[insideId] : null;
    if (inside && !isUnavailable(inside)) {
      blocks.push(el('div', {
        class: 'hd-ambient__b',
        children: [
          iconEl(ICONS.climate, { size: 22 }),
          el('span', {
            class: 'hd-ambient__v',
            // Built the same way as the outdoor figure rather than through
            // `formatState`, which puts a space before the unit: "64°F" beside
            // "77 °F" is two houses' worth of typography in one row.
            text: insideText(inside),
          }),
          el('span', { class: 'hd-ambient__k', text: 'inside' }),
        ],
      }));
    }

    this._refs.weather.replaceChildren(...blocks);
  }

  /**
   * Who is here, as a pill each.
   *
   * A sentence ("Nobody home", "Alex and Sam home") is one line to parse;
   * the artifact gives each person a chip with their face, their name and where
   * they are, so the answer is recognized rather than read. It also lets an
   * *away* person still appear with their zone, which the sentence could only
   * do by growing.
   */
  _paintPeople(states, config) {
    /* An empty list means "not configured", not "these zero people". The model
     * defaults `people` to `[]` and its docstring promises an unconfigured
     * dashboard finds every `person.` entity — an `Array.isArray` check read
     * that default as an explicit empty selection, so the resting screen said
     * nothing about who was home on every dashboard nobody had configured,
     * which is all of them. */
    const configured = Array.isArray(config.people) ? config.people : [];
    const ids = configured.length
      ? configured
      : Object.keys(states).filter((id) => id.startsWith('person.'));

    this._refs.people.replaceChildren(...ids.map((id) => {
      const state = states[id];
      const home = state?.state === 'home';
      const name = friendlyName(state, {}, id).split(' ')[0];
      const where = home
        ? 'home'
        : String(state?.state ?? 'away').replace(/_/g, ' ');
      const since = sinceText(
        state?.last_changed ? (Date.now() - Date.parse(state.last_changed)) / 1000 : null,
      );
      return el('div', {
        class: ['hd-ambient__person', home ? 'is-home' : null],
        children: [
          faceFor(id, states),
          el('span', {
            class: 'hd-ambient__pt',
            children: [
              el('b', { text: name, attrs: { ...NAME } }),
              el('span', { text: since ? `${isolate(where)} · ${since}` : where, attrs: since ? {} : { ...NAME } }),
            ],
          }),
        ],
      });
    }));
  }

  _paintAlerts() {


    // Taken from the server rather than derived here: an alert is a state plus
    // a *duration*, and a duration needs one clock. See `core/alerts.js`.
    //
    // Read-only here, unlike the summary strip and the board card, which offer
    // to fix what they report. This is the screensaver: the first touch wakes
    // the panel and is deliberately swallowed before it reaches anything
    // underneath. An actionable alert on this surface would either not work —
    // the tap having been eaten — or, worse, work on the *second* tap, so
    // somebody brushing the screen twice would close a garage door.
    //
    // Three at most. A resting screen is read from across a room in about a
    // second, and a fourth line is one nobody gets to.
    const found = visibleAlerts().slice(0, 3);

    /* Chips, not rows. "Idle faces report too" in the artifact: the resting
     * screen carries the same exceptions the status strip does, in the same
     * shape it uses — a bordered pill, brighter when it is an alert rather than
     * a note. Nothing when nothing is wrong; a row that is always present,
     * sometimes saying "all secure", trains you to stop reading it, and then it
     * is not there the night it matters. */
    this._refs.alerts.replaceChildren(
      ...found.map((alert) => {
        const since = sinceText(alert.seconds);
        return el('span', {
          class: ['hd-ambient__exline', `is-${alert.severity ?? 'warning'}`],
          children: [
            iconEl(ICONS.alert, { size: 15 }),
            el('span', { text: alert.text }),
            // "for 20 minutes" is the difference between a door somebody is
            // walking through and one that was left.
            since ? el('em', { class: 'hd-ambient__alert-age', text: `for ${since}` }) : null,
          ].filter(Boolean),
        });
      }),
    );
  }

  /**
   * What is next, and what the week looks like.
   *
   * The two things people check a wall for that are not the time: whether they
   * have to be somewhere, and whether to take a coat. Both are omitted when
   * there is nothing to say — a card reading "no events" is a card teaching you
   * to stop looking.
   */
  async _fetchEvents() {
    const config = this._config() ?? {};
    const calendarIds = Array.isArray(config.calendars) && config.calendars.length
      ? config.calendars
      : config.calendar ? [config.calendar] : [];
    if (!this._api || !calendarIds.length) return;
    try {
      const start = new Date();
      const end = new Date(start.getTime() + 7 * 24 * 3600 * 1000);
      const events = await this._api.getCalendarEvents(calendarIds, start, end);
      this._events = (events ?? [])
        .map((raw) => ({
          message: raw.summary ?? raw.title ?? '',
          start: Date.parse(raw.start?.dateTime ?? raw.start?.date ?? raw.start ?? '')
            || Number.POSITIVE_INFINITY,
          startText: raw.start?.dateTime ?? raw.start?.date ?? raw.start,
        }))
        .filter((event) => event.message)
        .sort((a, b) => a.start - b.start)
        .slice(0, 3);
      this.paint();
    } catch {
      // The fallback below still shows each calendar's own next event.
      this._events = null;
    }
  }

  /**
   * The days ahead, as a row.
   *
   * This came out with the two-column composition — the artifact's resting face
   * carries no forecast — and then the lower third of a 1920x1080 wall read as
   * empty, which it is: a centered column of five short things does not fill a
   * screen that shape. The answer was content rather than bigger type.
   *
   * So it is back, in the idle screen's own vocabulary instead of the bordered
   * card it used to live in: a day, a high, a low, four across, in the same
   * dim ink as everything else here. It is the second thing people check a wall
   * for that is not the time, and unlike the old version it costs one row.
   *
   * Absent when the weather entity is carrying no forecast — which is most of
   * the time, since Home Assistant moved forecasts out of attributes and into a
   * service. A row of empty day slots would be worse than no row.
   */
  _paintDays(states, config) {
    const weatherId = config.weather ?? findFirst(states, 'weather.');
    const state = weatherId ? states[weatherId] : null;
    // Skipping today: the block above already says what it is like now, and
    // "Today 74/62" under "64°F outside" is the same fact told twice.
    const days = forecastOf(state).slice(1, 5);
    const unit = state?.attributes?.temperature_unit ?? '';
    if (!days.length) {
      this._refs.days.replaceChildren();
      return;
    }
    this._refs.days.replaceChildren(...days.map((day) =>
      el('div', {
        class: 'hd-ambient__day',
        children: [
          el('span', { class: 'hd-ambient__dayname', text: day.label }),
          el('span', {
            class: 'hd-ambient__dayhigh',
            text: Number.isFinite(day.high) ? `${Math.round(day.high)}${unit}` : '—',
          }),
          Number.isFinite(day.low)
            ? el('span', { class: 'hd-ambient__daylow', text: `${Math.round(day.low)}${unit}` })
            : null,
        ].filter(Boolean),
      })));
  }

  /**
   * What is playing, as a line rather than a transport.
   *
   * USER-REPORTED: "the bar at the bottom shouldn't be there — maybe show if
   * something is playing lightly at the bottom, progress and where and what,
   * not the normal play bar."
   *
   * The dock's presence here was an earlier direct ask, and the information it
   * carried is worth keeping — what changed is the instrument. A resting screen
   * has no controls on it by design (the first touch wakes the panel and is
   * swallowed), so a row of transport buttons is a row of buttons that cannot
   * be pressed. The artifact says the same thing in one dim line.
   *
   * The progress is a hairline under the words rather than a scrubber, for the
   * same reason: it reports, it does not offer.
   */
  _paintPlaying(states) {
    // The ignore list applies here as it does to the dock — filter before the
    // pick, not after, or an ignored player (the car's) reaches the picker
    // and gets surfaced. `withoutIgnored` reads the cache `loadIgnored` filled
    // at mount; before it answers it is a pass-through, which is the same
    // "show everything" the feature-off behavior is.
    const visible = withoutIgnored(states);
    // `chooseActive` returns an entity id, not the state — the same picker the
    // dock uses, so the resting screen and the bar can never disagree about
    // which player the house is listening to.
    const activeId = chooseActive(visible, { includePaused: false });
    const active = activeId ? visible[activeId] : null;
    if (!active) {
      this._refs.playing.replaceChildren();
      return;
    }
    const attributes = active.attributes ?? {};
    const title = attributes.media_title ?? '';
    const artist = attributes.media_artist ?? attributes.media_series_title ?? '';
    const rooms = roomsText(activeId, visible);
    if (!title) {
      this._refs.playing.replaceChildren();
      return;
    }
    const progress = liveProgressOf(active);
    this._refs.playing.replaceChildren(...[
      el('span', {
        class: 'hd-ambient__nptext',
        text: [artist ? `${isolate(title)} — ${isolate(artist)}` : isolate(title), rooms].filter(Boolean).join(' · '),
      }),
      // Only where the player actually reports a position: a bar pinned at zero
      // for a radio stream is a bar that says the wrong thing all evening.
      Number.isFinite(progress)
        ? el('span', {
          class: 'hd-ambient__npbar',
          style: { '--np': `${Math.round(progress * 100)}%` },
        })
        : null,
      // Filtered, and spread. `replaceChildren` is not `el({children})` — it
      // stringifies whatever it is handed, so a `null` in the list becomes the
      // word "null" on the glass. Which is what the kitchen wall said under
      // "TV Audio · Living Room", the TV reporting no position.
    ].filter(Boolean));
  }

  /**
   * What is next — three rows, time on the left.
   *
   * The artifact aligns the times in their own right-aligned column so the
   * events line up as a list rather than as three sentences of differing
   * length. The v1 face put this in a bordered card off to one side, which on
   * a centered composition is a second thing competing with the clock.
   *
   * The week-ahead forecast that used to sit beside it is gone: the artifact's
   * resting face does not have one, and on a screen read in about a second
   * three rows of bars are three rows nobody gets to.
   */
  _paintAside(states, config) {
    /* The configured calendars, and only those — no `findFirst` here, unlike
     * weather. This house has sixteen `calendar.` entities and fourteen are
     * sports fixtures, moon phases and public holidays; the first found is
     * "birthdays". A resting screen that guesses shows the wrong thing on every
     * unconfigured dashboard, which is worse than showing nothing. The server
     * makes the same decision in `Ambient.calendars`, for the same reason. */
    const calendarIds = Array.isArray(config.calendars) && config.calendars.length
      ? config.calendars
      : config.calendar ? [config.calendar] : [];
    /* Each calendar entity carries only its *own* next event, so "what is next"
     * across several is the soonest of their nexts. An event already under way
     * counts — "Dentist, started 10 minutes ago" is exactly what a glance at
     * the wall is for. */
    const fallback = calendarIds
      .map((id) => states[id])
      .filter((state) => state && !isUnavailable(state) && state.attributes?.message)
      .map((state) => ({
        message: state.attributes.message,
        start: Date.parse(state.attributes.start_time ?? '') || Number.POSITIVE_INFINITY,
        startText: state.attributes.start_time,
      }))
      .sort((a, b) => a.start - b.start)
      .slice(0, 3);
    // The fetched list is the real answer; entity attributes stand in when it
    // is not here.
    const upcoming = this._events?.length ? this._events : fallback;

    if (!upcoming.length) {
      this._refs.aside.replaceChildren();
      return;
    }
    this._refs.aside.replaceChildren(
      el('div', { class: 'hd-ambient__k', text: 'Next up' }),
      ...upcoming.map((event) =>
        el('div', {
          class: 'hd-ambient__e',
          children: [
            el('span', { class: 'hd-ambient__ew', text: whenText(event.startText) }),
            el('span', { class: 'hd-ambient__ex', text: event.message, attrs: { ...NAME } }),
          ],
        })),
    );
  }
}

/** A person's circle: their photograph if there is one, else their initials. */
function faceFor(entityId, states) {
  const state = states[entityId];
  const name = friendlyName(state, {}, entityId);
  const stored = personFor(entityId);
  const url = stored?.photo_url
    ? safeUrl(stored.photo_url)
    // Via the backend's picture proxy: HA's host-relative avatar path 404s
    // against the panel's own origin, and the face went blank instead of
    // falling back to the initials.
    : resolvePicture(entityId, state?.attributes?.entity_picture);

  // A picture that does not load gives way to the initials, never an empty circle.
  const inner = url
    ? el('img', { attrs: { src: url, alt: '', decoding: 'async' }, on: { error: (event) => event.target.replaceWith(el('i', { text: initialsOf(name), attrs: { ...NAME } })) } })
    : el('i', { text: initialsOf(name), attrs: { ...NAME } });
  if (url && stored?.photo_url) Object.assign(inner.style, avatarStyle(stored));

  return el('span', {
    class: 'hd-ambient__face',
    attrs: { title: name },
    children: [inner],
  });
}

export function initialsOf(name) {
  const words = String(name ?? '').trim().split(/\s+/).filter(Boolean);
  const first = words[0];
  const last = words[words.length - 1];
  if (!first || !last) return '?';
  return words.length === 1
    ? firstChars(first, 2).toUpperCase()
    : `${firstChars(first)}${firstChars(last)}`.toUpperCase();
}

/**
 * The daily forecast a weather entity is carrying, if any.
 *
 * Home Assistant moved forecasts out of attributes and into a service, so this
 * only sees one where something else has already fetched it and put it back —
 * which the weather widget does. Returning an empty list rather than reaching
 * for the network keeps the resting screen at one repaint a minute.
 */
export function forecastOf(state) {
  const raw = state?.attributes?.forecast;
  if (!Array.isArray(raw)) return [];
  return raw.slice(0, 5).map((entry, index) => ({
    label:
      index === 0
        ? 'Today'
        : new Date(entry.datetime ?? Date.now()).toLocaleDateString(formatLocale(), { weekday: 'short' }),
    low: Number(entry.templow ?? entry.temperature_low),
    high: Number(entry.temperature ?? entry.temperature_high),
  }));
}

/** "8:00 · in 18 minutes", or just the time when it is further off. */
export function whenText(startTime, now = Date.now()) {
  if (!startTime) return '';
  const start = Date.parse(startTime);
  if (Number.isNaN(start)) return '';
  const time = formatTime(new Date(start));
  const minutes = Math.round((start - now) / 60000);
  if (minutes < 0 || minutes > 180) return time;
  if (minutes < 1) return `${time} · now`;
  return `${time} · in ${minutes} minute${minutes === 1 ? '' : 's'}`;
}

/** A room reading, spelled the way the outdoor one is: no space before °. */
export function insideText(state) {
  const value = Number(state?.state);
  const unit = state?.attributes?.unit_of_measurement ?? '';
  if (!Number.isFinite(value)) return formatState(state);
  return `${Math.round(value)}${unit}`;
}

function findFirst(states, prefix) {
  return Object.keys(states).find((id) => id.startsWith(prefix)) ?? null;
}

/** "Alex", "Alex and Sam", "Alex, Sam and Jo". */
export function listOf(names) {
  if (names.length <= 1) return names[0] ?? '';
  return `${names.slice(0, -1).join(', ')} and ${names.at(-1)}`;
}
