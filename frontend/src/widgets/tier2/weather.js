/**
 * Weather (FR-W-10) — a parity widget, split out of `tier2.js`.
 */

import { NAME, el, setText } from '../../core/dom.js';
import { clamp } from '../../core/format.js';
import { restingInterval } from '../../core/rest.js';
import { conditionLabel, isNightNow, weatherIcon } from '../../core/weather.js';
import { alertBanner, alertsOf } from '../../core/weather-alerts.js';
import { createTile, updateTile } from '../base.js';
import { buildSparkline } from '../sparkline.js';
import { formatDegrees, formatForecastLabel, insideReadingValue, isNumber } from './weather-values.js';

/** Forecasts change slowly, and a wall panel should not poll like a browser. */
const REFRESH_MS = 15 * 60 * 1000;

export const weatherWidget = {
  type: 'weather',
  displayName: 'Weather',
  category: 'entity',
  defaultSize: { w: 6, h: 5 },
  minSize: { w: 3, h: 3 },
  supportedDomains: ['weather'],
  configSchema: [
    { key: 'entity_id', type: 'entity', label: 'Weather', required: true, domains: ['weather'] },
    // Not a title: the header takes the weather entity's own place. This is
    // the label over the *second* reading, so a board says which room the
    // indoor sensor is in.
    { key: 'name', type: 'text', label: 'Room (labels the inside reading)' },
    { key: 'forecast', type: 'select', label: 'Forecast', default: 'daily',
      options: ['daily', 'hourly', 'none'] },
    { key: 'periods', type: 'number', label: 'Periods shown', default: 5, min: 1, max: 12 },
    // A room thermometer beside the sky — "61° outside · 73° inside" is the
    // comparison a person at a desk actually makes, and it frees the board
    // from spending a whole card on a single indoor number.
    { key: 'inside_entity', type: 'entity', label: 'Inside temperature' },
  ],

  render(ctx) {
    const current = el('div', { class: 'hd-weather__current' });
    const forecastRow = el('div', { class: 'hd-weather__forecast' });
    // The week's highs as a line, for a theme with sparklines on (data-th-spark;
    // themes/board.css shows it, hidden otherwise).
    const spark = el('div', { class: 'hd-weather__spark', attrs: { 'aria-hidden': 'true' } });
    // An official alert in effect (core/weather-alerts.js): a line over the readings.
    const official = el('div', { class: 'hd-weather__official' });
    const body = el('div', { class: 'hd-weather', children: [official, current, forecastRow, spark] });

    const { root, refs } = createTile(ctx, { extraClass: 'hd-tile--weather', body });

    // What a forecast gives up, in order.
    //
    // The temperature and the condition are why anyone looks at this card;
    // everything else answers a question they did not ask yet. So the card
    // tightens first, then loses the forecast a day at a time from the far end
    // — Thursday is worth less than tomorrow — and only then the whole strip.
    //
    // Days shed individually rather than as a block: five days that do not fit
    // usually means three that do, and three real days beat none.
    //
    // Two steps used to sit in this list naming `refs.detailLine` and
    // `refs.glyph`, which stopped being appended to the card when it became two
    // labeled columns. A step whose node is not in the document sheds nothing
    // and measures no smaller, so the pass burned two of its four moves finding
    // that out before it reached the ones that work.
    root._fitPlan = () => {
      /* Which days the strip has *width* for.
       *
       * The ladder measures height, so a narrow strip used to squeeze five
       * columns into five cramped pills and never shed one. The columns carry
       * a width floor now and the strip wraps past it (runtime.css), which
       * turns the width problem into the height problem the ladder already
       * solves — but only if the days that wrapped are shed *before* the
       * reading is made dense, or every narrow-but-tall card would pay for a
       * sixth column with a smaller temperature. So the plan counts the
       * columns the strip is wide enough for and puts the rest first.
       * jsdom reports no widths; there the count is "all of them" and the
       * order is the height-first one below. */
      const days = [...forecastRow.children];
      let fitting = days.length;
      if (days.length && typeof getComputedStyle === 'function') {
        const colStyle = getComputedStyle(days[0]);
        const minWidth = parseFloat(colStyle.minWidth);
        const gap = parseFloat(getComputedStyle(forecastRow).columnGap) || 0;
        const width = forecastRow.clientWidth;
        if (minWidth > 0 && width > 0) {
          fitting = Math.max(1, Math.min(days.length,
            Math.floor((width + gap) / (minWidth + gap))));
        }
      }
      const wrapped = days.slice(fitting).reverse();
      const kept = days.slice(0, fitting).reverse();
      return {
      // `.hd-weather__forecast` is its own region, so a strip whose columns do
      // not fit reports the overflow rather than clipping it silently — the
      // card measured as honest while the last day was cut in half.
      regions: [forecastRow, current, body],
      steps: [
        // The days there is no room across for, far end first.
        ...wrapped.map((day) => ({ tier: 'decorative', node: day })),
        // Shrink before dropping. The temperature is set at 52px because a
        // weather card is read from the doorway; on a card with 80px of body
        // that same 52px is what evicts the entire forecast. A smaller number
        // you can still read across the room, with five days under it, is a
        // better card than a huge one with nothing.
        { tier: 'decorative', apply: (shed) => body.classList.toggle('is-dense', shed) },
        ...kept.map((day) => ({
          tier: 'preferred', node: day,
        })),
        { tier: 'preferred', node: forecastRow },
      ],
      // A card too short for even a temperature at display size still owes an
      // answer. "71° · Partly cloudy" on the state line is that answer.
      onMinimal: () => {
        const attributes = (root._ctx ?? ctx).state?.attributes ?? {};
        const condition = (root._ctx ?? ctx).state?.state;
        setText(refs.valueNode, [
          formatDegrees(attributes.temperature),
          conditionLabel(condition, { isNight: isNightNow((root._ctx ?? ctx).states ?? {}) }),
        ].filter((part) => part && part !== '—').join(' · '));
      },
      };
    };
    const live = () => root._ctx ?? ctx;
    const state = { forecast: [], destroyed: false, timer: null, retry: 0, retryTimer: null };

    const load = async () => {
      const kind = live().config?.forecast ?? 'daily';
      const entityId = live().config?.entity_id;
      if (!entityId || kind === 'none') {
        state.forecast = [];
        paintForecast();
        return;
      }
      try {
        const next = await live().api.getForecast(entityId, kind);
        state.forecast = Array.isArray(next) ? next : [];
        state.retry = 0;
      } catch {
        /* Keep the last good forecast, and come back sooner.
         *
         * This used to blank the forecast on any failure and then wait out the
         * full fifteen-minute refresh. Both halves were wrong. Observed on the
         * desk: one failed call at boot — the card mounts before the socket is
         * necessarily up — left the strip empty for the next quarter of an
         * hour, and because the strip is `flex: none` an empty one collapses to
         * nothing, so the card showed a large void with the readings pushed
         * against its bottom edge. Meanwhile the API answered a hand-made call
         * with six days, instantly.
         *
         * A slightly stale forecast beats no forecast, and beats a void by a
         * mile. The backoff caps at the normal refresh so a genuinely dead
         * service is not hammered. */
        state.retry = Math.min((state.retry || 0) + 1, 5);
        clearTimeout(state.retryTimer);
        state.retryTimer = setTimeout(load, Math.min(30_000 * state.retry, REFRESH_MS));
      }
      paintForecast();
    };

    const paintForecast = () => {
      if (state.destroyed) return;
      const periods = clamp(live().config?.periods ?? 5, 1, 12);
      const hourly = (live().config?.forecast ?? 'daily') === 'hourly';
      const shown = state.forecast.slice(0, periods);
      const night = isNightNow(live().states ?? {});

      // The week's whole range, so every day's bar is drawn against the same
      // scale. Bars scaled per row are the classic forecast mistake: every day
      // looks equally warm, and the one that matters — the cold snap on
      // Thursday — is the same length as the rest.
      const lows = shown.map((entry) => entry.templow).filter(isNumber);
      const highs = shown.map((entry) => entry.temperature).filter(isNumber);
      const floor = Math.min(...lows, ...highs);
      const ceiling = Math.max(...lows, ...highs);
      const span = Math.max(1, ceiling - floor);
      const line = buildSparkline(shown.map((entry, i) => ({ at: i, value: entry.temperature })).filter((p) => isNumber(p.value)));
      spark.replaceChildren(...(line ? [line] : []));

      forecastRow.replaceChildren(
        ...shown.map((entry, index) => {
          const low = isNumber(entry.templow) ? entry.templow : null;
          const high = isNumber(entry.temperature) ? entry.temperature : null;
          const children = [
            el('span', {
              class: 'hd-weather__period-label',
              // "Today" rather than the weekday it happens to be: a forecast
              // whose first column you have to work out is one you read twice.
              text: index === 0 && !hourly
                ? 'Today'
                : formatForecastLabel(entry.datetime, hourly),
            }),
            el('span', {
              class: 'hd-weather__period-icon',
              children: [weatherIcon(entry.condition, { isNight: night && hourly, size: 18 })],
            }),
          ];

          /* Day, glyph, a *vertical* range, then high over low.
           *
           * The bar runs up the column in the artifact, not across it, and the
           * order matters as much as the direction: the eye reads the shape of
           * the week down the strip and only then drops to a number. Ours drew
           * a horizontal bar between the two figures, which reads as a progress
           * meter for the day rather than as where that day sits in the week.
           *
           * Scaled against the whole week, not per column — bars scaled per row
           * make every day look equally warm and hide the cold snap, which is
           * the one thing a forecast is for. */
          if (low !== null && high !== null) {
            children.push(
              el('span', {
                class: 'hd-weather__range',
                children: [
                  el('span', {
                    class: 'hd-weather__range-fill',
                    style: {
                      bottom: `${((low - floor) / span) * 100}%`,
                      height: `${((high - low) / span) * 100}%`,
                    },
                  }),
                ],
              }),
            );
          }
          if (high !== null) {
            children.push(
              el('span', { class: 'hd-weather__period-high', text: formatDegrees(high) }),
            );
          }
          if (low !== null) {
            children.push(el('span', { class: 'hd-weather__period-low', text: formatDegrees(low) }));
          }

          return el('div', {
            class: ['hd-weather__period', index === 0 ? 'is-today' : null],
            children,
          });
        }),
      );
      // Fresh rows, so the shed plan is a different list than the one the last
      // pass measured — and the forecast is the tallest thing on the card.
      root._fit?.reflow();
    };

    load();
    // Forecasts change slowly; a 15-minute refresh is plenty and keeps a wall
    // panel from calling the service constantly — and none at all while the
    // panel rests, with one refresh on wake (core/rest.js).
    state.stopRefresh = restingInterval(load, REFRESH_MS);

    root._destroy = () => {
      state.destroyed = true;
      state.stopRefresh();
      clearTimeout(state.retryTimer);
    };
    root._refs = { ...refs, current, forecastRow, official, state, load, paintForecast };
    this.update(root, ctx);
    return root;
  },

  update(root, ctx) {
    const refs = root._refs;
    if (!refs) return;
    updateTile(root, refs, ctx);

    const attributes = ctx.state?.attributes ?? {};
    const night = isNightNow(ctx.states ?? {});
    const condition = ctx.state?.state;

    /* No hero glyph, no separate detail line.
     *
     * Both used to be built here — a 64px condition icon and a "Feels like 68°
     * · 70% humidity · 7 mph wind" strip — and both stopped being appended when
     * the card became two labeled columns. They were still constructed on
     * every update and still named by the fit plan, which meant the pass's two
     * cheapest shed steps were pointing at nodes that had never been in the
     * document: the card looked like it had four ways to make room and had two.
     *
     * They are not coming back, because the artifact has neither. The glyph is
     * in the header at 19px, and everything the detail line said now rides the
     * qualifier under the figure it qualifies — "Partly cloudy · feels 68°"
     * under Outside, "70% humidity" under the room. A fact belongs beneath the
     * reading it is about, not in a run-on line beneath both. */

    /* The tile's own header, worn small.
     *
     * The artifact reuses the tile's glyph and label row rather than building a
     * second one — it just stops them being a 54px disc over two rows, because
     * on a card whose subject is a temperature that is a third of the glass
     * spent saying "weather". So the name and the condition sit on one line
     * beside a 32px glyph, and the stylesheet does it (`.hd-tile--weather
     * .hd-tile__header`). What changes here is only that the condition now has
     * somewhere to go. */

    /* Two labeled readings side by side, with a hairline between them.
     *
     * The artifact's weather card is OUTSIDE and OFFICE as equal columns, each
     * with its own small caps label, its own large figure, and its own
     * qualifier underneath. Ours had one hero — glyph, temperature, condition
     * — with the room reading tacked on beside it as an afterthought, which is
     * why the card read as "the weather, plus a number" rather than as the
     * comparison somebody at a desk actually makes.
     *
     * The name and the condition move up into their own small head line: on a
     * weather card the temperature is the headline, and a 54px disc saying
     * "weather" was spending a third of the card on the least surprising fact
     * about it. */
    const insideValue = insideReadingValue(ctx);
    const roomLabel = (ctx.config?.name || '').trim();

    const block = (label, figure, qualifier, extra = null) => el('div', {
      class: ['hd-weather__block', extra].filter(Boolean),
      children: [
        el('span', { class: 'hd-weather__k', text: label, attrs: { ...NAME } }),
        el('div', {
          class: 'hd-weather__big',
          children: [
            el('span', { text: figure === null ? '—' : String(Math.round(figure)) }),
            el('small', { text: '\u00b0' }),
          ],
        }),
        qualifier ? el('span', { class: 'hd-weather__sub', text: qualifier }) : null,
      ].filter(Boolean),
    });

    refs.current.replaceChildren(
      el('div', {
        class: 'hd-weather__now',
        children: [
          block(
            'Outside',
            isNumber(attributes.temperature) ? attributes.temperature : null,
            /* "Sunny \u00b7 feels 57\u00b0" where the integration knows, "Sunny \u00b7 4 mph
             * wind" where it does not.
             *
             * The artifact's qualifier is always the second one, and this card
             * printed only the condition on the desk for as long as it has
             * existed \u2014 because `weather.forecast_home` publishes no
             * `apparent_temperature` at all. Met.no does not compute one.
             *
             * The temptation is to derive it from the dew point and the wind,
             * which are both there. Not taken: a heat index is a specific
             * formula with a specific validity range, and a number labeled
             * "feels" that this house's weather service never said is a number
             * nobody can check. The wind is measured, so the wind is what the
             * qualifier says instead. */
            [
              conditionLabel(condition, { isNight: night }),
              isNumber(attributes.apparent_temperature)
                ? `feels ${Math.round(attributes.apparent_temperature)}\u00b0`
                : isNumber(attributes.wind_speed)
                  ? `${Math.round(attributes.wind_speed)} ${attributes.wind_speed_unit ?? ''} wind`.trim()
                  : null,
            ].filter(Boolean).join(' \u00b7 '),
          ),
          // Only where the board named a room sensor. A card with nothing to
          // compare against shows one reading rather than a rule and a dash.
          insideValue === null ? null : el('span', { class: 'hd-weather__rule' }),
          insideValue === null ? null : block(
            roomLabel && !/^home$/i.test(roomLabel) ? roomLabel : 'Inside',
            insideValue,
            isNumber(attributes.humidity) ? `${Math.round(attributes.humidity)}% humidity` : null,
            'is-inside',
          ),
        ].filter(Boolean),
      }),
    );
    const banner = alertBanner(alertsOf(ctx.state));
    if (banner?.textContent !== refs.official.textContent) refs.official.replaceChildren(...(banner ? [banner] : []));
    root.classList.toggle('is-night', night);
    // The condition rides the header beside the place, which is where the
    // artifact puts it — it was blanked here and repeated inside the hero.
    setText(refs.valueNode, conditionLabel(condition, { isNight: night }));
    /* The header names the *outdoor* place; `name` names the room.
     *
     * The artifact's desk card reads "Home · Sunny" across the top, with
     * OUTSIDE and OFFICE as the two blocks beneath. Ours read "Office · Sunny"
     * over OUTSIDE and OFFICE — the room's name in both places and the house's
     * nowhere, so the card said which room it was standing in twice and never
     * said where the weather was.
     *
     * `name` was doing both jobs because it is the only string a board hands
     * this widget, and it is the room every board actually puts there
     * ("Office", "Bedroom", "Kitchen"). So the room keeps it and the header
     * takes the entity's own place: "Forecast Home" is a database row, "Home"
     * is where the weather is. `name` remains the last resort, for a board
     * pointing at an entity with no useful friendly name at all. */
    setText(
      refs.nameNode,
      attributes.friendly_name?.replace(/^forecast\s+/i, '').trim() ||
        ctx.config?.name ||
        'Weather',
    );
    // The current block was just rebuilt, so the measurement `updateTile` took
    // a moment ago was of the block that is no longer there.
    root._fit?.reflow();
  },
};
