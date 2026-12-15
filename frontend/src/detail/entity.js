/**
 * The generic entity detail screen — the depth surface for every domain that
 * has no bespoke screen of its own.
 *
 * This retires the v1 more-info modal: a centered 560px dialog that printed
 * the raw `entity_id` as its subtitle and dumped `Object.entries(attributes)`
 * as its face — the Lovelace pattern verbatim, and the hold-default terminus
 * for ~20 domains. The v2 rules it now follows instead:
 *
 *   - It is a *screen* on the `openDetail` surface, so it stacks: holding a
 *     non-light member inside a group screen drills down and back goes back,
 *     rather than a modal landing on top of a full-screen sheet — two depth
 *     models at once.
 *   - The header is hue-tinted per domain (`data-domain` picks up the same
 *     stylesheet mapping the tiles use — runtime.css defined these hues for
 *     detail screens long before any screen could wear them).
 *   - It leads with the friendly name and a designed state line, never an
 *     entity id.
 *   - The body is `renderDomainControls` — domain-correct controls for 16
 *     domains, previously stranded on the modal path — then history and
 *     logbook.
 *   - Attributes are demoted to a collapsed "Details" section. They are
 *     diagnostics, not a face.
 *
 * Same signature as the modal it replaces (`(entityId, ctx)`), so every call
 * site that spoke to `openMoreInfo` routes here without edits.
 */

// The screen's own stylesheet, fetched with it: the start-up bundle carries
// neither (NFR-2, core/lazy.js).
import sheetUrl from './entity.css?url';
import { describePosition, toVisible } from '../core/covers.js';
import { NAME, el } from '../core/dom.js';
import { domainOf, formatRelative, formatState, formatTime, friendlyName, isolate } from '../core/format.js';
import { lazySheet } from '../core/lazy.js';
import { t } from '../core/i18n.js';
import { alertDetails, alertsOf, healthLevelsOf, levelsDetails } from '../core/weather-alerts.js';
import { renderDomainControls } from './controls.js';
import { renderHistoryGraph } from './history.js';
import { openLightDetail } from './light.js';
import { openMediaDetail } from './media.js';
import { detailSection, openDetail } from './screen.js';

/** The screen's stylesheet, linked once; settles when it applies (more-info.js waits for it). */
export const styles = () => lazySheet(sheetUrl);

/** Attributes that are noise in a human-facing list. */
const HIDDEN_ATTRIBUTES = new Set([
  'friendly_name',
  'icon',
  'entity_picture',
  'supported_features',
  'supported_color_modes',
  'device_class',
  'attribution',
  'editable',
  'id',
  'hass',
  // Official weather alerts have their own section (core/weather-alerts.js).
  'alerts',
  // So do DWD's UV and heat levels (#240).
  'health_levels',
]);

