/**
 * Calendar widget — FR-W-7.
 *
 * "Rich Calendar widget MUST show agenda/day/week/month across multiple
 *  calendars… Renders events from ≥2 `calendar.*` entities, color-coded,
 *  all-day handled, tap→detail."
 *
 * §5.2b singles this one out: "This directly replaces the Lovelace calendar
 * we're unhappy with; treat it as a flagship widget with real design effort."
 * So the effort goes into the parts that actually make a wall calendar usable
 * at a glance from across a kitchen:
 *
 *   - **All-day events read as bars, timed events read as rows.** Lovelace
 *     renders both as list items, which is why a day with one all-day event and
 *     four meetings looks like five identical things.
 *   - **Color is per-calendar and stable**, derived from the entity id, so the
 *     same calendar is the same color every time without configuration.
 *   - **"Now" is visible.** A calendar that does not show where you are in the
 *     day makes you do the arithmetic yourself.
 *
 * Events come from the backend, which calls `calendar.get_events` — a service
 * call, not a state read, because an entity's state is only its *next* event.
 */

import { NAME, el, setText, wordGap } from '../core/dom.js';
import { SHED_CLASS } from '../core/fit.js';
import { entityList, formatTime, isolate } from '../core/format.js';
import { ICONS } from '../core/icons.js';
import { restingInterval } from '../core/rest.js';
import { createTile, updateTile } from './base.js';
import { formatLocale, t } from '../core/i18n.js';
import {
  colourFor, familyView, loadFamilyView,
} from '../core/calendar-owners.js';
import { loadPeople, onPeopleLoaded, peopleList } from '../core/people.js';

/* `people`: one column a person, side by side (#57, widgets/calendar-people.js,
 * fetched with the legend the first time a tile of several calendars is
 * drawn), for the next `people_days` days. Where the columns would not fit (a phone,
 * a narrow tile) it is the agenda's list, with the legend under it. */
const VIEWS = ['agenda', 'day', 'week', 'month', 'people'];
const REFRESH_MS = 5 * 60 * 1000;

/* The last answer, outliving the card that asked (module-level on purpose).
 *
 * A tab change rebuilds the page's widgets from scratch, so every switch used
 * to replay this card's cold boot: skeleton agenda, a shed pass computed
 * against the skeleton, then the fetch landing and the whole face repainting —
 * ~100ms of visible churn per tap, on a wall that is tapped all day (the
 * kitchen's "flashing" report, run to ground with a frame-by-frame probe).
 * A remount now paints the previous mount's events synchronously and lets the
 * refresh correct them quietly. Keyed first by the session's `api` object —
 * one per panel, so on a wall this is one bucket, while every test's fresh
 * mock api gets its own and no test can see another's events — then by what
 * actually parameterizes the query; capped so a board edited through many
 * configs cannot grow it. */
const warmCache = new WeakMap();
const WARM_CACHE_MAX = 24;
const warmKey = (entities, view, days) => `${view}|${days}|${entities.join(',')}`;
const warmBucket = (api) => {
  if (!api || typeof api !== 'object') return null;
  let bucket = warmCache.get(api);
  if (!bucket) {
    bucket = new Map();
    warmCache.set(api, bucket);
  }
  return bucket;
};
const warmStore = (api, key, events) => {
  const bucket = warmBucket(api);
  if (!bucket) return;
  bucket.delete(key);
  bucket.set(key, events);
  if (bucket.size > WARM_CACHE_MAX) bucket.delete(bucket.keys().next().value);
};

const HEX = /^#[0-9a-f]{6}$/i;

