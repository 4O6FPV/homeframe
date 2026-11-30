/**
 * Light detail — brightness, then whatever else this particular bulb can do.
 *
 * The tabs are built from the entity's own `supported_color_modes`, never from
 * a fixed list. A bulb that cannot change colour must not offer a colour wheel:
 * the tap produces a service call Home Assistant rejects, and the light sits
 * there unchanged while the panel looks broken. So a plain dimmer gets one tab,
 * a tunable-white bulb gets two, and a WLED strip gets three with its own
 * effects in the third — read from `effect_list`, which is the device telling
 * us what it has.
 *
 * The colour wheel is hue around and saturation out from the centre, which is
 * the arrangement every consumer app uses and therefore the one people arrive
 * already knowing. It is drawn as a conic gradient with a white radial over it
 * rather than as an image, so it costs nothing to ship and scales to any panel.
 */

import { el } from '../core/dom.js';
import { activeEffect, brightnessData, idleEffect, isIdleEffect } from '../core/effects.js';
import { friendlyName, isActive, isUnavailable, isolate } from '../core/format.js';
import { dimTarget } from '../core/levels.js';
import { createSlider } from '../core/slider.js';
import { createRing } from './ring.js';
import { detailSection, openDetail } from './screen.js';

/** Mireds are what HA speaks; Kelvin is what the label says. */
const MIN_KELVIN = 2000;
const MAX_KELVIN = 6500;

const COLOUR_MODES = new Set(['hs', 'rgb', 'rgbw', 'rgbww', 'xy']);
const TEMP_MODES = new Set(['color_temp']);

/** Saved colours. Warm first, because that is what a house is lit with. */
export const SWATCHES = [
  { label: 'Candle', kelvin: 2000 },
  { label: 'Warm', kelvin: 2700 },
  { label: 'Neutral', kelvin: 4000 },
  { label: 'Daylight', kelvin: 6000 },
  { label: 'Red', hs: [0, 90] },
  { label: 'Amber', hs: [35, 90] },
  { label: 'Green', hs: [130, 70] },
  { label: 'Blue', hs: [215, 85] },
  { label: 'Violet', hs: [270, 70] },
  { label: 'Pink', hs: [320, 70] },
];

/**
 * What this light can actually do.
 *
 * `supported_color_modes` is the honest answer and is present on every modern
 * light. The `hs_color`/`color_temp_kelvin` fallbacks cover older integrations
 * that report a current value without advertising the capability.
 */
export function capabilitiesOf(state) {
  const attributes = state?.attributes ?? {};
  const modes = new Set(attributes.supported_color_modes ?? []);
  const effects = Array.isArray(attributes.effect_list) ? attributes.effect_list : [];
  return {
    dimmable:
      modes.size === 0 ||
      [...modes].some((mode) => mode !== 'onoff'),
    colour: [...modes].some((mode) => COLOUR_MODES.has(mode)) || Array.isArray(attributes.hs_color),
    temperature:
      [...modes].some((mode) => TEMP_MODES.has(mode)) ||
      Number.isFinite(attributes.color_temp_kelvin),
    effects,
  };
}

export function kelvinToCss(kelvin) {
  // A coarse blackbody approximation. Exactness does not matter — this is a
  // swatch you pick by eye, and the bulb's own rendering will differ anyway.
  const warmth = (kelvin - MIN_KELVIN) / (MAX_KELVIN - MIN_KELVIN);
  const r = 255;
  const g = Math.round(150 + warmth * 90);
  const b = Math.round(60 + warmth * 195);
  return `rgb(${r} ${g} ${b})`;
}

/** Where a point on the wheel sits, as hue and saturation. */
export function wheelToHs(dx, dy, radius) {
  const distance = Math.min(1, Math.hypot(dx, dy) / (radius || 1));
  let degrees = (Math.atan2(dy, dx) * 180) / Math.PI;
  if (degrees < 0) degrees += 360;
  return [degrees, Math.round(distance * 100)];
}

function brightnessPercent(state) {
  if (!isActive(state)) return 0;
  const brightness = state?.attributes?.brightness;
  return Number.isFinite(brightness) ? Math.round((brightness / 255) * 100) : 100;
}

