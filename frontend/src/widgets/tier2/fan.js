/**
 * The fan (FR-W-13): its face and its −/+ steps. Its sheet is in `domain.js`.
 * Split out of `tier2.js`.
 */

import { el, icon as iconEl, setText } from '../../core/dom.js';
import { formatState, isActive, isUnavailable } from '../../core/format.js';
import { ICONS } from '../../core/icons.js';
import { createTile, instFigure, tileHint, updateTile } from '../base.js';
import { openFanSheet } from './domain.js';

/**
 * What a fan's face says about itself.
 *
 * USER-REPORTED: "should be able to set bedroom level not just on/off it has
 * like 6 different speeds I think." The depth was already there — the hold
 * sheet has offered preset chips or a percentage slider since #119 — but the
 * face said "On", so the panel gave no sign that a speed existed, let alone
 * which one was running. A card whose glance answer is "On" for a fan at speed
 * 1 and a fan at speed 6 is not answering the question anybody asks about a
 * fan at 3am.
 *
 * The master bedroom fan reports `preset_modes: ["1".."6"]` and no percentage,
 * which is exactly the shape that made the slider render as a dead gray bar
 * before — so both shapes are read here, and a fan that reports neither still
 * gets its plain state rather than a blank.
 */
export function fanFaceValue(state) {
  if (!state || isUnavailable(state)) return formatState(state);
  if (!isActive(state)) return 'Off';
  const { percentage, preset_mode: preset } = state.attributes ?? {};
  // A bare numeric preset needs the noun supplied: "On · 3" leaves you working
  // out what the 3 counts, where "On · Speed 3" does not. A named mode already
  // carries its own meaning, so "On · Breeze" is left alone.
  if (preset != null && String(preset).trim()) {
    const label = /^\d+$/.test(String(preset).trim()) ? `Speed ${preset}` : String(preset);
    return `On · ${label}`;
  }
  if (typeof percentage === 'number' && Number.isFinite(percentage)) {
    return percentage > 0 && percentage < 100 ? `On · ${Math.round(percentage)}%` : 'On';
  }
  return 'On';
}

/**
 * The fan's speed, as an instrument can step it.
 *
 * Two shapes in the wild: preset fans (the master bedroom's reports
 * `preset_modes: ["1".."6"]` and no percentage) and percentage fans. Both
 * become the same model — where it is, how far it goes, and what one step is
 * — so the face's −/+ can speak either without two code paths downstream.
 */
export function fanSpeedModel(state) {
  const attributes = state?.attributes ?? {};
  const presets = Array.isArray(attributes.preset_modes) ? attributes.preset_modes : [];
  if (attributes.percentage == null && presets.length > 0) {
    const index = presets.indexOf(attributes.preset_mode);
    return { kind: 'preset', presets, index, count: presets.length };
  }
  if (typeof attributes.percentage === 'number' || attributes.percentage === null) {
    const step = Number(attributes.percentage_step);
    return {
      kind: 'percent',
      value: typeof attributes.percentage === 'number' ? attributes.percentage : 0,
      step: Number.isFinite(step) && step > 0 ? step : 25,
    };
  }
  return { kind: null };
}

/** The service call one −/+ step means, or null at an end stop / no model. */
export function fanStepCall(state, direction) {
  const model = fanSpeedModel(state);
  if (model.kind === 'preset') {
    const at = model.index >= 0 ? model.index : direction > 0 ? -1 : 0;
    const next = at + direction;
    if (next < 0 || next >= model.count) return null;
    return ['set_preset_mode', { preset_mode: model.presets[next] }];
  }
  if (model.kind === 'percent') {
    const next = Math.max(0, Math.min(100, model.value + direction * model.step));
    if (next === model.value) return null;
    return ['set_percentage', { percentage: next }];
  }
  return null;
}

/* The fan is a D instrument now: the big figure says the speed ("5" of 6, or
 * 60%), −/+ step it, ⏻ stops and starts it, and the hold keeps the full
 * speed sheet. The compact face it replaces said "On · Speed 5" and offered
 * nothing but a toggle — a two-row card that was almost entirely hollow
 * (the bedroom wall, photographed). */