export default {
  type: 'calendar',
  displayName: 'Calendar',
  category: 'entity',
  defaultSize: { w: 8, h: 8 },
  minSize: { w: 4, h: 4 },
  supportedDomains: ['calendar'],

  configSchema: [
    { key: 'entities', type: 'entity-list', label: 'Calendars', required: true,
      domains: ['calendar'] },
    { key: 'view', type: 'select', label: 'View', default: 'agenda', options: VIEWS },
    { key: 'days', type: 'number', label: 'Days ahead (agenda)', default: 7, min: 1, max: 60 },
    { key: 'people_days', type: 'number', label: t('calendar.config.peopleDays'), default: 2, min: 1, max: 7 },
    /* Off by default: the artifact's calendar card has no view switcher.
     *
     * Agenda / Day / Week / Month is four buttons and a whole row of a card
     * whose subject is what is happening — on the desk it was taller than the
     * one event it left room for. Views are a thing you go *into*, so they
     * live behind the hold, where there is room for them and where nobody is
     * paying for them at a glance. The key survives for a board that wants
     * them on the face anyway. */
    { key: 'show_view_switcher', type: 'boolean', label: 'View switcher on the face', default: false },
    { key: 'name', type: 'text', label: 'Title' },
  ],

  render(ctx) {
    const body = el('div', { class: 'hd-cal' });
    // Explicit: a calendar tile is configured with a *list* of entities, so
    // there is no single `entity_id` for icon resolution to work from and it
    // fell through to the unknown-entity question mark.
    const { root, refs } = createTile(ctx, {
      extraClass: 'hd-tile--calendar',
      body,
      icon: ICONS.calendar,
    });

    const state = {
      view: ctx.config?.view ?? 'agenda',
      events: [],
      loading: true,
      error: null,
      anchor: new Date(),
      timer: null,
      destroyed: false,
    };

    const live = () => root._ctx ?? ctx;
    /* What the range turns on: the agenda's days, or the side-by-side view's. */
    const spanDays = (config = live().config) => (state.view === 'people'
      ? Math.min(7, Math.max(1, Number(config?.people_days) || 2))
      : config?.days ?? 7);

    // What this screen hides (the board's default, or a tap on the legend).
    const shownEvents = () => {
      const hidden = familyView()?.hiddenCalendars(live().dashboard);
      return hidden ? state.events.filter((raw) => !hidden.has(raw?.entity_id)) : state.events;
    };

    // Seed from the warm cache so a remounted card's first paint is its real
    // face, not a skeleton the fit pass sheds against. The refresh still runs.
    {
      const entities = normaliseEntities(ctx.config);
      const cached = warmBucket(ctx.api)?.get(
        warmKey(entities, state.view, spanDays(ctx.config)));
      if (cached) {
        state.events = cached;
        state.loading = false;
      }
    }

    const load = async () => {
      const entities = normaliseEntities(live().config);
      if (!entities.length) {
        state.loading = false;
        state.error = 'No calendars selected';
        paint();
        return;
      }
      try {
        const range = rangeFor(state.view, state.anchor, spanDays());
        state.events = await live().api.getCalendarEvents(entities, range.start, range.end);
        state.error = null;
        warmStore(live().api,
          warmKey(entities, state.view, spanDays()), state.events);
      } catch (error) {
        state.error = error?.message ?? 'Could not load events';
      } finally {
        state.loading = false;
        paint();
      }
    };

    // What a day that did not fit is replaced by.
    //
    // A calendar that silently stops at Thursday is worse than a shorter one:
    // you cannot tell whether Friday is empty or merely off the bottom. This
    // line is the difference, and it is part of the measured content — the fit
    // pass shows it *inside* the loop so the room it takes is room the
    // remaining rows do not get.
    const overflowLine = el('p', { class: 'hd-cal__overflow' });
    overflowLine.hidden = true;

    /* The count belongs to the *events*, so it is repainted when they arrive.
     *
     * Set only from `update()` it would be a number from the last state tick —
     * and a calendar has no entity of its own, so its ticks come from whatever
     * else the board is watching. On a quiet house the card would say
     * "Nothing today" for as long as nothing else moved. */
    const paintCount = () => {
      /* Normalized before counting. `state.events` holds what the API returned
       * — raw rows whose `start` is a *string*, because Home Assistant reports
       * an all-day event as a bare date and a timed one as a datetime, and the
       * whole layout turns on that distinction. `groupByDay` normalizes at
       * render; counting the raw rows read `undefined` from every
       * `toDateString` and the card said "Nothing today" with three events
       * visible under it. */
      const today = new Date().toDateString();
      // A shared event counted once (#81): the list's events, once the lanes are in.
      const valid = (state.shown ?? shownEvents()).map(normaliseEvent).filter((event) => event.valid);
      const count = valid.filter((event) => event.start.toDateString() === today).length;
      /* One sentence for an empty range, not two.
       *
       * "Nothing today" on the state line over "Nothing scheduled" in the body
       * was the card saying one thing twice (the gallery's Calendar card, the
       * desk's Next up). When the whole range is empty the body's line says
       * it, at the foot, and the state line stands down; when the week has
       * events but today has none, "Nothing today" is the state and the rows
       * below are the rest of the answer. An unreachable calendar still does
       * not get to claim the day is clear. */
      setText(
        refs.valueNode,
        state.error
          ? 'Unavailable'
          : valid.length === 0 && !state.loading
            ? ''
            : count === 0 ? 'Nothing today' : `${count} today`,
      );
    };
    refs.paintCount = paintCount;

    let sideBySide = false;

    const paint = () => {
      if (state.destroyed) return;
      /* The legend and the lanes arrive the first time a tile of several
       * calendars, or a month, is drawn (an on-demand chunk, NFR-2): the
       * placeholder rows until then, so the face does not draw once without
       * them and again with. A chunk that cannot be fetched leaves the plain
       * calendar (a month is then the agenda). */
      const family = familyView();
      const awaiting = !family && !state.familyFailed
        && (normaliseEntities(live().config).length > 1 || state.view === 'month');
      if (awaiting) {
        loadFamilyView().then(paint, () => {
          state.familyFailed = true;
          paint();
        });
      }
      // A lane shown or hidden here (this tile, or the full calendar on the
      // same screen) redraws from the events in hand.
      if (family && !state.stopView) state.stopView = family.onCalendarView(paint);
      // Whose calendar is whose, the legend and side by side (widgets/calendar-people.js).
      const parts = family?.tileFamily(live(), state.events, {
        people: peopleList(),
        view: state.view,
        width: body.clientWidth,
        days: spanDays(),
        onOpen: (item, probe) => probe || showEventDetail(normaliseEvent(item.raw)),
      });
      state.lanes = parts?.lanes ?? [];
      state.laneOf = parts?.laneOf ?? null;
      // What this screen hides left out, then an event on several calendars once (#81).
      state.shown = parts ? parts.merge(shownEvents()) : shownEvents();
      state.month = parts && state.view === 'month'
        ? (rows = 3) => parts.month({ rows, onDay: (day, items) => showDayDetail(day, items, state.lanes) })
        : null;
      sideBySide = Boolean(parts?.sideBySide);
      paintCount();
      // Filtered: `replaceChildren(null, …)` renders a text node saying
      // "null", which is exactly what the desk card displayed the first time
      // a board turned the switcher off.
      body.replaceChildren(
        ...[
          live().config?.show_view_switcher !== true
            ? null
            : buildSwitcher(state, () => {
                state.loading = true;
                paint();
                load();
              }),
          state.loading || awaiting
            ? waitingAgenda()
            : state.error
              ? el('p', {
                class: ['hd-cal__empty', 'hd-cal__empty--error'],
                // The real message stays reachable — hover, or a screen reader
                // — without being quoted at the room.
                attrs: { title: String(state.error) },
                text: humanError(state.error),
              })
              : sideBySide
                ? parts.grid()
                : buildView(state, overflowLine),
          // Under the events: which color is whom, and a tap shows or hides them.
          parts?.legend,
        ].filter(Boolean),
      );
      /* The month's bars: as many a week as the tile has room for, down to
       * none on a short tile (each day's "+3" then says what is on it). */
      for (let rows = 3; state.month && rows > 0; rows -= 1) {
        const grid = body.querySelector('.hd-calmonth');
        if (!grid || grid.scrollHeight <= grid.clientHeight + 1) break;
        grid.replaceWith(state.month(rows - 1));
      }
      // A whole new set of rows to measure. Without this the fit pass is still
      // holding the plan it built for the events that were on screen five
      // minutes ago.
      root._fit?.reflow();
    };

    // Rows give way from the far end of the week — Thursday before tomorrow,
    // and the later event of a day before the earlier one. A day whose every
    // event has gone takes its heading with it: a date with nothing under it
    // is a row spent saying nothing.
    //
    // Read off the DOM at measure time rather than captured, because `paint`
    // rebuilds the agenda wholesale on every refresh and on every view change.
    root._fitPlan = () => {
      const agenda = body.querySelector('.hd-cal__agenda');
      if (!agenda) return { steps: [] };
      const steps = [
        // Before any row goes: the dense row, title and time on one line
        // (runtime.css `.hd-cal.is-dense`). A two-row card used to show one
        // two-line event and "+4 more"; three one-line rows answer more of
        // the question than one row and a count.
        { tier: 'decorative', apply: (shed) => body.classList.toggle('is-dense', shed) },
      ];
      for (const day of [...agenda.querySelectorAll('.hd-cal__day')].reverse()) {
        const events = [...day.querySelectorAll('.hd-cal__event')].reverse();
        /* A day's LAST event and the day's own heading are one step.
         *
         * They used to be two, in that order, and the ladder stops the
         * moment the card fits — which can be exactly between them, leaving
         * "Thursday" standing over nothing. The old fit model could not see
         * it: it counted every event's height whether or not the day above
         * it had already been shed, so the card always measured too tall at
         * that point and the ladder took one more step. With the model
         * corrected the card fits there and stops, and the empty heading is
         * what a real browser draws.
         *
         * Merged rather than reordered: shedding the heading first would
         * hide its events without counting them, and "+3 more" would be
         * wrong by one per day. The merged step counts the one event it
         * takes, so the tally is still exact. */
        for (const event of events.slice(0, -1)) {
          steps.push({ tier: 'preferred', node: event, counts: true });
        }
        const earliest = events.at(-1);
        steps.push({
          tier: 'preferred',
          counts: Boolean(earliest),
          apply: (shed) => {
            earliest?.classList.toggle(SHED_CLASS, shed);
            day.classList.toggle(SHED_CLASS, shed);
          },
        });
      }
      return {
        regions: [agenda],
        steps,
        counter: {
          node: overflowLine,
          // "+3 more", the artifact's wording. "10 more events" spent three
          // words restating the noun the card is already made of.
          text: (n) => `+${n} more`,
        },
      };
    };

    paint();
    load();
    // Rests with the panel: no fetch behind the screensaver, one refresh on
    // wake if any tick was skipped (core/rest.js).
    state.stopRefresh = restingInterval(load, REFRESH_MS);
    // The people arriving redraw from the events in hand.
    const stopPeople = onPeopleLoaded(paint);
    loadPeople().catch(() => {});

    root._destroy = () => {
      state.destroyed = true;
      state.stopRefresh();
      state.stopView?.();
      stopPeople();
    };
    root._refs = { ...refs, state, paint, load };
    this.update(root, ctx);
    return root;
  },

  update(root, ctx) {
    const refs = root._refs;
    if (!refs) return;
    updateTile(root, refs, ctx);
    // A calendar has no single entity, so the tile's entity semantics do not
    // apply — same reasoning as the camera widget.
    setText(refs.nameNode, ctx.config?.name || 'Calendar');
    /* "4 today" — the artifact's own state line, and the answer the card was
     * refusing to give.
     *
     * The header's value slot was set to the empty string, so a card whose
     * whole subject is "what is on" said nothing about how much of it there
     * was. You had to count the rows, and the rows are the part that gets shed
     * when the card is short — so on a small card it was uncountable as well
     * as unstated. Today's number specifically, not the week's: the rows below
     * already say what is later, and "18 events" is a fact about the query
     * rather than about the day. */
    refs.paintCount?.();
    root.classList.remove('is-unavailable', 'is-missing');
    (refs.activator ?? root).setAttribute('aria-disabled', 'false');
  },
};

