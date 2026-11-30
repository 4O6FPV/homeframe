/** The Sensor tile, its companion reading and sparkline — FR-W-2. Split out of `widgets/tier1.js`. */

import { el, setText } from '../../core/dom.js';
import { formatState, isActive, isUnavailable } from '../../core/format.js';
import { restingInterval } from '../../core/rest.js';
import { createTile, updateTile } from '../base.js';
import { seriesFromHistory } from '../graph.js';
import { buildSparkline, SPARK_POINTS, sparklineRefreshMs } from '../sparkline.js';

// --- Sensor ----------------------------------------------------------------

export const sensorWidget = {
  type: 'sensor',
  displayName: 'Sensor',
  category: 'entity',
  defaultSize: { w: 3, h: 2 },
  minSize: { w: 2, h: 1 },
  supportedDomains: ['sensor', 'binary_sensor', 'number', 'input_number'],
  configSchema: [
    { key: 'entity_id', type: 'entity', label: 'Sensor', required: true },
    { key: 'name', type: 'text', label: 'Name override' },
    { key: 'icon', type: 'icon', label: 'Icon' },
    { key: 'prominent', type: 'boolean', label: 'Large value', default: false },
    // A companion reading under the main one — "319 W" over "179 kWh this
    // month" — so two facts about the same thing share one card instead of
    // telling one story twice across two.
    { key: 'secondary_entity', type: 'entity', label: 'Secondary reading' },
    { key: 'secondary_label', type: 'text', label: 'Secondary label' },
    // A state under the name — "Charging" / "Disconnected" on the car card —
    // filling the header line a prominent sensor otherwise leaves blank.
    { key: 'status_entity', type: 'entity', label: 'Status entity' },
    // Recent history as a small area sparkline under the value — opt-in,
    // because a history fetch per tile is real work on a Pi and most sensors
    // are glanced at for their now, not their shape.
    { key: 'sparkline', type: 'boolean', label: 'Show sparkline', default: false },
    { key: 'sparkline_hours', type: 'number', label: 'Sparkline hours',
      default: 24, min: 1, max: 168 },
  ],
  render(ctx) {
    const bigValue = el('div', { class: 'hd-sensor__value' });
    const secondary = el('div', { class: 'hd-sensor__secondary' });
    const spark = el('div', { class: 'hd-sensor__spark' });
    spark.hidden = true;
    const { root, refs } = createTile(ctx, {
      extraClass: 'hd-tile--sensor',
      body: el('div', { class: 'hd-sensor', children: [bigValue, secondary, spark] }),
    });

    // A sensor's reading is the card. The shape of its recent history is
    // context, and the companion reading is a second fact about the same
    // thing — both worth having, neither worth the number they sit under.
    root._fitPlan = () => ({
      steps: [
        { tier: 'decorative', node: spark },
        /* The companion reading folds rather than disappears.
         *
         * The car card is the case that made this matter: a board asks for
         * "72%" and "214 mi" and a one-row cell has no second line, so the
         * range was shed and the card answered half the question it was
         * configured to answer. Charge without range is the number you cannot
         * act on — nobody plans a drive in percent.
         *
         * So a shed here is a change of shape, not a loss of fact: the reading
         * moves up beside the first one as "72% · 214 mi". It only truly goes
         * when the value line itself cannot hold it, which the ladder's next
         * rung handles. */
        { tier: 'preferred', apply: (shed) => {
          root._foldSecondary = shed;
          // `root._refs`, not the `refs` createTile handed back: the secondary
          // line is this widget's own node and is only on the merged set. The
          // narrower object made `paintReadings` return at its first guard, so
          // the fold silently did nothing and the range still vanished.
          paintReadings(root, root._refs, root._ctx ?? ctx);
        } },
      ],
      // A prominent sensor moved its number into the body, and the body is
      // gone. Put it back on the state line rather than leave a card that
      // names a sensor and reports nothing.
      onMinimal: () => {
        if ((root._ctx ?? ctx).config?.prominent !== true) return;
        const live = root._ctx ?? ctx;
        setText(refs.valueNode, isUnavailable(live.state) ? 'offline' : formatState(live.state));
      },
    });

    const live = () => root._ctx ?? ctx;
    const sparkState = { destroyed: false, timer: null };
    const loadSpark = async () => {
      const config = live().config ?? {};
      const entityId = config.entity_id;
      if (config.sparkline !== true || !entityId || sparkState.destroyed) return;
      if (!live().api?.getHistory) return; // builder preview has no data plane
      try {
        const data = await live().api.getHistory(
          entityId,
          clampSparkHours(config.sparkline_hours),
          { points: SPARK_POINTS },
        );
        if (sparkState.destroyed) return;
        const svg = buildSparkline(seriesFromHistory(data?.history));
        // Nothing honest to draw — a text sensor, an entity with no recorder —
        // collapses quietly. The sparkline is additive; the value above it is
        // the tile's actual answer.
        spark.replaceChildren(...(svg ? [svg] : []));
        spark.hidden = !svg;
      } catch {
        /* keep whatever was last drawn; a stale shape beats a flash of blank */
      }
    };

    if (ctx.config?.sparkline === true) {
      loadSpark();
      // Lazy on the low tier (NFR-1): 5-minute refresh, and nothing animates —
      // the sparkline is a static redraw either way. Rests with the panel:
      // no history fetch behind the screensaver, one refresh on wake if any
      // tick was skipped (core/rest.js).
      sparkState.stopRefresh = restingInterval(loadSpark, sparklineRefreshMs());
      root._destroy = () => {
        sparkState.destroyed = true;
        sparkState.stopRefresh();
      };
    }

    root._refs = { ...refs, bigValue, secondary, spark, loadSpark };
    this.update(root, ctx);
    return root;
  },
  update(root, ctx) {
    const refs = root._refs;
    if (!refs) return;
    updateTile(root, refs, ctx);

    const prominent = ctx.config?.prominent === true;
    root.classList.toggle('is-prominent', prominent);
    // Deliberately *not* animated.
    //
    // The rule the whole panel follows: travel what the user commanded, show
    // instantly what the world reported. A brightness you dragged or a setpoint
    // you nudged should move, because the motion is the acknowledgement of your
    // own action. A thermometer is not acknowledging anything — it is telling
    // you a fact, and a fact you have to wait four hundred milliseconds to read
    // correctly is a worse fact. The NFR-4 latency test caught this within
    // minutes of it being wrong, which is the right outcome.
    // Offline says offline. The unavailable branch used to leave the card a
    // lone display dash — indistinguishable from still-loading, which is the
    // one thing a wall panel must never be ambiguous about. The dash stays as
    // the shape of "no number", and the value line names the reason in dim
    // ink; the icon wears the night screen's desaturation (runtime.css).
    const offline = isUnavailable(ctx.state);
    setText(refs.bigValue, prominent ? (offline ? '—' : formatState(ctx.state)) : '');
    // The compact face writes an empty string here and the node stayed in
    // flow: not `[hidden]`, so the body's stand-down rule (`.hd-sensor:not(
    // :has(> :not([hidden])))`, runtime.css) never matched, `flex: 1` on a
    // box with nothing in it kept the header pinned to the top of the card,
    // and a compact sensor beside a toggle at the same height read name and
    // value at the top over a hollow while the toggle wore the tall column.
    // Hidden as well as empty, the body stands down and the header takes the
    // composition every other press card in the row wears.
    refs.bigValue.hidden = !prominent;
    // With the value shown large, repeating it in the header is noise — but a
    // *different* fact is welcome there: the status entity, when one is named.
    // Not while offline: "Charging" under a dead power sensor would be the
    // tile contradicting itself.
    const statusId = ctx.config?.status_entity;
    const statusState = statusId ? ctx.states?.[statusId] : null;
    setText(
      refs.valueNode,
      offline
        ? 'offline'
        : statusState
          ? formatState(statusState)
          : prominent
            ? ''
            : formatState(ctx.state),
    );
    paintReadings(root, refs, ctx);
    root.classList.toggle('has-spark', ctx.config?.sparkline === true);
    root.classList.toggle('is-on', isActive(ctx.state));
  },
};

