/**
 * Domain controls — FR-W-4 ("with domain controls"), the body of the generic
 * entity detail screen and shared with the Tier-1 widgets so a light behaves
 * identically in both places.
 *
 * These lived under `more-info/` and were imported only by the v1 modal —
 * domain-correct controls for sixteen domains, stranded on the surface being
 * retired. They are the ready-made body for `detail/entity.js`, which is why
 * they moved here rather than dying with the dialog.
 *
 * Each builder returns a fragment of controls appropriate to the domain, or
 * falls through to a plain toggle. The fall-through matters: it is the same
 * promise FR-W-3 makes for rendering, applied to controlling. A domain we have
 * never heard of still gets an on/off in its dialog.
 */

import { isReportOnly } from '../core/actions.js';
import { NAME, el, icon as iconEl } from '../core/dom.js';
import { brightnessToPercent, isActive, isUnavailable, percentToBrightness } from '../core/format.js';
import { ICONS } from '../core/icons.js';
import { playerPhase } from '../core/playing.js';
import { rangeOf, rangeServiceData, stepRange } from '../core/setpoints.js';
import { createSlider } from '../core/slider.js';
import { tweenNumber } from '../core/tween.js';
import { REPEAT_DELAY_MS, REPEAT_INTERVAL_MS } from '../widgets/tier1.js';

/* Domains that report and cannot be commanded, beyond the two the tiles'
 * `isReportOnly` names: the weather sheet offered "Turn on / Turn off" on a
 * forecast (the fall-through's `homeassistant.turn_on` accepts any target and
 * does nothing here), and a person, a tracker, the sun and a zone are the
 * same — a state with no service behind it. Their sheets carry the figure,
 * history and logbook, and no button that lies. */
const REPORTING_DOMAINS = new Set([
  'weather', 'person', 'device_tracker', 'sun', 'zone', 'event', 'calendar', 'image',
]);

export function renderDomainControls(entityId, state, ctx) {
  const domain = entityId.includes('.') ? entityId.split('.')[0] : '';
  const call = (service, data = {}, serviceDomain = domain) =>
    ctx.callService(serviceDomain, service, {
      target: { entity_id: entityId },
      serviceData: data,
    });

  if (isUnavailable(state)) {
    return el('div', {
      class: 'hd-controls hd-controls--unavailable',
      children: [
        el('p', { class: 'hd-detail__empty', text: 'Entity is unavailable' }),
      ],
    });
  }

  // A read-only entity has no service to call, so its detail must offer no
  // control — USER-REPORTED against the front door: "you shouldnt click a
  // front door open/close that makes no sense it should just status report".
  // The `builders` map has no binary_sensor/sensor entry, so without this the
  // fall-through below dressed a contact sensor with a `homeassistant.turn_on`
  // / `turn_off` pair that fires into the void. The same `isReportOnly`
  // predicate the tiles and the glance strip already obey (core/actions.js)
  // gates it here too; history, logbook and attributes still render below.
  if (isReportOnly(entityId) || REPORTING_DOMAINS.has(domain)) {
    return el('div', { class: 'hd-controls hd-controls--readonly' });
  }

  const builders = {
    light: buildLight,
    switch: buildToggle,
    input_boolean: buildToggle,
    fan: buildFan,
    cover: buildCover,
    climate: buildClimate,
    media_player: buildMedia,
    lock: buildLock,
    button: buildPress,
    input_button: buildPress,
    scene: buildActivate,
    script: buildActivate,
    vacuum: buildVacuum,
    valve: buildValve,
    alarm_control_panel: buildAlarm,
    // `siren.turn_on` / `siren.turn_off` are real HA services, so the plain
    // toggle pair is correct here — listed so it never falls through to the
    // homeassistant.* routing and loses its state reflection.
    siren: buildToggle,
  };

  // A domain we have never heard of still gets on/off — but routed through
  // the `homeassistant` domain's own turn_on/turn_off (which accept any
  // entity target), never `<domain>.turn_on`. That guess is how the valve and
  // alarm dialogs used to call services that do not exist and error on tap.
  const builder = builders[domain] ?? buildFallback;
  return el('div', { class: 'hd-controls', children: builder(state, call, ctx) });
}