// --- data ------------------------------------------------------------------

function normaliseEntities(config) {
  return entityList(config);
}

function rangeFor(view, anchor, days) {
  const start = new Date(anchor);
  start.setHours(0, 0, 0, 0);
  const end = new Date(start);

  if (view === 'day') end.setDate(end.getDate() + 1);
  else if (view === 'people') end.setDate(end.getDate() + Math.min(7, Math.max(1, days)));
  else if (view === 'week') {
    start.setDate(start.getDate() - start.getDay());
    end.setTime(start.getTime());
    end.setDate(end.getDate() + 7);
  } else if (view === 'month') {
    // The month and a week either side: its first and last weeks are whole
    // whatever day a week starts on (widgets/calendar-people.js monthWeeks).
    start.setDate(1 - 7);
    end.setTime(new Date(anchor.getFullYear(), anchor.getMonth() + 1, 1 + 7).getTime());
  } else {
    end.setDate(end.getDate() + Math.max(1, days));
  }
  return { start: start.toISOString(), end: end.toISOString() };
}

/**
 * HA reports all-day events with date-only `start`, and timed events with a
 * full datetime. That distinction drives the whole layout, so it is normalized
 * once here rather than re-derived at each render site.
 */
export function normaliseEvent(raw) {
  const startRaw = raw.start ?? raw.start_time ?? '';
  const endRaw = raw.end ?? raw.end_time ?? '';
  const allDay = typeof startRaw === 'string' && !startRaw.includes('T');

  const start = new Date(allDay ? `${startRaw}T00:00:00` : startRaw);
  const end = new Date(allDay ? `${endRaw || startRaw}T00:00:00` : endRaw || startRaw);

  return {
    summary: raw.summary ?? raw.title ?? '(no title)',
    description: raw.description ?? '',
    location: raw.location ?? '',
    entityId: raw.entity_id ?? '',
    colour: typeof raw.colour === 'string' && HEX.test(raw.colour) ? raw.colour : '',
    // Whose, when the event is on several people's calendars (#81: mergeShared).
    lanes: Array.isArray(raw.hfLanes) ? raw.hfLanes : null,
    // Made here but not yet taken by Google or Microsoft (#239): said, as a task's is.
    waiting: raw.waiting === true,
    allDay,
    start,
    end,
    valid: !Number.isNaN(start.getTime()),
  };
}