/**
 * The reading, the companion reading, and the single line they become.
 *
 * Both the update path and the fit ladder write these, so the text is built in
 * one place — two writers formatting the same two facts is how a card ends up
 * saying "214 mi range" on one pass and "214 mi" on the next.
 */
export function secondaryText(ctx) {
  const secondaryId = ctx.config?.secondary_entity;
  const secondaryState = secondaryId ? ctx.states?.[secondaryId] : null;
  if (!secondaryState) return { full: '', short: '' };
  const reading = formatState(secondaryState);
  const label = ctx.config?.secondary_label;
  return {
    full: label ? `${reading} ${label}` : reading,
    // Folded onto the value line the label comes off: the unit is already
    // there, and "72% · 214 mi range" spends four characters saying what "mi"
    // has said.
    short: reading,
  };
}

function paintReadings(root, refs, ctx) {
  if (!refs?.secondary) return;
  const { full, short } = secondaryText(ctx);
  const folded = root._foldSecondary === true && Boolean(short);
  setText(refs.secondary, full);
  refs.secondary.hidden = !full || folded;

  // The value line carries the fold. `statusEntity` and `prominent` already
  // own this node in their own cases, so the fold only applies where it is
  // actually the state being shown.
  const owned = Boolean(ctx.config?.status_entity) || ctx.config?.prominent === true;
  if (folded && !owned && !isUnavailable(ctx.state)) {
    setText(refs.valueNode, `${formatState(ctx.state)} · ${short}`);
    // The shorter thing a very narrow card can still say in full, rather than
    // the folded line with its end cut off.
    refs.valueNode.dataset.short = formatState(ctx.state);
  } else {
    delete refs.valueNode.dataset.short;
  }
}

/** The sparkline's window, kept inside what the history endpoint will serve. */
function clampSparkHours(value) {
  const hours = Number(value ?? 24);
  return Number.isFinite(hours) ? Math.min(168, Math.max(1, Math.round(hours))) : 24;
}