// --- primitives ------------------------------------------------------------

/* How long a settled call keeps its answer on the button. A beat — long
 * enough to be seen as the consequence of the press, short enough that the
 * next press starts clean. The state repaint that usually follows a call
 * rebuilds the controls anyway; this is for the calls that change nothing
 * visible (a scene, a script) and the ones that fail. */
const RESULT_HOLD_MS = 1400;

/**
 * The loading / error / success states on a service button. `aria-busy`
 * while the call is in flight (the stylesheet dims it and shows progress),
 * then `data-result` for a beat. A handler that returns nothing thenable
 * leaves the button alone.
 */
function settle(node, result) {
  if (!result || typeof result.then !== 'function') return;
  node.setAttribute('aria-busy', 'true');
  let hold = null;
  const mark = (outcome) => {
    node.removeAttribute('aria-busy');
    node.dataset.result = outcome;
    clearTimeout(hold);
    hold = setTimeout(() => delete node.dataset.result, RESULT_HOLD_MS);
  };
  result.then(() => mark('success'), () => mark('error'));
}

function button(label, onClick, { iconPath = null, variant = 'ghost' } = {}) {
  const node = el('button', {
    class: ['hd-btn', `hd-btn--${variant}`],
    attrs: { type: 'button', 'aria-label': label },
    children: [
      iconPath ? iconEl(iconPath, { size: 22 }) : null,
      el('span', { text: label }),
    ],
  });
  node.addEventListener('click', (event) => settle(node, onClick(event)));
  return node;
}

function row(children, variant = null) {
  return el('div', {
    class: ['hd-controls__row', variant ? `hd-controls__row--${variant}` : null],
    children,
  });
}

/**
 * A stepper button that repeats while held — the thermostat tile's own
 * timing (widgets/tier1.js `repeatButton`): press steps once, holding past
 * the delay repeats about three times a second, and *release* commits, so a
 * six-degree hold is one service call. Keyboard activation (a click with no
 * pointer before it, `detail` 0) steps and commits at once.
 *
 * Its own small implementation rather than the tile's: that one is an icon
 * button sized for a card; this is the sheet's `.pri` — a 78px glyph button
 * you reach for from across the room.
 */
function stepButton(glyph, label, { onStep, onCommit }) {
  const button = el('button', {
    class: ['hd-btn', 'hd-btn--pri', 'hd-climate__step'],
    attrs: { type: 'button', 'aria-label': label },
    children: [el('span', { attrs: { 'aria-hidden': 'true' }, text: glyph })],
  });
  let delayTimer = null;
  let repeatTimer = null;
  let engaged = false;
  const settle = () => {
    if (!engaged) return;
    engaged = false;
    clearTimeout(delayTimer);
    clearInterval(repeatTimer);
    delayTimer = null;
    repeatTimer = null;
    onCommit();
  };
  button.addEventListener('pointerdown', (event) => {
    if (event.button !== undefined && event.button !== 0) return;
    event.stopPropagation();
    event.preventDefault();
    engaged = true;
    onStep();
    delayTimer = setTimeout(() => {
      repeatTimer = setInterval(onStep, REPEAT_INTERVAL_MS);
    }, REPEAT_DELAY_MS);
  });
  for (const type of ['pointerup', 'pointerleave', 'pointercancel']) {
    button.addEventListener(type, settle);
  }
  button.addEventListener('click', (event) => {
    event.stopPropagation();
    if (event.detail === 0) {
      onStep();
      onCommit();
    }
  });
  return button;
}

function labelled(text, control, value = null) {
  return el('div', {
    class: 'hd-controls__field',
    children: [
      el('div', {
        class: 'hd-controls__labelrow',
        children: [
          el('span', { class: 'hd-controls__label', text }),
          value,
        ],
      }),
      control,
    ],
  });
}