function groupByDay(events) {
  const groups = new Map();
  for (const raw of events) {
    const event = normaliseEvent(raw);
    if (!event.valid) continue;
    // An all-day event of several days is on each of them (#129: a long
    // weekend is at the top of Saturday too, not only Friday). Day by
    // calendar day, never +24 h (a clock change is not a day); a month at most.
    const days = [event.start];
    if (event.allDay && event.end) {
      for (let d = new Date(event.start), i = 0; i < 31; i += 1) {
        d = new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1);
        if (d >= event.end) break;
        days.push(d);
      }
    }
    for (const day of days) {
      const key = day.toDateString();
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(day === event.start ? event : { ...event, start: day });
    }
  }
  for (const list of groups.values()) {
    // All-day first, then chronological — that is the order a person scans.
    list.sort((a, b) => {
      if (a.allDay !== b.allDay) return a.allDay ? -1 : 1;
      return a.start - b.start;
    });
  }

  // Days in date order, not in the order the events arrived.
  //
  // The backend does sort its response, so this is belt and braces — but the
  // agenda's whole shape depends on it, and a `Map` silently preserving
  // whatever order it was filled in is not the kind of dependency to leave
  // implicit between two services.
  return new Map(
    [...groups.entries()].sort(
      ([, a], [, b]) => a[0].start - b[0].start,
    ),
  );
}