function colourWheel({ hs, onPick }) {
  const dot = el('div', { class: 'hd-wheel__dot' });
  const root = el('div', {
    class: 'hd-wheel',
    attrs: { role: 'application', 'aria-label': 'Colour' },
    children: [dot],
  });

  function place([hue, saturation]) {
    const radians = (hue * Math.PI) / 180;
    const distance = Math.min(100, saturation) / 100;
    dot.style.left = `${50 + Math.cos(radians) * distance * 50}%`;
    dot.style.top = `${50 + Math.sin(radians) * distance * 50}%`;
    dot.style.background = `hsl(${hue} ${saturation}% 55%)`;
  }

  let dragging = false;
  const pick = (event) => {
    const box = root.getBoundingClientRect();
    const next = wheelToHs(
      event.clientX - (box.left + box.width / 2),
      event.clientY - (box.top + box.height / 2),
      box.width / 2,
    );
    place(next);
    onPick(next);
  };

  root.addEventListener('pointerdown', (event) => {
    event.preventDefault();
    dragging = true;
    root.setPointerCapture?.(event.pointerId);
    pick(event);
  });
  root.addEventListener('pointermove', (event) => {
    if (dragging) pick(event);
  });
  const end = () => {
    dragging = false;
  };
  root.addEventListener('pointerup', end);
  root.addEventListener('pointercancel', end);

  place(hs ?? [35, 60]);
  return { root, place };
}