/**
 * A labelled slider that says its number: "Position · 40%", "Speed · 66%",
 * "Colour temperature · 2700 K". The figure follows the finger while it
 * drags (the slider's own `onInput`) and the device between drags; a bar
 * with no figure leaves the level to the eye.
 */
function sliderField(label, { format = (value) => `${Math.round(value)}%`, ...options }) {
  const figure = el('span', {
    class: 'hd-controls__value',
    text: format(Number(options.value) || 0),
  });
  const slider = createSlider({
    ...options,
    label,
    onInput: (value) => {
      figure.textContent = format(value);
      options.onInput?.(value);
    },
  });
  return { slider, field: labelled(label, slider.root, figure) };
}

/**
 * A row of 999px chips for picking one of a short list.
 *
 * These were two native `<select>`s — a hvac mode and a media source — and a
 * native select on a wall panel is a control you cannot aim: it opens an OS
 * popup sized for a mouse, below the touch floor, in the one place the panel
 * has no keyboard to escape with. Chips are the artifact's picker everywhere
 * else (room chips, effect chips, scene chips), each one its own touch target,
 * and the pressed one says which is current without opening anything.
 *
 * @param {string} label accessible name for the group
 * @param {Array<string>} options
 * @param {string} current the option in force, if any
 * @param {(option: string) => void} onPick
 * @param {(option: string) => string} [format] how the option is spelled
 */
function chipPicker(label, options, current, onPick, format = (option) => String(option)) {
  return el('div', {
    class: 'hd-pickchips',
    attrs: { role: 'group', 'aria-label': label },
    children: options.map((option) =>
      el('button', {
        class: ['hd-pickchip', option === current ? 'is-on' : null],
        attrs: {
          type: 'button',
          'aria-pressed': option === current ? 'true' : 'false',
          'data-option': String(option),
          // An option can be a name the house gave it (a source, a preset).
          ...NAME,
        },
        text: format(option),
        on: { click: () => onPick(option) },
      }),
    ),
  });
}

// --- per-domain ------------------------------------------------------------

function buildToggle(state, call) {
  const on = state?.state === 'on';
  // Icon-first like buildCover/buildLock in this file: the glyph carries the
  // state before the word does, and primary marks the action you would take.
  return [
    row([
      button('Turn on', () => call('turn_on'), {
        iconPath: ICONS.power,
        variant: on ? 'ghost' : 'primary',
      }),
      button('Turn off', () => call('turn_off'), {
        iconPath: ICONS.powerStandby,
        variant: on ? 'primary' : 'ghost',
      }),
    ]),
  ];
}

/**
 * The fall-through for a domain with no builder of its own.
 *
 * Same two buttons, but the services belong to the `homeassistant` domain —
 * `homeassistant.turn_on` / `homeassistant.turn_off` are HA's generic
 * services and accept any entity target (core/actions.js routes its generic
 * toggle the same way). Guessing `<domain>.turn_on` is how the dialog used to
 * call nonexistent services for vacuum/valve/alarm and error on tap.
 */
function buildFallback(state, call) {
  const active = isActive(state);
  return [
    row([
      button('Turn on', () => call('turn_on', {}, 'homeassistant'), {
        iconPath: ICONS.power,
        variant: active ? 'ghost' : 'primary',
      }),
      button('Turn off', () => call('turn_off', {}, 'homeassistant'), {
        iconPath: ICONS.powerStandby,
        variant: active ? 'primary' : 'ghost',
      }),
    ]),
  ];
}

// Every colour mode except these carries a brightness channel. Listing the
// exclusions rather than the inclusions means a mode HA adds later is assumed
// dimmable, which is the safer default: a slider that turns out to do nothing
// is a smaller problem than a dimmable light with no way to dim it.
const NON_DIMMABLE_MODES = new Set(['onoff', 'unknown']);