// --- views -----------------------------------------------------------------

function buildSwitcher(state, onChange) {
  return el('div', {
    class: 'hd-cal__switcher',
    children: VIEWS.map((view) =>
      el('button', {
        class: ['hd-cal__view', view === state.view ? 'is-current' : null],
        attrs: { type: 'button', 'aria-pressed': view === state.view ? 'true' : 'false' },
        text: view,
        on: {
          click: (event) => {
            event.stopPropagation();
            state.view = view;
            state.anchor = new Date();
            onChange();
          },
        },
      }),
    ),
  });
}

/**
 * Day, week and agenda are the same grouped list; only the *range* differs, and
 * that is decided by `rangeFor` before the fetch. A day view of one day and an
 * agenda of seven want the same rows — inventing a second layout for them would
 * be three code paths to keep looking alike.
 */
/**
 * The agenda's shape, before the events have arrived.
 *
 * A single "Loading…" line where a week of rows is about to be leaves a hole
 * the card then fills, and a hole that fills is the thing a person sees as the
 * screen jumping. MEASURED elsewhere on this panel with e2e/settle.mjs: a page
 * that arrives empty and completes 180ms later shows THREE distinct pictures
 * where a clean arrival shows two. Same treatment as the recipe cards and the
 * music shortcuts — one idea of "not yet" across the whole panel.
 *
 * Three days rather than the configured span: enough to hold the top of the
 * card steady, few enough that a short calendar does not shrink when the real
 * answer is smaller than the placeholder.
 */
function waitingAgenda() {
  return el('div', {
    class: 'hd-cal__agenda',
    attrs: { 'aria-hidden': 'true' },
    children: Array.from({ length: 3 }, () =>
      el('div', {
        class: 'hd-cal__day hd-cal__day--waiting',
        children: [
          el('h4', { class: 'hd-cal__day-title' }),
          el('div', {
            class: 'hd-cal__events',
            children: [el('div', { class: 'hd-cal__event hd-cal__event--waiting' })],
          }),
        ],
      }),
    ),
  });
}