export function openLightDetail(entityId, ctx, { origin = null } = {}) {
  const state = ctx.states?.[entityId] ?? null;
  const name = friendlyName(state, {}, entityId);
  const caps = capabilitiesOf(state);
  const attributes = state?.attributes ?? {};
  // The freshest state map we have seen. `ctx.states` can be *replaced* on a
  // full snapshot, so a handle captured at open goes stale; the update
  // contract hands us the current map on every batch.
  let liveStates = ctx.states ?? {};
  const liveState = () => liveStates?.[entityId] ?? state;

  const call = (service, data = {}, ids = entityId) =>
    ctx
      .callService('light', service, { target: { entity_id: ids }, serviceData: data })
      .catch((error) => ctx.notify?.(error?.message ?? 'Could not set the light', 'error'));

  const ring = createRing({
    value: brightnessPercent(state),
    hue: 'var(--tile-hue, var(--hd-accent))',
    label: `${name} brightness`,
    caption: isUnavailable(state) ? 'Unavailable' : isActive(state) ? 'On' : 'Off',
    onCommit: (percent) =>
      percent <= 0
        ? call('turn_off')
        // The freshest state we have, not the one captured at open: the whole
        // point is to keep whatever effect is running *now* (core/effects.js).
        // A light group dims its lit members only.
        : call('turn_on', brightnessData(liveState(), Math.round((percent / 100) * 255)), dimTarget(entityId, liveStates)),
  });

  const toggle = el('button', {
    class: 'hd-detail__ringtap',
    attrs: { type: 'button', 'aria-label': isActive(state) ? `Turn ${isolate(name)} off` : `Turn ${isolate(name)} on` },
    // The freshest state, not the one captured at open: a light turned on from
    // another panel means this tap must turn it off.
    on: { click: () => call(isActive(liveState()) ? 'turn_off' : 'turn_on') },
  });

  // --- panes ---------------------------------------------------------------

  const panes = [];

  /* Colour and effect are mutually exclusive selections (the artifact's
   * swatch_effect_exclusion): picking a colour must also *stop* the running
   * effect — in the same service call, so device and UI agree — and the
   * effects grid must fall back to its "None" chip rather than keep claiming
   * Bermuda is running over the colour you just picked. */
  const idle = idleEffect(caps.effects);
  /** Extra service data that rides every colour pick: the effect turned off. */
  const effectOff = () => (caps.effects.length ? { effect: idle } : {});
  /** Reflect a pick in the effects grid: the named chip on, everything else off. */
  let markEffect = () => {};

  let temp = null;
  if (caps.temperature) {
    temp = createSlider({
      value: attributes.color_temp_kelvin ?? 2700,
      min: MIN_KELVIN,
      max: MAX_KELVIN,
      label: 'Colour temperature',
      onCommit: (kelvin) => call('turn_on', { color_temp_kelvin: Math.round(kelvin) }),
    });
    temp.root.classList.add('hd-temp');
    panes.push({
      id: 'white',
      label: 'White',
      node: detailSection('Colour temperature', [temp.root]),
    });
  }

  if (caps.colour) {
    const wheel = colourWheel({
      hs: attributes.hs_color,
      onPick: ([hue, saturation]) => {
        // A colour pick is also an effect stop — one call, so the device and
        // the chips cannot disagree about what is running.
        call('turn_on', { hs_color: [hue, saturation], ...effectOff() });
        markEffect(null);
      },
    });
    panes.push({ id: 'colour', label: 'Colour', node: detailSection('', [wheel.root]) });
  }

  if (caps.effects.length) {
    const running = activeEffect(state);
    // "None" leads the list (the artifact's Level 2: "None, Bermuda, Sunrise,
    // Candle") — before it existed this screen could start an effect but never
    // stop one. It speaks the light's own idle spelling on the wire, and the
    // firmware's idle entries ("Solid", "Off") fold into it rather than
    // appearing twice.
    const names = [null, ...caps.effects.filter((effect) => !isIdleEffect(effect))];
    const buttons = names.map((effect) =>
      el('button', {
        class: [
          'hd-fx',
          effect === null ? 'hd-fx--none' : null,
          (effect === null ? running === null : effect === running) ? 'is-on' : null,
        ],
        attrs: { type: 'button' },
        text: effect ?? 'None',
        on: {
          click: () => {
            markEffect(effect);
            call('turn_on', { effect: effect ?? idle });
          },
        },
      }),
    );
    markEffect = (name) => {
      for (const [index, button] of buttons.entries()) {
        button.classList.toggle('is-on', names[index] === name);
      }
    };
    // All of them, not a slice. A WLED strip advertises 251, and showing the
    // first two dozen under a heading that says 251 is a cap the user cannot
    // see and cannot get past. The grid scrolls; 251 buttons is a list, which
    // is a thing browsers are good at.
    const grid = el('div', { class: 'hd-fxs', children: buttons });

    // A filter, once the list stops being a list you can read. Twenty is about
    // where scanning stops working and a WLED strip advertises 251 — at which
    // point "scroll until you spot Candle" is not a design, it is an apology.
    const children = [grid];
    if (caps.effects.length > 20) {
      const filter = el('input', {
        class: 'hd-fxfilter hd-input',
        // `type=search` is in the on-screen keyboard's own list of fields it
        // opens for, so tapping this on a wall brings up a keyboard without
        // anything here asking for one.
        attrs: { type: 'search', placeholder: `Search ${caps.effects.length} effects`,
                 'aria-label': 'Search effects', autocomplete: 'off' },
        on: {
          input: (event) => {
            const needle = event.target.value.trim().toLowerCase();
            for (const button of grid.children) {
              button.hidden = Boolean(needle) && !button.textContent.toLowerCase().includes(needle);
            }
          },
        },
      });
      children.unshift(filter);
    }

    panes.push({
      id: 'effects',
      label: 'Effects',
      node: detailSection(`${caps.effects.length} effects`, children),
    });
  }

  // Swatches lead the column, above whichever pane is showing, because they
  // are the fastest route to a colour and nobody should have to pick a tab to
  // reach them — and because the panes share one stacked footprint (below),
  // a constant row first keeps the short White pane from floating over the
  // empty height the effects grid reserves.
  const swatches = el('div', {
    class: 'hd-swatches',
    children: SWATCHES.filter((swatch) => (swatch.kelvin ? caps.temperature : caps.colour)).map(
      (swatch) =>
        el('button', {
          class: 'hd-swatch',
          attrs: { type: 'button', 'aria-label': swatch.label, title: swatch.label },
          on: {
            click: () => {
              // The exclusion rule again: a saved colour stops the effect in
              // the same call, and the grid falls back to None.
              call('turn_on', {
                ...(swatch.kelvin ? { color_temp_kelvin: swatch.kelvin } : { hs_color: swatch.hs }),
                ...effectOff(),
              });
              markEffect(null);
            },
          },
        }),
    ),
  });
  for (const [index, swatch] of SWATCHES.filter((s) => (s.kelvin ? caps.temperature : caps.colour)).entries()) {
    const node = swatches.children[index];
    if (node) {
      node.style.background = swatch.kelvin
        ? kelvinToCss(swatch.kelvin)
        : `hsl(${swatch.hs[0]} ${swatch.hs[1]}% 60%)`;
    }
  }

  const paneHost = el('div', { class: 'hd-detail__pane' });
  const tabs = el('div', { class: 'hd-tabs2', attrs: { role: 'tablist' } });

  // Every pane is built once and stays mounted; a tab switch changes which one
  // is visible, never which ones exist. `replaceChildren(panes[index].node)`
  // tore the current pane out and mounted the next — remounting the effects
  // grid (up to 251 buttons) on every visit, and jumping the pane's height as a
  // 60px White slider gave way to it, which reflowed and recentred the whole
  // dialog under the finger (the "jumps + flash on tab change"). Stacked in one
  // grid cell, the host stays as tall as its tallest pane: an inactive pane is
  // hidden with `visibility` — not `display`, which would drop it from layout
  // and let the height collapse — so it keeps its footprint and holds the
  // height steady while the tab you picked shows on top.
  paneHost.style.display = 'grid';
  for (const pane of panes) {
    pane.node.style.gridArea = '1 / 1';
    paneHost.append(pane.node);
  }

  function show(index) {
    for (const [i, pane] of panes.entries()) {
      const on = i === index;
      pane.node.style.visibility = on ? '' : 'hidden';
      pane.node.setAttribute('aria-hidden', on ? 'false' : 'true');
    }
    for (const [at, button] of [...tabs.children].entries()) {
      button.classList.toggle('is-on', at === index);
      button.setAttribute('aria-selected', at === index ? 'true' : 'false');
    }
  }

  panes.forEach((pane, index) => {
    tabs.append(
      el('button', {
        class: 'hd-tabs2__tab',
        attrs: { type: 'button', role: 'tab' },
        text: pane.label,
        on: { click: () => show(index) },
      }),
    );
  });

  const side = el('div', {
    class: 'hd-detail__section',
    children: [
      swatches.children.length ? detailSection('Saved', [swatches]) : null,
      paneHost,
    ],
  });

  const body = el('div', {
    class: 'hd-detail__split',
    children: [el('div', { class: 'hd-detail__dial', children: [ring.root, toggle] }), side],
  });

  if (panes.length) show(0);

  const screen = openDetail({
    title: name,
    // What it *is*, not what it is doing — the dial already says that.
    subtitle: caps.effects.length ? `${caps.effects.length} effects` : '',
    body,
    actions: panes.length > 1 ? [tabs] : [],
    origin,
    /* The update contract: the dial, its caption, the temperature slider and
     * the effect chips repaint from each state batch that names this light. The
     * ring and slider refuse their own setValue while a finger is down — the
     * finger outranks the house — and the capability set stays as opened: what a
     * bulb can do does not change mid-session, only what it is doing. */
    update: (states, changed) => {
      liveStates = states ?? liveStates;
      // The generic detail's guard (entity.js): a state batch names which
      // entities moved, and a dialog subscribed to every light in the house
      // must not repaint its ring, caption, temperature slider and every effect
      // chip because an unrelated sensor ticked — the whole-body repaint on
      // ~100 entities a second was the lag and the flash. An empty `changed` is
      // a full snapshot, which does repaint.
      if (changed.length && !changed.includes(entityId)) return;
      const current = liveState();
      ring.setValue(brightnessPercent(current));
      ring.setCaption(
        isUnavailable(current) ? 'Unavailable' : isActive(current) ? 'On' : 'Off',
      );
      toggle.setAttribute(
        'aria-label',
        isActive(current) ? `Turn ${isolate(name)} off` : `Turn ${isolate(name)} on`,
      );
      temp?.setValue(current?.attributes?.color_temp_kelvin);
      // The chips follow the device: an effect started from anywhere lights
      // its chip, and a stopped one falls back to None.
      if (caps.effects.length) markEffect(activeEffect(current));
    },
  });
  screen.root.dataset.domain = 'light';
  return screen;
}