function supportsBrightness(state) {
  const modes = state?.attributes?.supported_color_modes;
  if (!Array.isArray(modes) || modes.length === 0) {
    // No declaration: fall back to whether it is actually reporting a level.
    return state?.attributes?.brightness !== undefined;
  }
  return modes.some((mode) => !NON_DIMMABLE_MODES.has(mode));
}

function buildLight(state, call) {
  const on = state?.state === 'on';
  const controls = [...buildToggle(state, call)];

  const brightness = state?.attributes?.brightness;
  // A dimmer on a light that cannot dim is a control that lies: HA rejects the
  // `brightness` field for an onoff-only light, so the slider moves and
  // nothing happens.
  if (supportsBrightness(state) && (on || brightness !== undefined)) {
    controls.push(sliderField('Brightness', {
      value: brightnessToPercent(brightness ?? 0),
      min: 1,
      max: 100,
      onCommit: (percent) => call('turn_on', { brightness: percentToBrightness(percent) }),
    }).field);
  }

  // Colour temperature, when the light supports it. Kelvin rather than mireds:
  // HA's modern API is `color_temp_kelvin` and it is the human-legible unit.
  const modes = state?.attributes?.supported_color_modes ?? [];
  if (modes.includes('color_temp')) {
    const minK = state?.attributes?.min_color_temp_kelvin ?? 2000;
    const maxK = state?.attributes?.max_color_temp_kelvin ?? 6500;
    const { slider, field } = sliderField('Colour temperature', {
      value: state?.attributes?.color_temp_kelvin ?? minK,
      min: minK,
      max: maxK,
      step: 50,
      format: (kelvin) => `${Math.round(kelvin)} K`,
      onCommit: (kelvin) => call('turn_on', { color_temp_kelvin: kelvin }),
    });
    slider.root.classList.add('hd-slider--temp');
    controls.push(field);
  }

  return controls;
}

function buildFan(state, call) {
  const controls = [...buildToggle(state, call)];
  if (state?.attributes?.percentage !== undefined) {
    controls.push(sliderField('Speed', {
      value: state.attributes.percentage ?? 0,
      onCommit: (percentage) => call('set_percentage', { percentage }),
    }).field);
  }
  return controls;
}

function buildCover(state, call) {
  const controls = [
    row([
      button('Open', () => call('open_cover'), { iconPath: ICONS.chevronUp }),
      button('Stop', () => call('stop_cover'), { iconPath: ICONS.stop }),
      button('Close', () => call('close_cover'), { iconPath: ICONS.chevronDown }),
    ]),
  ];

  if (state?.attributes?.current_position !== undefined) {
    controls.push(sliderField('Position', {
      value: state.attributes.current_position ?? 0,
      onCommit: (position) => call('set_cover_position', { position }),
    }).field);
  }
  return controls;
}

/**
 * A heat/cool unit (Ecobee's Auto): two set points, heat-to and cool-to, each
 * with its own steps; one `set_temperature` carries both, as Home Assistant
 * requires.
 */
function buildRangeClimate(state, call, range) {
  const attributes = state?.attributes ?? {};
  const step = attributes.target_temp_step ?? 0.5;
  let pending = null;
  const readouts = {};
  const send = () => {
    if (pending === null) return;
    call('set_temperature', rangeServiceData(pending));
    pending = null;
  };
  const side = (key, name) => {
    readouts[key] = el('span', { class: 'hd-climate__target', text: String(range[key]) });
    const bump = (delta) => {
      pending = stepRange(pending ?? range, key, delta, step, attributes);
      for (const [k, node] of Object.entries(readouts)) {
        tweenNumber(node, pending[k], { range: 12, format: (v) => String(Math.round(v * 10) / 10) });
      }
    };
    return el('div', {
      class: 'hd-climate',
      children: [
        stepButton('−', `${name} lower`, { onStep: () => bump(-1), onCommit: send }),
        el('div', {
          class: 'hd-climate__readout',
          children: [readouts[key], el('span', { class: 'hd-climate__caption', text: name })],
        }),
        stepButton('+', `${name} higher`, { onStep: () => bump(1), onCommit: send }),
      ],
    });
  };
  return [side('low', 'Heat to'), side('high', 'Cool to')];
}