function buildView(state, overflowLine) {
  // The month is the family view's (widgets/calendar-people.js monthGrid).
  if (state.month) return state.month();
  return buildAgenda(state, overflowLine);
}

/* What a wall says when it cannot reach the calendar.
 *
 * Found by e2e/flash-detector.mjs clicking around the kitchen: the card read
 *
 *     Calendar
 *     Nothing today
 *     502 Bad Gateway
 *
 * — a raw HTTP status quoted at the room, under a face confidently claiming the
 * day was clear. The request answers 502 because every Google calendar in this
 * house is currently `unavailable`, and Home Assistant will not return events
 * for entities in that state.
 *
 * Nobody standing in a kitchen can act on "502". They can act on "the calendar
 * is unreachable", so that is what it says. The real message still exists for
 * whoever is debugging — it goes to the title, where a hover or a screen reader
 * finds it and a glance does not. */
function humanError(error) {
  const raw = String(error ?? '');
  if (/no calendars/i.test(raw)) return raw;      // an authoring problem, said plainly
  return 'Calendar unavailable';
}

function buildAgenda(state, overflowLine) {
  const groups = groupByDay(state.shown ?? state.events);
  if (groups.size === 0) {
    return el('p', { class: 'hd-cal__empty', text: 'Nothing scheduled' });
  }

  const today = new Date().toDateString();
  return el('div', {
    class: 'hd-cal__agenda',
    children: [
      ...[...groups.entries()].map(([day, events]) =>
        el('section', {
          class: ['hd-cal__day', day === today ? 'is-today' : null],
          children: [
            el('h4', { class: 'hd-cal__day-title', text: formatDayHeading(new Date(day)) }),
            el('ul', {
              class: 'hd-cal__events',
              // A day's events are buttons (each opens its event), not list
              // items: a list of buttons, said as a group (WCAG 1.3.1).
              attrs: { role: 'group' },
              children: events.map((event) => buildEventRow(event, state)),
            }),
          ],
        }),
      ),
      // Last, and inside the scroll region, so the fit pass measures the space
      // it costs against the rows it is counting.
      overflowLine ?? null,
    ].filter(Boolean),
  });
}

/**
 * One event, the artifact's way round: what, then when.
 *
 * This used to be a row of three spans — time, summary, location — laid out
 * left to right, so the first thing on every line was a number and the column
 * of numbers was what the eye landed on. The artifact's `.calev` is a colored
 * rail, the title in the body weight, and the time *underneath* it in the dim
 * ink. Which is the right way round: a calendar is read for what is happening;
 * the clock is the qualifier, the same way the weather card's condition sits
 * under its temperature.
 *
 * The rail carries which calendar it came from, which is the one thing the row
 * cannot say in words without spending a line on it.
 */
function buildEventRow(event, state = {}) {
  // Its lane's color (a person's, when the calendar is theirs) and, where
  // there is more than one lane, its name: said, not only shown. An event on
  // several people's calendars is one row with each of their colors (#81).
  const lanes = event.lanes ?? [state.laneOf?.get(event.entityId)].filter(Boolean);
  const colour = lanes[0]?.colour ?? colourFor(event.entityId, event.colour);
  const who = (state.lanes?.length ?? 0) > 1 && lanes.length ? lanes.map((lane) => isolate(lane.name)).join(', ') : null;
  const when = event.allDay
    ? 'All day'
    : [formatTime(event.start), event.end && event.end > event.start ? formatTime(event.end) : null]
      .filter(Boolean).join(' – ');
  const open = (native) => {
    native.stopPropagation();
    showEventDetail(event);
  };
  return el('li', {
    class: ['hd-cal__event', event.allDay ? 'is-allday' : null],
    style: { '--event-colour': colour },
    // A row is a button — it opens the event — so the keyboard reaches it.
    attrs: { role: 'button', tabindex: '0', 'aria-label': [`${isolate(event.summary)}, ${when}`, isolate(event.location), who, event.waiting ? t('todo.waiting') : null].filter(Boolean).join(' · ') },
    children: [
      ...(lanes.length > 1
        ? [el('span', {
          class: 'hd-cal__event-rails',
          children: lanes.map((lane) => el('span', { class: 'hd-cal__event-rail', style: { '--event-colour': lane.colour } })),
        })]
        : [el('span', { class: 'hd-cal__event-rail' })]),
      el('span', {
        class: 'hd-cal__event-main',
        children: [
          el('b', { class: 'hd-cal__event-summary', text: event.summary, attrs: { ...NAME } }),
          wordGap(),
          el('span', {
            class: 'hd-cal__event-when',
            text: [when, isolate(event.location), lanes.length > 1 ? who : null].filter(Boolean).join(' · '),
          }),
          event.waiting ? el('span', { class: 'hd-cal__event-waiting', text: t('todo.waiting') }) : null,
        ],
      }),
    ],
    on: {
      click: open,
      keydown: (native) => {
        if (native.key !== 'Enter' && native.key !== ' ') return;
        native.preventDefault();
        open(native);
      },
    },
  });
}

