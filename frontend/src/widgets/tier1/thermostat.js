/** The Thermostat tile — FR-W-2. Split out of `widgets/tier1.js`. */

import { el, icon as iconEl, setText } from '../../core/dom.js';
import { formatState, isUnavailable } from '../../core/format.js';
import { ICONS } from '../../core/icons.js';
import {
  isRange, rangeOf, rangeServiceData, rangeText, setRangeSide, stepRange,
} from '../../core/setpoints.js';
import { tweenNumber } from '../../core/tween.js';
import { createTile, tileHint, updateTile } from '../base.js';
import { attachRingDrag, buildArc, climateStep, repeatButton } from './thermostat-dial.js';
import { applyModeLabels, renderModes } from './thermostat-modes.js';

// --- Thermostat ------------------------------------------------------------

export const thermostatWidget = {
  type: 'thermostat',
  displayName: 'Thermostat',
  category: 'entity',
  defaultSize: { w: 4, h: 4 },
  minSize: { w: 3, h: 3 },
  supportedDomains: ['climate'],
  configSchema: [
    { key: 'entity_id', type: 'entity', label: 'Thermostat', required: true,
      domains: ['climate'] },
    { key: 'name', type: 'text', label: 'Name override' },
    /* Off the face by default — the artifact's thermostat has neither.
     *
     * Its card is exactly three things: the mode and the room's reading on the
     * header, the setpoint between a minus and a plus, and the word "target".
     * Mode is a thing you change twice a year; humidity is a thing you look up.
     * Both were living in an aside beside the dial, and on the desk's 5-column
     * card that aside had nowhere to go — it rendered as a narrow vertical slab
     * with two clipped glyphs in it, which is what a control looks like when it
     * has been given a quarter of the room it was designed for.
     *
     * Neither is lost: holding the card opens the entity sheet, which builds a
     * mode picker from the entity's own `hvac_modes` and has the width to show
     * the words. Same call as the calendar's view switcher, and the same escape
     * hatch — a board that wants them on the face can still say so. */
    { key: 'show_modes', type: 'boolean', label: 'Mode buttons on the face', default: false },
    /* The window unit's ⏻ — off the face unless a board asks (the central
     * heat's card has no power button in the D grammar; the bedroom AC's
     * does, because "off" is that unit's resting state and starting it is the
     * card's whole first gesture). */
    { key: 'show_power', type: 'boolean', label: 'Power button on the face', default: false },
    { key: 'power_mode', type: 'text', label: 'Mode the power button starts', default: 'cool' },
    { key: 'show_detail', type: 'boolean', label: 'Humidity and action on the face',
      default: false },
  ],
  render(ctx) {
    const entityId = ctx.config?.entity_id ?? '';
    const target = el('div', { class: 'hd-thermostat__target' });
    const current = el('div', { class: 'hd-thermostat__current' });
    // What the unit is actually *doing* — heating, cooling, idle — which is a
    // different question from what mode it is in. A heat-mode thermostat that
    // has reached its setpoint is idle, and a tile that only shows "Heat"
    // cannot tell you that.
    const action = el('div', { class: 'hd-thermostat__action' });
    const detail = el('div', { class: 'hd-thermostat__detail' });
    const modes = el('div', { class: 'hd-thermostat__modes' });
    // An arc, not a tinted circle. A thermostat's job is to answer "how far
    // through its range is this set" before you have read the number, and a
    // gauge does that at a glance where a colour wash does not.
    const arc = buildArc();

    const call = (service, data) =>
      ctx.callService('climate', service, {
        target: { entity_id: entityId },
        serviceData: data,
      }).catch((error) => ctx.notify?.(error?.message ?? 'Could not set temperature', 'error'));

    // Local echo so repeated steps accumulate instead of each fighting the
    // last-known state from the socket. `bump` moves the number, `commit`
    // sends it: a tap is bump-then-commit on release, and a hold is many bumps
    // and still exactly one commit — one service call per gesture, however
    // many degrees it travelled.
    //
    // Read through the live context, not the render-time one: a repeat can run
    // long after the state that was current at mount, and `root._ctx` is where
    // every update parks the truth. (`root` is assigned below; these closures
    // only run from event handlers, after it exists.)
    const live = () => root?._ctx ?? ctx;
    let pendingTarget = null;
    // A heat/cool unit holds a range: `pendingRange` is its echo, and `side`
    // which end the −/+ and the ring move ('low' heat-to, 'high' cool-to;
    // tapping the caption swaps them).
    let pendingRange = null;
    let side = 'low';
    let echoTimer = null;
    const bump = (delta) => {
      const attributes = live().state?.attributes ?? {};
      const step = climateStep(attributes);
      const range = pendingRange ?? rangeOf(attributes);
      if (range) {
        pendingRange = stepRange(range, side, delta, step, attributes);
        setText(target, rangeText(pendingRange));
        return;
      }
      const base = pendingTarget ?? attributes.temperature ?? 20;
      let next = Math.round((base + delta * step) * 10) / 10;
      // A held button stops at the ends the entity declares — repeating past
      // max_temp would show, then send, a setpoint the unit refuses.
      const min = Number(attributes.min_temp);
      const max = Number(attributes.max_temp);
      if (Number.isFinite(max)) next = Math.min(next, max);
      if (Number.isFinite(min)) next = Math.max(next, min);
      pendingTarget = next;
      // Painted directly, never tweened: during a hold the moving number *is*
      // the acknowledgement, and it has to track the repeat exactly.
      setText(target, `${pendingTarget}°`);
    };
    const commit = () => {
      if (pendingRange !== null) {
        call('set_temperature', rangeServiceData(pendingRange));
        const refs = root._refs;
        if (refs) {
          setText(refs.current, side === 'low'
            ? `heat to ${pendingRange.low}°` : `cool to ${pendingRange.high}°`);
          refs.captionHeld = true;
          clearTimeout(refs.captionTimer);
          refs.captionTimer = setTimeout(() => {
            refs.captionHeld = false;
            setText(refs.current, side === 'low' ? 'heat to' : 'cool to');
          }, 1400);
        }
        clearTimeout(echoTimer);
        echoTimer = setTimeout(() => {
          pendingRange = null;
        }, 3000);
        return;
      }
      if (pendingTarget === null) return;
      call('set_temperature', { temperature: pendingTarget });
      /* The caption says what was just asked for, then goes back to naming the
       * number. A setpoint sent over a socket takes a moment to come back, and
       * a card that shows the new number with no acknowledgement is a card you
       * press twice. `captionHeld` is what stops the next `update()` — which a
       * thermostat gets several of per second while the state settles — from
       * wiping the acknowledgement before it has been read. */
      const refs = root._refs;
      if (refs) {
        setText(refs.current, `set to ${pendingTarget}°`);
        refs.captionHeld = true;
        clearTimeout(refs.captionTimer);
        refs.captionTimer = setTimeout(() => {
          refs.captionHeld = false;
          setText(refs.current, 'target');
        }, 1400);
      }
      // The echo outlives the call so the next gesture accumulates from it
      // rather than fighting the stale state still on the socket.
      clearTimeout(echoTimer);
      echoTimer = setTimeout(() => {
        pendingTarget = null;
      }, 3000);
    };

    const readout = el('div', {
      class: 'hd-thermostat__readout',
      children: [
        arc.svg,
        el('div', {
          class: 'hd-thermostat__value',
          children: [target, current, action],
        }),
      ],
    });

    /* The D grammar's ⏻, for the unit whose resting state is off (the window
     * AC). One button, one meaning: running → off; off → the configured mode.
     * The central thermostat never shows it — mode changes are a twice-a-year
     * act that lives behind the hold. */
    const power = ctx.config?.show_power === true
      ? el('button', {
          class: 'hd-iconbtn hd-thermostat__power',
          attrs: { type: 'button', 'aria-label': 'Power', title: 'Power' },
          children: [iconEl(ICONS.powerOff ?? ICONS.power, { size: 24 })],
          on: {
            pointerdown: (event) => event.stopPropagation(),
            click: (event) => {
              event.stopPropagation();
              const state = live().state;
              const off = state?.state === 'off';
              const startMode = live().config?.power_mode || 'cool';
              const modes = state?.attributes?.hvac_modes;
              const mode = off
                ? (Array.isArray(modes) && modes.includes(startMode)
                    ? startMode
                    : (modes ?? []).find((m) => m !== 'off') ?? startMode)
                : 'off';
              call('set_hvac_mode', { hvac_mode: mode });
            },
          },
        })
      : null;

    const dial = el('div', {
      class: 'hd-thermostat',
      children: [
        repeatButton('Decrease', ICONS.chevronDown, { onStep: () => bump(-1), onCommit: commit }),
        readout,
        repeatButton('Increase', ICONS.chevronUp, { onStep: () => bump(1), onCommit: commit }),
        power,
      ].filter(Boolean),
    });

    // Drag the ring: the arc is the control, not a chart. Fraction maps to
    // the entity's own range, snapped to its own step; the readout previews
    // and the arc follows; release commits once, through the same `commit`
    // the −/+ hold uses (same echo, same "set to N°" acknowledgement).
    attachRingDrag(readout, {
      // The detail ring's grab band, scaled to this arc (radius 42 in a 100
      // viewBox → the band is the outer half and a little past the rim).
      band: [0.55, 1.3],
      preview: (fraction) => {
        const attributes = live().state?.attributes ?? {};
        const min = Number(attributes.min_temp ?? 45);
        const max = Number(attributes.max_temp ?? 90);
        if (!(max > min)) return;
        const step = climateStep(attributes);
        const raw = min + fraction * (max - min);
        const range = pendingRange ?? rangeOf(attributes);
        if (range) {
          pendingRange = setRangeSide(range, side, Math.round(raw / step) * step, step, attributes);
          setText(target, rangeText(pendingRange));
          arc.set(Math.min(1, Math.max(0, (pendingRange[side] - min) / (max - min))));
          return;
        }
        pendingTarget = Math.round(raw / step) * step;
        pendingTarget = Math.round(pendingTarget * 10) / 10;
        setText(target, `${pendingTarget}°`);
        arc.set(Math.min(1, Math.max(0, (pendingTarget - min) / (max - min))));
      },
      commit,
    });

    // Detail and modes travel together in an aside so a wide tile can put them
    // *beside* the dial rather than under it. On a 9-column tile the dial is
    // sized by the row height and the remaining 400px was empty — the aside is
    // what turns that into a composition instead of a marooned gauge.
    const aside = el('div', {
      class: 'hd-thermostat__aside',
      children: [detail, modes],
    });

    const body = el('div', {
      class: 'hd-thermostat-body',
      children: [dial, aside],
    });

    const { root, refs } = createTile(ctx, { extraClass: 'hd-tile--thermostat', body });
    // The hold's doorway, named — same chip as the group instrument. A tile
    // child (never a body child: upward overflow reads as shed pressure).
    // The ring/−/+ manual lives here rather than under the setpoint: as a
    // caption it measured 1.1-1.3x the ring's diameter whenever the dial was
    // height-bound (the desk House page with the dock up), and a caption
    // drawn across the arc's strokes is the card colliding with itself.
    root.append(tileHint('ring or −/+ · hold for modes'));
    root._refs = {
      ...refs, target, current, action, detail, modes, arc, aside,
      call, getPending: () => pendingTarget,
      getPendingRange: () => pendingRange, getSide: () => side,
    };
    // A range unit's caption names the end the controls move; a tap swaps it.
    current.addEventListener('click', (event) => {
      if (!isRange(live().state?.attributes ?? {}) && pendingRange === null) return;
      event.stopPropagation();
      side = side === 'low' ? 'high' : 'low';
      if (!root._refs.captionHeld) setText(current, side === 'low' ? 'heat to' : 'cool to');
      this.update(root, live());
    });

    // What a thermostat gives up, in order.
    //
    // The setpoint and the pair of buttons that change it are the card: a
    // thermostat you cannot set is a thermometer. Everything else is context,
    // and context is what a short card spends first — the gauge before the
    // humidity, the humidity before what the unit is doing, and the mode strip
    // last, because it is the only other *control* on the card.
    //
    // The strip loses chips before it loses itself. Its grid folds to as many
    // columns as fit at touch size, so five modes on a narrow aside become two
    // rows — and it is the second row, not the strip, that is over the edge.
    // Dropping the far chips reflows it back to one row and keeps the control.
    // The *current* mode never goes: it is the strip's state as well as its
    // control, and a segmented row with nothing selected reads as broken.
    root._fitPlan = () => {
      /* One measurement per pass, at the head of the plan and not as a step.
       *
       * Whether a mode chip can afford its word is a layout question about
       * the strip, and the strip's height is what the ladder below is about
       * to measure — so it has to be settled FIRST. `installFit` invokes
       * `_fitPlan()` once per pass (`base.js:322`), after `stampRung` and
       * before the ladder measures anything, which is exactly what the rAF
       * and the `onSettled` re-entry this replaces were reaching for. A
       * ladder STEP would be wrong: `apply(shed)` is called by the descent,
       * not once per pass. */
      applyModeLabels(modes);
      return {
        regions: [modes],
        steps: [
          // The gauge answers "how far through its range" before you have read
          // the number. Lovely, and the first thing you can do without.
          //
          // `display`, not `hidden`: the attribute's `display: none` comes from
          // the UA stylesheet's HTML-namespaced rule, and this is an <svg>.
          { tier: 'decorative', apply: (shed) => { arc.svg.style.display = shed ? 'none' : ''; } },
          { tier: 'decorative', node: detail },
          { tier: 'decorative', node: action },
          ...[...modes.children]
            .filter((chip) => !chip.classList.contains('is-current'))
            .reverse()
            .map((chip) => ({ tier: 'preferred', node: chip })),
          { tier: 'preferred', node: modes },
        ],
        // Not even the readout fits. The header is the whole card now, so the
        // setpoint moves into it — "Heat · 71°" is the fact somebody walked over
        // to check, and a card that says only "Heat" has kept its shape and lost
        // its point.
        onMinimal: () => {
          const setpoint = target.textContent;
          setText(refs.valueNode, [
            formatState((root._ctx ?? ctx).state),
            setpoint && setpoint !== '—' ? setpoint : null,
          ].filter(Boolean).join(' · '));
        },
      };
    };
    /* The private ResizeObserver on the aside is GONE, and nothing replaces
     * it: the tile's own observer already covers this. `keepFitted(box, plan,
     * { observe = box })` (`core/fit.js:246`) watches the tile root, and the
     * aside's width is a function of the tile's — so a second observer on a
     * child was a second loop answering a question the first one already
     * asks, one frame later and out of step with the ladder. Contract §5. */
    this.update(root, ctx);
    return root;
  },
  update(root, ctx) {
    const refs = root._refs;
    if (!refs) return;
    updateTile(root, refs, ctx);

    const attributesNow = ctx.state?.attributes ?? {};
    const range = refs.getPendingRange() ?? rangeOf(attributesNow);
    if (range) {
      // Heat/cool: both ends on the face, the gauge at the end the controls move.
      setText(refs.target, rangeText(range));
      if (!refs.captionHeld) setText(refs.current, refs.getSide() === 'low' ? 'heat to' : 'cool to');
      const lo = Number(attributesNow.min_temp ?? 45);
      const hi = Number(attributesNow.max_temp ?? 90);
      refs.arc?.set(hi > lo ? Math.min(1, Math.max(0, (range[refs.getSide()] - lo) / (hi - lo))) : null);
      thermostatWidget._header(refs, ctx);
      renderModes(refs, ctx);
      root.classList.toggle('is-on', ctx.state?.state !== 'off' && !isUnavailable(ctx.state));
      root._fit?.reflow();
      return;
    }
    const pending = refs.getPending();
    // `?? ` and a null check, not `!== undefined`: Home Assistant sends
    // `temperature: null` for a climate entity that is off, and `null !==
    // undefined` is true — so every thermostat that was off rendered "null°"
    // in 40px type.
    const targetValue = pending ?? ctx.state?.attributes?.temperature ?? null;
    if (targetValue === null || targetValue === '' || Number.isNaN(Number(targetValue))) {
      setText(refs.target, '—');
    } else {
      // A nudge is one step; a mode change can be twenty degrees. `range`
      // keeps the first a travel and the second an arrival.
      tweenNumber(refs.target, Number(targetValue), {
        range: 12,
        format: (value) => `${Math.round(value * 2) / 2}°`,
      });
    }

    /* "target" under the number; "Heat · now 71°" on the header line.
     *
     * These were the other way round: the caption under the setpoint read
     * "now 87°" and the header read "Heat", so the card showed two
     * temperatures stacked with nothing saying which was which — the big one
     * was the target and the small one was the room, and you had to know that.
     * The artifact labels the big number "target" and puts the room's reading
     * on the header line beside the mode, where it reads as context rather
     * than as a second setpoint.
     *
     * The caption doubles as the acknowledgement: on a change it says "set to
     * 72°" for a beat and then goes back to "target", which is the artifact's
     * own behaviour and the only feedback a card gets for a service call that
     * takes a second to come back round the socket. */
    // One word, so it fits inside the ring's inner chord at every dial size
    // the fit can produce; the "ring or −/+" manual is the hint chip's.
    if (!refs.captionHeld) setText(refs.current, 'target');
    thermostatWidget._header(refs, ctx);

    // Position the gauge from the entity's own range, not a guess: a heat pump
    // set to 7-35 and a US furnace set to 45-90 would otherwise show the same
    // number at wildly different angles.
    const attributes = ctx.state?.attributes ?? {};
    const min = Number(attributes.min_temp ?? 45);
    const max = Number(attributes.max_temp ?? 90);
    const numeric = Number(targetValue);
    refs.arc?.set(
      Number.isFinite(numeric) && max > min
        ? Math.min(1, Math.max(0, (numeric - min) / (max - min)))
        : null,
    );

    // What it is doing right now, from `hvac_action` where the integration
    // reports it. "Heat" is the intent; "Heating" is the fact.
    const running = attributes.hvac_action ?? null;
    setText(
      refs.action,
      ctx.config?.show_detail !== true || !running || running === 'off'
        ? ''
        : String(running).replace(/_/g, ' '),
    );
    refs.action.dataset.action = running ?? '';

    // Humidity where the unit reports it, because on an AC that is half the
    // reason you walked over to look at it.
    const humidity = attributes.current_humidity;
    setText(
      refs.detail,
      ctx.config?.show_detail !== true || humidity === undefined || humidity === null
        ? ''
        : `${Math.round(humidity)}% humidity`,
    );

    renderModes(refs, ctx);

    root.classList.toggle('is-on', ctx.state?.state !== 'off' && !isUnavailable(ctx.state));
    const power = root.querySelector('.hd-thermostat__power');
    if (power) {
      const off = ctx.state?.state === 'off';
      power.classList.toggle('is-running', !off);
      power.setAttribute('aria-pressed', off ? 'false' : 'true');
      power.setAttribute('aria-label', off ? 'Turn on' : 'Turn off');
    }
    // The chips are part of the shed plan and were just rebuilt — the measure
    // `updateTile` took is of a strip that no longer exists.
    root._fit?.reflow();
  },
  _header(refs, ctx) {
    // "Heat · heating · now 78°": the intent, the fact, the room. `hvac_action`
    // is the fact — a heat-mode unit at its setpoint is idle, and a header
    // that only says "Heat" cannot tell you that (the D grammar's status line).
    const currentValue = ctx.state?.attributes?.current_temperature ?? null;
    const acting = ctx.state?.attributes?.hvac_action;
    setText(refs.valueNode, [
      formatState(ctx.state),
      acting && acting !== 'off' && String(acting) !== String(ctx.state?.state)
        ? String(acting).replace(/_/g, ' ')
        : null,
      currentValue === null || Number.isNaN(Number(currentValue))
        ? null
        : `now ${currentValue}°`,
    ].filter(Boolean).join(' · '));
  },
};