function buildClimate(state, call) {
  const range = rangeOf(state?.attributes ?? {});
  if (range) return [...buildRangeClimate(state, call, range), ...climateExtras(state, call)];
  const target = state?.attributes?.temperature;
  const step = state?.attributes?.target_temp_step ?? 0.5;

  const readout = el('span', {
    class: 'hd-climate__target',
    text: target !== undefined ? String(target) : '—',
  });

  // Local echo so held steps accumulate instead of each fighting the last
  // state off the socket; one commit per gesture, however far it travelled.
  // Bounded by the entity's own range — a held button must not show, then
  // send, a setpoint the unit refuses.
  const minTemp = Number(state?.attributes?.min_temp);
  const maxTemp = Number(state?.attributes?.max_temp);
  let pending = null;
  const bump = (delta) => {
    let next = Math.round(((pending ?? target ?? 20) + delta) * 10) / 10;
    if (Number.isFinite(maxTemp)) next = Math.min(next, maxTemp);
    if (Number.isFinite(minTemp)) next = Math.max(next, minTemp);
    pending = next;
    // The same travel as the thermostat tile's setpoint (tier1.js): the number
    // moves so a half-degree nudge is visibly a *change*, not a blink. Range
    // matches the tile's — a mode change of twenty degrees is an arrival.
    tweenNumber(readout, next, {
      range: 12,
      format: (value) => String(Math.round(value * 10) / 10),
    });
  };
  const commit = () => {
    if (pending === null) return;
    call('set_temperature', { temperature: pending });
    pending = null;
  };

  const controls = [
    el('div', {
      class: 'hd-climate',
      children: [
        stepButton('−', 'Cooler', { onStep: () => bump(-step), onCommit: commit }),
        el('div', {
          class: 'hd-climate__readout',
          children: [
            readout,
            el('span', { class: 'hd-climate__caption', text: 'target' }),
          ],
        }),
        stepButton('+', 'Warmer', { onStep: () => bump(step), onCommit: commit }),
      ],
    }),
  ];

  return [...controls, ...climateExtras(state, call)];
}

/** The room's reading and the mode picker, under either kind of set point. */
function climateExtras(state, call) {
  const controls = [];
  const current = state?.attributes?.current_temperature;
  if (current !== undefined) {
    controls.push(
      el('p', { class: 'hd-controls__hint', text: `Currently ${current}°` }),
    );
  }

  const modes = state?.attributes?.hvac_modes ?? [];
  if (modes.length) {
    controls.push(
      labelled(
        'Mode',
        chipPicker(
          'HVAC mode',
          modes,
          state?.state,
          (mode) => call('set_hvac_mode', { hvac_mode: mode }),
          (mode) => String(mode).replace(/_/g, ' '),
        ),
      ),
    );
  }
  return controls;
}

function buildMedia(state, call) {
  const playing = playerPhase(state) === 'playing';
  const controls = [
    row([
      button('Previous', () => call('media_previous_track'), { iconPath: ICONS.previous }),
      button(playing ? 'Pause' : 'Play', () => call('media_play_pause'), {
        iconPath: playing ? ICONS.pause : ICONS.play,
        variant: 'primary',
      }),
      button('Next', () => call('media_next_track'), { iconPath: ICONS.next }),
    ]),
  ];

  const volume = state?.attributes?.volume_level;
  if (volume !== undefined) {
    controls.push(sliderField('Volume', {
      value: Math.round(volume * 100),
      onCommit: (percent) => call('volume_set', { volume_level: percent / 100 }),
    }).field);
  }

  const sources = state?.attributes?.source_list ?? [];
  if (sources.length) {
    controls.push(
      labelled(
        'Source',
        chipPicker('Source', sources, state?.attributes?.source, (source) =>
          call('select_source', { source }),
        ),
      ),
    );
  }
  return controls;
}