// --- detail ----------------------------------------------------------------

function showEventDetail(event) {
  showOverlay([
    el('h3', { class: 'hd-cal__detail-title', text: event.summary, attrs: { ...NAME } }),
    el('p', {
      class: 'hd-cal__detail-when',
      text: event.allDay
        ? `All day · ${formatDayHeading(event.start)}`
        : `${formatDayHeading(event.start)} · ${formatTime(event.start)} – ${formatTime(event.end)}`,
    }),
    event.location
      ? el('p', { class: 'hd-cal__detail-location', text: event.location, attrs: { ...NAME } })
      : null,
    // Description text is calendar-sourced and therefore untrusted; it
    // goes in as a text node (FR-SEC-6).
    event.description
      ? el('p', { class: 'hd-cal__detail-description', text: event.description, attrs: { ...NAME } })
      : null,
  ]);
}

/* A day of the month (#81), tapped: its events, a row each (whose, where the
 * tile has several `lanes`), each opening its event in place of the day. */
function showDayDetail(day, items, lanes = []) {
  const close = showOverlay([
    el('h3', { class: 'hd-cal__detail-title', text: formatDayHeading(day) }),
    items.length
      ? el('ul', {
        class: 'hd-cal__events',
        attrs: { role: 'group' },
        children: items.map(({ raw, lanes: whose }) => {
          const row = buildEventRow(normaliseEvent({ ...raw, hfLanes: whose }), { lanes });
          row.addEventListener('click', () => close(), { capture: true });
          row.addEventListener('keydown', (native) => {
            if (native.key === 'Enter' || native.key === ' ') close();
          }, { capture: true });
          return row;
        }),
      })
      : el('p', { class: 'hd-cal__empty', text: t('calendar.month.nothing') }),
  ]);
}

/** The calendar's dialog over the board: these children, then Close. Returns its close. */
function showOverlay(children) {
  const overlay = el('div', {
    class: 'hd-overlay',
    on: {
      click: (native) => {
        if (native.target === overlay) overlay._close();
      },
    },
    children: [
      el('div', {
        class: 'hd-cal__detail',
        attrs: { role: 'dialog', 'aria-modal': 'true' },
        children: [
          ...children,
          el('button', {
            class: ['hd-btn', 'hd-btn--primary'],
            attrs: { type: 'button' },
            text: 'Close',
            on: { click: () => overlay._close() },
          }),
        ],
      }),
    ],
  });

  // One close path, so the key listener cannot outlive the overlay.
  //
  // Detaching only on Escape meant every event opened and dismissed with a
  // *tap* left a document-level listener behind. On a wall panel that runs for
  // months and whose only input is tapping, that is the one path guaranteed to
  // leak.
  const close = () => {
    document.removeEventListener('keydown', onKeyDown);
    overlay.remove();
  };
  function onKeyDown(native) {
    if (native.key === 'Escape') close();
  }
  document.addEventListener('keydown', onKeyDown);
  overlay._close = close;
  document.body.appendChild(overlay);
  return close;
}

// --- formatting ------------------------------------------------------------

function formatDayHeading(date) {
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const target = new Date(date);
  target.setHours(0, 0, 0, 0);
  const days = Math.round((target - today) / 86400000);

  if (days === 0) return 'Today';
  if (days === 1) return 'Tomorrow';
  if (days === -1) return 'Yesterday';
  return date.toLocaleDateString(formatLocale(), { weekday: 'long', month: 'short', day: 'numeric' });
}

export { colourFor, groupByDay, rangeFor, showEventDetail as _showEventDetail, showDayDetail as _showDayDetail };