export const fanWidget = {
  type: 'fan',
  displayName: 'Fan',
  category: 'entity',
  defaultSize: { w: 3, h: 2 },
  minSize: { w: 2, h: 1 },
  supportedDomains: ['fan'],
  configSchema: [
    { key: 'entity_id', type: 'entity', label: 'Fan', required: true, domains: ['fan'] },
    { key: 'name', type: 'text', label: 'Name override' },
  ],
  render(ctx) {
    const live = () => root._ctx ?? ctx;
    const entityId = ctx.config?.entity_id;
    const call = (service, data = {}) =>
      live().callService('fan', service, {
        target: { entity_id: entityId },
        serviceData: data,
      }).catch((error) => live().notify?.(error?.message ?? 'Command failed', 'error'));

    const { figure, big, cap } = instFigure('hd-fan__figure');

    const step = (direction) => {
      const stepCall = fanStepCall(live().state, direction);
      if (!stepCall) return;
      call(...stepCall);
    };
    const button = (label, path, onPress, extra = null) =>
      el('button', {
        class: ['hd-iconbtn', extra],
        attrs: { type: 'button', 'aria-label': label, title: label },
        children: [iconEl(path, { size: 24 })],
        on: {
          pointerdown: (event) => event.stopPropagation(),
          click: (event) => { event.stopPropagation(); onPress(); },
        },
      });
    const pris = el('div', {
      class: 'hd-inst__pris',
      children: [
        button('Slower', ICONS.chevronDown, () => step(-1)),
        button('Faster', ICONS.chevronUp, () => step(1)),
        button('Power', ICONS.powerOff ?? ICONS.power, () => call(isActive(live().state) ? 'turn_off' : 'turn_on'),
          'hd-fan__power'),
      ],
    });
    const body = el('div', {
      class: 'hd-fan',
      children: [el('div', { class: 'hd-fan__foot', children: [figure, pris] })],
    });

    const { root, refs } = createTile(ctx, { extraClass: 'hd-tile--fan', body });
    root.append(tileHint('hold for speeds'));
    root._openControls = () => openFanSheet(root._ctx ?? ctx);
    // The face writes its own value, because "On" is not what anybody wants to
    // know about a fan with six speeds — see `fanFaceValue`.
    root._refs = { ...refs, big, cap, figure, ownsValue: true };
    /* The short-card rung is declared, not discovered: at `strip` the figure
     * yields by `runtime/css/detail/thermostat.css`'s rule and the header
     * keeps the speed (`fanFaceValue` already says it). The primaries never
     * yield — a fan card that cannot step is a thermometer with a blade — so
     * nothing else is declared and the base ladder keeps the rest. */
    this.update(root, ctx);
    return root;
  },
  update(root, ctx) {
    if (!root._refs) return;
    setText(root._refs.valueNode, fanFaceValue(ctx.state));
    const model = fanSpeedModel(ctx.state);
    const on = isActive(ctx.state);
    if (!on) {
      setText(root._refs.big, 'Off');
      setText(root._refs.cap, 'power starts it · −/+ sets the speed');
    } else if (model.kind === 'preset') {
      const preset = ctx.state?.attributes?.preset_mode;
      const numeric = /^\d+$/.test(String(preset ?? '').trim());
      setText(root._refs.big, numeric ? String(preset) : String(preset ?? '—'));
      setText(root._refs.cap, numeric
        ? `of ${model.count} · −/+ steps · power stops`
        : `−/+ steps · power stops`);
    } else if (model.kind === 'percent') {
      setText(root._refs.big, `${Math.round(model.value)}%`);
      setText(root._refs.cap, 'speed · −/+ steps · power stops');
    } else {
      setText(root._refs.big, 'On');
      setText(root._refs.cap, 'power stops it');
    }
    const power = root.querySelector('.hd-fan__power');
    if (power) {
      power.classList.toggle('is-running', on);
      power.setAttribute('aria-pressed', on ? 'true' : 'false');
      power.setAttribute('aria-label', on ? 'Turn off' : 'Turn on');
    }
    updateTile(root, root._refs, {
      ...ctx,
      openControlsSheet: root._openControls,
      // Tap keeps the grammar default (toggle); hold opens the speed sheet.
      // Only an action the author actually set may override — the server's
      // null-filled shape must not erase the depth.
      actions: {
        hold: { action: 'control-sheet' },
        ...Object.fromEntries(
          Object.entries(ctx.actions ?? {}).filter(([, action]) => action != null),
        ),
      },
    });
    root.classList.toggle('is-on', on);
  },
};