function buildLock(state, call) {
  const locked = state?.state === 'locked';
  // The lock's one control is a big two-way toggle — the `.pri` row, 78px
  // tall, because locking the door is the sheet's whole reason to exist.
  return [
    row([
      button('Lock', () => call('lock'), {
        iconPath: ICONS.lock,
        variant: locked ? 'primary' : 'ghost',
      }),
      // Unlocking is a sensitive action; the confirm/PIN wrapper lives on the
      // widget's action config (FR-SEC-5), which is where the dashboard author
      // opts into it.
      button('Unlock', () => call('unlock'), {
        iconPath: ICONS.lockOpen,
        variant: locked ? 'ghost' : 'primary',
      }),
    ], 'pri'),
  ];
}

/**
 * Vacuum — HA's own service names: `vacuum.start`, `vacuum.pause`,
 * `vacuum.return_to_base`. The generic toggle it used to fall through to
 * compared `state === 'on'` (never true for cleaning/docked/returning), so
 * neither button ever reflected the state.
 */
function buildVacuum(state, call) {
  const status = state?.state;
  return [
    row([
      button('Start', () => call('start'), {
        iconPath: ICONS.play,
        variant: status === 'cleaning' || status === 'returning' ? 'ghost' : 'primary',
      }),
      button('Pause', () => call('pause'), {
        iconPath: ICONS.pause,
        variant: status === 'cleaning' ? 'primary' : 'ghost',
      }),
      button('Dock', () => call('return_to_base'), {
        iconPath: ICONS.home,
        variant: status === 'returning' ? 'primary' : 'ghost',
      }),
    ]),
  ];
}

/**
 * Valve — `valve.open_valve` / `valve.close_valve` /
 * `valve.set_valve_position`, mirroring the cover's *_cover spellings.
 * `valve.turn_on` does not exist, which is what the fall-through used to call.
 */
function buildValve(state, call) {
  const status = state?.state;
  const controls = [
    row([
      button('Open', () => call('open_valve'), {
        iconPath: ICONS.chevronUp,
        variant: status === 'open' || status === 'opening' ? 'primary' : 'ghost',
      }),
      button('Close', () => call('close_valve'), {
        iconPath: ICONS.chevronDown,
        variant: status === 'closed' || status === 'closing' ? 'primary' : 'ghost',
      }),
    ]),
  ];

  if (state?.attributes?.current_position !== undefined) {
    controls.push(sliderField('Position', {
      value: state.attributes.current_position ?? 0,
      onCommit: (position) => call('set_valve_position', { position }),
    }).field);
  }
  return controls;
}

/**
 * Alarm — `alarm_control_panel.alarm_arm_home` / `alarm_arm_away` /
 * `alarm_disarm`, HA's own spellings (the `alarm_` prefix is part of the
 * service name). A panel with `code_arm_required` will reject a codeless
 * call and the dialog surfaces HA's error — the same behaviour Lovelace's
 * more-info has without a code prompt.
 *
 * State names: `armed_home`, `armed_away`, `armed_night`, `triggered`,
 * `disarmed` — the armed variants each light their own button.
 */
function buildAlarm(state, call) {
  const status = state?.state ?? '';
  const armed = status.startsWith('armed') || status === 'triggered';
  return [
    row([
      button('Arm home', () => call('alarm_arm_home'), {
        iconPath: ICONS.shieldHome,
        variant: status === 'armed_home' ? 'primary' : 'ghost',
      }),
      button('Arm away', () => call('alarm_arm_away'), {
        iconPath: ICONS.lock,
        variant: status === 'armed_away' ? 'primary' : 'ghost',
      }),
      button('Disarm', () => call('alarm_disarm'), {
        iconPath: ICONS.lockOpen,
        variant: armed ? 'ghost' : 'primary',
      }),
    ]),
  ];
}

function buildPress(state, call) {
  return [row([button('Press', () => call('press'), { variant: 'primary' })])];
}

function buildActivate(state, call) {
  return [row([button('Activate', () => call('turn_on'), { variant: 'primary' })])];
}