function humanizeKey(key) {
  const spaced = String(key).replace(/_/g, ' ');
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

export function formatAttributeValue(value) {
  if (value === null || value === undefined) return '—';
  if (Array.isArray(value)) return value.map(formatAttributeValue).join(', ');
  if (typeof value === 'object') {
    // Objects are stringified rather than rendered structurally: this is a
    // diagnostic list, and JSON.stringify cannot emit executable markup
    // because the result is inserted as a text node either way (FR-SEC-6).
    try {
      return JSON.stringify(value);
    } catch {
      return '[object]';
    }
  }
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  return String(value);
}

/**
 * The attribute list. Values are HA-sourced and untrusted — they go in as text
 * nodes, never as markup (FR-SEC-6).
 */
function renderAttributes(state) {
  const attributes = state?.attributes ?? {};
  const entries = Object.entries(attributes)
    .filter(([key]) => !HIDDEN_ATTRIBUTES.has(key))
    .sort(([a], [b]) => a.localeCompare(b));

  // Nothing to list is nothing to show: the caller hides the whole fold
  // rather than printing an empty "Details" heading over a blank.
  if (!entries.length) return null;

  return el('dl', {
    class: 'hd-attrs',
    children: entries.flatMap(([key, value]) => [
      el('dt', { class: 'hd-attrs__key', text: humanizeKey(key) }),
      // An attribute can be any string the device reports: a source, a title.
      el('dd', { class: 'hd-attrs__value', text: formatAttributeValue(value), attrs: { ...NAME } }),
    ]),
  });
}

function formatWhen(when) {
  if (!when) return '';
  // HA sends seconds since epoch as a float.
  const date = new Date(typeof when === 'number' ? when * 1000 : when);
  if (Number.isNaN(date.getTime())) return '';
  return formatTime(date);
}

/* The thing itself, at display size. The header's chip says the state in a
 * word; this is the figure you read from across the room — "72.4 °F",
 * "Locked", "40% open" — with the moment it became true underneath. A
 * thermostat is the one domain whose controls *are* the readout (the setpoint
 * between its ± buttons), so it renders none here rather than two numbers. */
const READOUT_IN_CONTROLS = new Set(['climate']);

export function readoutFor(entityId, state) {
  const domain = domainOf(entityId);
  if (READOUT_IN_CONTROLS.has(domain)) return null;
  if (domain === 'cover') {
    const position = state?.attributes?.current_position;
    if (Number.isFinite(position) && state?.state !== 'unavailable') {
      return describePosition(toVisible(entityId, position) ?? position) ?? formatState(state);
    }
  }
  return formatState(state);
}

function renderReadout(entityId, state) {
  const figure = readoutFor(entityId, state);
  if (figure === null) return null;
  const changed = state?.last_changed ? new Date(state.last_changed) : null;
  const since = changed && !Number.isNaN(changed.getTime())
    ? `since ${formatTime(changed)} · ${formatRelative(changed)}`
    : '';
  return el('div', {
    class: 'hd-entity__readout',
    children: [
      el('div', { class: 'hd-entity__figure', text: figure }),
      since ? el('div', { class: 'hd-entity__since', text: since }) : null,
    ],
  });
}

function renderLogbook(entries, { entityId = '', deviceClass = undefined } = {}) {
  return el('ul', {
    class: 'hd-logbook',
    children: entries.slice(0, 25).map((entry) =>
      el('li', {
        class: 'hd-logbook__entry',
        children: [
          el('span', { class: 'hd-logbook__when', text: formatWhen(entry.when) }),
          // `name`, `message`, and `state` all originate in HA.
          el('span', {
            class: 'hd-logbook__what',
            text: entry.message
              ? `${isolate(entry.name ?? '')} ${entry.message}`.trim()
              // The entity's identity travels with the bare state so the log
              // reads in the entity's own words: a door logs "changed to
              // Closed", not the ambiguous "changed to Off" the owner objected
              // to on the face. `formatState` keys the Open/Closed pair off the
              // domain + device_class (core/format.js), which a `{state}` alone
              // cannot carry.
              : `${isolate(entry.name ?? '')} changed to ${formatState({
                  state: entry.state,
                  entity_id: entityId,
                  attributes: { device_class: deviceClass },
                })}`.trim(),
          }),
        ],
      }),
    ),
  });
}

/**
 * Open the detail screen for any entity.
 *
 * Same signature the modal had. Domains with a designed screen of their own
 * are routed to it — a light asked for generically still deserves its color
 * wheel, and a speaker its rooms column — so this is the one opener every
 * hold-default and drill-in can share.
 *
 * @param {string} entityId
 * @param {object} ctx runtime context ({ states, callService, api, notify, ... })
 * @param {object} [options]
 * @param {HTMLElement} [options.origin] the card this was opened from
 */
export function openEntityDetail(entityId, ctx, { origin = null } = {}) {
  if (!entityId) return null;
  const domain = domainOf(entityId);
  if (domain === 'light') return openLightDetail(entityId, ctx, { origin });
  /* The fourth inline copy of "every media_player the panel is subscribed
   * to" lived here. The sheet derives its own rooms now (core/playing.js's
   * `speakersFor`), so the generic route hands it nothing and gets the
   * board's rooms, televisions removed, groups de-duplicated. */
  if (domain === 'media_player') return openMediaDetail(entityId, ctx, { origin });

  const state = ctx.states?.[entityId] ?? null;
  /* The screen wears the name the card that opened it wears.
   *
   * `{}` here discarded the card's own `name`, so holding the desk's weather
   * card — titled "Office" on the board — opened a screen headed "Forecast
   * Home". Two names for one thing, one directly under the other, and the
   * second one is the entity id's opinion rather than the board's.
   *
   * The status strip already keeps this contract ("titles the sheet with the
   * same name the chip wears"); it is the same rule and it belongs here too.
   * `friendlyName` checks `config.name` first, so passing the config is the
   * whole fix. */
  const name = friendlyName(state, ctx.config ?? {}, entityId);

  // --- controls ------------------------------------------------------------

  const readoutHost = el('div', {
    class: 'hd-entity__figurehost',
    children: [renderReadout(entityId, state)],
  });
  const controlsHost = el('div', {
    class: 'hd-entity__controls',
    children: [renderDomainControls(entityId, state, ctx)],
  });
  // The finger owns whatever it is touching. A live repaint rebuilds the
  // controls, and rebuilding a slider mid-drag tears it out from under the
  // finger — so a repaint that arrives during a touch waits for the lift.
  let fingerDown = false;
  let repaintHeld = false;
  controlsHost.addEventListener('pointerdown', () => {
    fingerDown = true;
  });
  const release = () => {
    fingerDown = false;
    if (repaintHeld) {
      repaintHeld = false;
      repaintControls();
    }
  };
  controlsHost.addEventListener('pointerup', release);
  controlsHost.addEventListener('pointercancel', release);

  let liveStates = ctx.states ?? {};
  const repaintControls = () => {
    const current = liveStates?.[entityId] ?? null;
    readoutHost.replaceChildren(...[renderReadout(entityId, current)].filter(Boolean));
    controlsHost.replaceChildren(renderDomainControls(entityId, current, ctx));
  };

  // --- history -------------------------------------------------------------

  const historyBody = el('div', {
    class: 'hd-entity__history',
    children: [el('p', { class: 'hd-detail__loading', text: 'Loading…' })],
  });

  // The window the history graph draws. A day answers "what happened", a week
  // answers "is this normal" — both questions get asked here, so the range is
  // a toggle rather than a second card. Server-side downsampling is what makes
  // 7d honest on a Pi: 168 points arrive, not a week of raw state.
  let historyHours = 24;
  const loadHistory = async (hours) => {
    // A context without the REST api (a bare preview) gets honesty, not a
    // throw out of an open screen.
    if (!ctx.api?.getHistory) {
      historyBody.replaceChildren(
        el('p', { class: 'hd-detail__empty', text: 'History unavailable' }),
      );
      return;
    }
    try {
      // 7d gets more points than a day: the server downsamples either way, and
      // a week squeezed to 96 points loses the daily rhythm the range exists
      // for.
      const data = await ctx.api.getHistory(entityId, hours, { points: hours > 24 ? 168 : 96 });
      // A slow 24h answer must not paint over the 7d asked for while it flew.
      if (historyHours !== hours) return;
      const points = data?.history ?? [];
      historyBody.replaceChildren(
        points.length
          ? renderHistoryGraph(points, {
              domain,
              entityId,
              deviceClass: state?.attributes?.device_class,
              hours,
            })
          : el('p', {
              class: 'hd-detail__empty',
              text: data?.error ? 'History unavailable' : 'No history recorded',
            }),
      );
    } catch {
      if (historyHours !== hours) return;
      historyBody.replaceChildren(
        el('p', { class: 'hd-detail__empty', text: 'History unavailable' }),
      );
    }
  };

  const rangeButtons = [
    { label: '24h', hours: 24 },
    { label: '7d', hours: 168 },
  ].map((range) =>
    el('button', {
      class: ['hd-entity__rangebtn', range.hours === historyHours ? 'is-current' : null],
      attrs: { type: 'button', 'aria-pressed': range.hours === historyHours ? 'true' : 'false' },
      dataset: { hours: String(range.hours) },
      text: range.label,
      on: {
        click: () => {
          if (range.hours === historyHours) return;
          historyHours = range.hours;
          for (const button of rangeButtons) {
            const current = Number(button.dataset.hours) === historyHours;
            button.classList.toggle('is-current', current);
            button.setAttribute('aria-pressed', current ? 'true' : 'false');
          }
          historyBody.replaceChildren(
            el('p', { class: 'hd-detail__loading', text: 'Loading…' }),
          );
          loadHistory(range.hours);
        },
      },
    }),
  );
  const historySection = detailSection('History', [historyBody]);
  historySection
    .querySelector('.hd-detail__label')
    ?.append(el('span', {
      class: 'hd-entity__range',
      attrs: { role: 'group', 'aria-label': 'History range' },
      children: rangeButtons,
    }));

  // --- logbook -------------------------------------------------------------

  const logbookBody = el('div', {
    class: 'hd-entity__logbook',
    children: [el('p', { class: 'hd-detail__loading', text: 'Loading…' })],
  });
  Promise.resolve()
    .then(() => ctx.api.getLogbook(entityId, 24))
    .then((data) => {
      const entries = data?.entries ?? [];
      logbookBody.replaceChildren(
        entries.length
          ? renderLogbook(entries, {
              entityId,
              deviceClass: state?.attributes?.device_class,
            })
          : el('p', { class: 'hd-detail__empty', text: 'No recent activity' }),
      );
    })
    .catch(() => {
      logbookBody.replaceChildren(
        el('p', { class: 'hd-detail__empty', text: 'Logbook unavailable' }),
      );
    });

  // --- attributes, demoted -------------------------------------------------

  // Diagnostics live behind a fold, closed by default: the attribute table is
  // the one part of the old modal worth keeping and the one part that must
  // never be the face. `<details>` gives the fold, the state and the
  // accessible toggle for free.
  const attrsBody = el('div', { class: 'hd-entity__attrs' });
  const summary = el('summary', { text: 'Details' });
  const attrsFold = el('details', {
    class: 'hd-entity__details',
    children: [summary, attrsBody],
  });
  // A fold with nothing behind it is hidden, not an empty heading; one with
  // something says how much (the stylesheet prints `data-count` after the
  // word, so the summary's own text stays the one word a reader hears).
  const paintAttributes = (current) => {
    const list = renderAttributes(current);
    attrsBody.replaceChildren(...(list ? [list] : []));
    const count = list ? list.querySelectorAll('dt').length : 0;
    if (count) summary.dataset.count = String(count);
    else delete summary.dataset.count;
    attrsFold.hidden = !list;
  };
  paintAttributes(state);

  // A weather entity's official alerts in full (core/weather-alerts.js), first in its context.
  const officialHost = el('div', { class: 'hd-entity__official' });
  let officialKey = '';
  const paintOfficial = (current) => {
    const alerts = alertsOf(current);
    // DWD's UV index and heat stress (#240), after the alerts.
    const levels = healthLevelsOf(current);
    const key = JSON.stringify([alerts, levels]);
    if (key === officialKey) return;
    officialKey = key;
    officialHost.replaceChildren(
      ...(alerts.length ? [detailSection(t('weather.alert.title'), [alertDetails(alerts)])] : []),
      ...(levels ? [detailSection(t('weather.levels.title'), [levelsDetails(levels)])] : []),
    );
  };
  paintOfficial(state);

  /* One frame for every sheet: the thing on one side — the figure you read
   * and the controls you touch — and its context on the other: what it has
   * been doing (history, logbook) and what it says about itself (details).
   * `.hd-detail__split` is the same two-column frame the group, light and
   * media screens ride; below the wide-glass threshold, or held, it stacks
   * with the thing first. */
  const body = el('div', {
    class: 'hd-entity hd-detail__split',
    children: [
      el('div', {
        class: 'hd-detail__thing hd-entity__thing',
        children: [readoutHost, controlsHost],
      }),
      el('div', {
        class: 'hd-detail__context hd-entity__context',
        children: [officialHost, historySection, detailSection('Logbook', [logbookBody]), attrsFold],
      }),
    ],
  });

  const screen = openDetail({
    title: name,
    // A designed state line, never the entity id: "Locked", "72.4 °F", "Home".
    subtitle: formatState(state),
    body,
    origin,
    /* The update contract: the state line, the controls and the open Details
     * fold all repaint from each state batch; history and logbook are fetched
     * surfaces and stay as loaded. */
    update: (states, changed) => {
      liveStates = states ?? liveStates;
      if (changed.length && !changed.includes(entityId)) return;
      const current = liveStates?.[entityId] ?? null;
      screen.setSubtitle(formatState(current));
      if (fingerDown) {
        repaintHeld = true;
      } else {
        repaintControls();
      }
      paintAttributes(current);
      paintOfficial(current);
    },
  });
  screen.root.dataset.domain = domain;
  loadHistory(historyHours);
  return screen;
}
