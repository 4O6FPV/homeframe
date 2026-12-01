import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { readRuntimeCss } from '../../tools/runtime-css.mjs';
import { autoListWidget, datetimeWidget, fanFaceValue, fanSpeedModel, fanStepCall, fanWidget, mapWidget, numberWidget, openTimerSheet, selectWidget, timerValueText, timerWidget, todoCountText, todoWidget } from './tier2.js';
import { closeControlSheet } from '../core/sheet.js';
import { setResting } from '../core/rest.js';

/** The built sheet with its comments out, for the rules a widget declares
 *  at a rung instead of discovering with a ladder step. */
const bareCss = readRuntimeCss().replace(/\/\*[\s\S]*?\*\//g, '');

// --- the todo tile's compact face (v2 tile grammar) --------------------------

describe('the todo tile compact face', () => {
  afterEach(() => closeControlSheet());
  const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

  const todoCtx = (over = {}) => {
    const entity = {
      entity_id: 'todo.shopping',
      state: over.count ?? '3',
      attributes: { friendly_name: 'Shopping list' },
    };
    return {
      config: { entity_id: 'todo.shopping', ...over.config },
      state: entity,
      states: { 'todo.shopping': entity },
      actions: {},
      mode: 'runtime',
      callService: vi.fn().mockResolvedValue({}),
      notify: vi.fn(),
      api: {
        getTodoItems: vi.fn(() => Promise.resolve([
          { summary: 'Milk', status: 'needs_action' },
          { summary: 'Eggs', status: 'needs_action' },
          { summary: 'Bread', status: 'completed' },
        ])),
        addTodoItem: vi.fn(() => Promise.resolve()),
        updateTodoItem: vi.fn(() => Promise.resolve()),
      },
      widgetId: 'w-todo',
    };
  };

  it('faces the board as icon + name + count, and nothing else', async () => {
    const root = todoWidget.render(todoCtx());
    await flush();
    // The artifact's tile grammar: the count is the state line, the list is
    // the depth. A cropped embedded list must be impossible — no list, no
    // item, no add form may exist on the board face, loaded or not.
    expect(root.querySelector('.hd-tile__value').textContent).toBe('3 items');
    expect(root.querySelector('.hd-todo__list')).toBeNull();
    expect(root.querySelector('.hd-todo__item')).toBeNull();
    expect(root.querySelector('.hd-todo__add')).toBeNull();
    expect(root.querySelector('input')).toBeNull();
    // And no fetch just to paint a count the entity state already carries.
    expect(todoCtx().api.getTodoItems).not.toHaveBeenCalled();
  });

  it('counts in words at the edges', () => {
    expect(todoCountText({ state: '0' })).toBe('All done');
    expect(todoCountText({ state: '1' })).toBe('1 item');
    expect(todoCountText({ state: '7' })).toBe('7 items');
    expect(todoCountText({ state: 'unknown' })).toBe('List');
    expect(todoCountText(null)).toBe('List');
  });

  it('opens the list in the sheet, where it scrolls', async () => {
    const ctx = todoCtx();
    const root = todoWidget.render(ctx);
    root._openList();
    await flush();

    const sheet = document.querySelector('.hd-sheet');
    expect(sheet).not.toBeNull();
    expect(ctx.api.getTodoItems).toHaveBeenCalledWith('todo.shopping');
    const items = [...sheet.querySelectorAll('.hd-todo__item .hd-todo__summary')]
      .map((node) => node.textContent);
    expect(items).toEqual(['Milk', 'Eggs', 'Bread']);
    // The add form lives here too, at the sheet's foot.
    expect(sheet.querySelector('.hd-todo__add')).not.toBeNull();
  });

  it('adds optimistically from the sheet and reconciles', async () => {
    const ctx = todoCtx();
    const root = todoWidget.render(ctx);
    root._openList();
    await flush();

    const sheet = document.querySelector('.hd-sheet');
    const input = sheet.querySelector('.hd-todo__input');
    input.value = 'Butter';
    sheet.querySelector('.hd-todo__add')
      .dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
    // Optimistic: painted before the API answers.
    expect([...sheet.querySelectorAll('.hd-todo__summary')].map((n) => n.textContent))
      .toContain('Butter');
    await flush();
    expect(ctx.api.addTodoItem).toHaveBeenCalledWith('todo.shopping', 'Butter');
  });

  it('routes tap and hold to the sheet, never toggle-into-the-void', () => {
    const ctx = todoCtx();
    // The server's null-filled action shape must not erase the defaults.
    ctx.actions = { tap: null, hold: null, double_tap: null };
    const root = todoWidget.render(ctx);
    expect(root._ctx.actions.tap).toEqual({ action: 'list-sheet' });
    expect(root._ctx.actions.hold).toEqual({ action: 'list-sheet' });
    expect(typeof root._ctx.openListSheet).toBe('function');
  });

  it('hides the add form in the sheet when adding is off', async () => {
    const ctx = todoCtx({ config: { allow_add: false } });
    const root = todoWidget.render(ctx);
    root._openList();
    await flush();
    expect(document.querySelector('.hd-sheet .hd-todo__add').hidden).toBe(true);
  });
});


describe('the fan: compact face, speed in the sheet (#119/#122, v2 grammar)', () => {
  afterEach(() => closeControlSheet());

  const state = {
    state: 'on',
    attributes: { preset_modes: ['1', '2', '3'], preset_mode: '2', percentage: null },
  };
  const ctx = (over = {}) => ({
    config: { entity_id: 'fan.master_bedroom_fan' },
    state: over.state ?? state,
    states: {},
    actions: {},
    callService: over.callService ?? (() => Promise.resolve()),
  });

  it('faces the board as the compact tile: no slider, no chips, no button pair', () => {
    const root = fanWidget.render(ctx());
    expect(root.querySelector('.hd-slider')).toBeNull();
    expect(root.querySelector('.hd-domain__presets')).toBeNull();
    expect(root.querySelector('.hd-domain__buttons')).toBeNull();
    // Tap toggles (the grammar default); hold opens the speed sheet.
    expect(root._ctx.actions.hold).toEqual({ action: 'control-sheet' });
    expect(typeof root._ctx.openControlsSheet).toBe('function');
  });

  it('the sheet shows speed chips instead of the empty slider, current one lit', () => {
    // Six numbered speeds and no percentage: the speed slider rendered as a
    // dead gray bar at zero, which reads as broken rather than as a control.
    const root = fanWidget.render(ctx());
    root._openControls();
    const sheet = document.querySelector('.hd-sheet');
    const chips = [...sheet.querySelectorAll('.hd-domain__presets .hd-btn')];
    expect(chips.map((chip) => chip.textContent)).toEqual(['1', '2', '3']);
    expect(chips[1].classList.contains('hd-btn--primary')).toBe(true);
    expect(sheet.querySelector('.hd-slider')).toBeNull();
  });

  it('tapping a chip in the sheet sets that preset', () => {
    const calls = [];
    const root = fanWidget.render(ctx({
      callService: (domain, service, data) => {
        calls.push([domain, service, data.serviceData]);
        return Promise.resolve();
      },
    }));
    root._openControls();
    [...document.querySelectorAll('.hd-sheet .hd-domain__presets .hd-btn')][2].click();
    expect(calls).toContainEqual(['fan', 'set_preset_mode', { preset_mode: '3' }]);
  });

  it('a fan that reports percentage gets the slider in its sheet, no chips', () => {
    const percentFan = { state: 'on', attributes: { percentage: 66 } };
    const root = fanWidget.render(ctx({ state: percentFan }));
    root._openControls();
    const sheet = document.querySelector('.hd-sheet');
    expect(sheet.querySelector('.hd-slider')).not.toBeNull();
    expect(sheet.querySelector('.hd-domain__presets')).toBeNull();
  });
});

describe('the number tile: compact face, slider in the sheet (v2 grammar)', () => {
  afterEach(() => closeControlSheet());

  const numberCtx = () => {
    const entity = {
      entity_id: 'input_number.target',
      state: '42',
      attributes: { friendly_name: 'Target', min: 0, max: 100, step: 1 },
    };
    return {
      config: { entity_id: 'input_number.target' },
      state: entity,
      states: { 'input_number.target': entity },
      actions: {},
      callService: vi.fn().mockResolvedValue({}),
      notify: vi.fn(),
    };
  };

  it('faces the board with the value in the state line and no slider', () => {
    const root = numberWidget.render(numberCtx());
    expect(root.querySelector('.hd-slider')).toBeNull();
    expect(root.querySelector('.hd-tile__value').textContent).toContain('42');
    expect(root._ctx.actions.tap).toEqual({ action: 'control-sheet' });
    expect(root._ctx.actions.hold).toEqual({ action: 'control-sheet' });
  });

  it('opens the slider in the sheet, committing set_value', () => {
    const ctx = numberCtx();
    const root = numberWidget.render(ctx);
    root._openControls();
    expect(document.querySelector('.hd-sheet .hd-slider')).not.toBeNull();
  });

  it('says why when there is no number, instead of a dash under the name', () => {
    // The value line is this card's control (tap opens the slider); the
    // generic "—" for an entity the house cannot speak for read as a value
    // with nothing in it. Offline is named; never-set is named.
    const ctx = numberCtx();
    const root = numberWidget.render({ ...ctx, state: null, states: {} });
    expect(root.querySelector('.hd-tile__value').textContent).toBe('Unavailable');
    const dead = { ...ctx.state, state: 'unavailable' };
    numberWidget.update(root, { ...ctx, state: dead, states: { 'input_number.target': dead } });
    expect(root.querySelector('.hd-tile__value').textContent).toBe('Unavailable');
    const unset = { ...ctx.state, state: 'unknown' };
    numberWidget.update(root, { ...ctx, state: unset, states: { 'input_number.target': unset } });
    expect(root.querySelector('.hd-tile__value').textContent).toBe('Not set');
    numberWidget.update(root, ctx);
    expect(root.querySelector('.hd-tile__value').textContent).toContain('42');
  });
});

describe('icon-first fan and vacuum buttons (#135)', async () => {
  const { vacuumWidget } = await import('./tier2.js');

  const fanCtx = (value) => ({
    config: { entity_id: 'fan.office' },
    state: { state: value, attributes: { percentage: 40 } },
    states: {},
    actions: {},
    callService: () => Promise.resolve(),
  });
  const vacCtx = (value) => ({
    config: { entity_id: 'vacuum.robo' },
    state: { state: value, attributes: {} },
    states: {},
    actions: {},
    callService: () => Promise.resolve(),
  });

  const buttonsOf = (root) => [...root.querySelectorAll('.hd-domain__buttons .hd-btn')];
  const primaryOf = (root) =>
    buttonsOf(root)
      .filter((b) => b.classList.contains('hd-btn--primary'))
      .map((b) => b.getAttribute('aria-label'));

  it('a running fan is distinguishable from a stopped one on its face', () => {
    // The old text-only On/Off pair rendered identically whether the fan ran
    // or not; the pair is gone (tap toggles, per the tile grammar) and the
    // state now lives on the tile itself.
    const running = fanWidget.render(fanCtx('on'));
    expect(running.classList.contains('is-on')).toBe(true);
    const stopped = fanWidget.render(fanCtx('off'));
    expect(stopped.classList.contains('is-on')).toBe(false);
  });

  it('every vacuum button carries a glyph, and Pause is primary while cleaning', () => {
    const cleaning = vacuumWidget.render(vacCtx('cleaning'));
    expect(buttonsOf(cleaning).every((b) => b.querySelector('svg'))).toBe(true);
    expect(primaryOf(cleaning)).toEqual(['Pause']);
  });

  it('Dock is the job under way while returning', () => {
    const returning = vacuumWidget.render(vacCtx('returning'));
    expect(primaryOf(returning)).toEqual(['Dock']);

    const docked = vacuumWidget.render(vacCtx('docked'));
    expect(primaryOf(docked)).toEqual(['Start']);
  });
});

describe('icon-first press cards (#127)', async () => {
  const { lockWidget } = await import('./tier2.js');
  const { coverWidget } = await import('./tier1.js');
  const { iconForEntity, ICONS } = await import('../core/icons.js');

  const ctxFor = (entity_id, state) => ({
    config: { entity_id },
    state,
    states: {},
    actions: {},
    callService: () => Promise.resolve(),
  });

  it('a lock renders no button row — the card itself is the control', () => {
    const root = lockWidget.render(
      ctxFor('lock.front_door', { state: 'locked', attributes: {} }));
    expect(root.querySelector('.hd-domain__buttons')).toBeNull();
    expect(root.dataset.state).toBe('locked');
  });

  it('an unlocked lock carries its state as data for the green hue', () => {
    const root = lockWidget.render(
      ctxFor('lock.front_door', { state: 'unlocked', attributes: {} }));
    expect(root.dataset.state).toBe('unlocked');
    expect(root.classList.contains('is-on')).toBe(true);
  });

  it('a garage (no SET_POSITION) is a press card: no strip, no slider', () => {
    const root = coverWidget.render(ctxFor('cover.garage',
      { state: 'closed', attributes: { device_class: 'garage', supported_features: 11 } }));
    expect(root.classList.contains('is-pressable')).toBe(true);
    expect(root.querySelector('.hd-cover__buttons').hidden).toBe(true);
    expect(root.querySelector('.hd-cover__drag')?.hidden ?? true).toBe(true);
  });

  it('a positional blind keeps its strip and its drag surface', () => {
    const root = coverWidget.render(ctxFor('cover.blind',
      { state: 'open', attributes: { current_position: 40, supported_features: 15 } }));
    expect(root.classList.contains('is-pressable')).toBe(false);
    expect(root.querySelector('.hd-cover__buttons').hidden).toBe(false);
  });

  it('the garage glyph raises with the door', () => {
    const closed = { state: 'closed', attributes: { device_class: 'garage' } };
    const open = { state: 'open', attributes: { device_class: 'garage' } };
    expect(iconForEntity('cover.garage', closed)).toBe(ICONS.garage);
    expect(iconForEntity('cover.garage', open)).toBe(ICONS.garageOpen);
  });
});

describe('the authored press card (#127)', async () => {
  const { coverWidget } = await import('./tier1.js');
  const { ICONS } = await import('../core/icons.js');

  it('press_card overrides an integration that claims SET_POSITION', () => {
    // The real garage reports supported_features 15 and no device_class —
    // indistinguishable from a blind by any signal it sends.
    const root = coverWidget.render({
      config: { entity_id: 'cover.garage', press_card: true },
      state: { state: 'closed', attributes: { supported_features: 15 } },
      states: {}, actions: {}, callService: () => Promise.resolve(),
    });
    expect(root.classList.contains('is-pressable')).toBe(true);
    expect(root.querySelector('.hd-cover__buttons').hidden).toBe(true);
    // And the glyph is the door, down (the outline set's path data).
    expect(root.querySelector('.hd-tile__icon [data-path], .hd-tile__icon svg path')
      ?.getAttribute('d')).toBe(ICONS.garage.d);
  });
});

describe('the car card (#129)', async () => {
  const { sensorWidget } = await import('./tier1.js');

  it('battery big, range under, charging status in the header', () => {
    const root = sensorWidget.render({
      config: {
        entity_id: 'sensor.car_battery_level', prominent: true, name: 'Car',
        secondary_entity: 'sensor.car_battery_range', secondary_label: 'range',
        status_entity: 'sensor.car_charging',
      },
      state: { state: '51', attributes: { unit_of_measurement: '%' } },
      states: {
        'sensor.car_battery_range': { state: '142.46', attributes: { unit_of_measurement: 'mi' } },
        'sensor.car_charging': { state: 'disconnected', attributes: {} },
      },
      actions: {},
      callService: () => Promise.resolve(),
    });
    expect(root.querySelector('.hd-sensor__value').textContent).toContain('51');
    expect(root.querySelector('.hd-sensor__secondary').textContent).toContain('range');
    // The status entity fills the header line a prominent sensor leaves blank.
    expect(root.querySelector('.hd-tile__value').textContent.toLowerCase())
      .toContain('disconnected');
  });

  /* USER-REPORTED: "Can we get the miles from Tesla so we get % and miles?"
   *
   * The board asked for both, and on the kitchen's one-row cell the range line
   * was shed — so the card answered half the question it was configured to
   * answer. Charge without range is the number you cannot act on: nobody plans
   * a drive in percent.
   *
   * The ladder needs a real browser to run, so the fold is driven directly
   * here. What is asserted is the contract the ladder relies on: shedding this
   * step changes the card's shape, never its facts. */
  const carCard = (over = {}) => sensorWidget.render({
    config: {
      entity_id: 'sensor.car_battery_level', name: 'Car',
      secondary_entity: 'sensor.car_battery_range', secondary_label: 'range',
      ...over,
    },
    state: { state: '72', attributes: { unit_of_measurement: '%' } },
    states: {
      'sensor.car_battery_range': { state: '214', attributes: { unit_of_measurement: 'mi' } },
      'sensor.car_charging': { state: 'charging', attributes: {} },
    },
    actions: {},
    callService: () => Promise.resolve(),
  });

  const fold = (root) => {
    const step = root._fitPlan().steps.find((s) => s.tier === 'preferred');
    step.apply(true);
  };

  it('folds the range onto the charge line rather than dropping it', () => {
    const root = carCard();
    fold(root);
    const line = root.querySelector('.hd-tile__value').textContent;
    expect(line).toContain('72');
    expect(line).toContain('214');
    // The label comes off when folded: "mi" already says what "range" says,
    // and the line is tight.
    expect(line).not.toContain('range');
    expect(root.querySelector('.hd-sensor__secondary').hidden).toBe(true);
  });

  it('keeps both on their own lines when there is room', () => {
    const root = carCard();
    expect(root.querySelector('.hd-tile__value').textContent).not.toContain('214');
    expect(root.querySelector('.hd-sensor__secondary').textContent).toContain('range');
  });

  it('leaves a shorter line for a card too narrow even for the folded one', () => {
    const root = carCard();
    fold(root);
    const short = root.querySelector('.hd-tile__value').dataset.short;
    expect(short).toContain('72');
    expect(short).not.toContain('214');
  });

  it('does not fold over a status entity that already owns that line', () => {
    // "Charging" and "72% · 214 mi" cannot both be on the header line, and the
    // status is the one the board explicitly put there.
    const root = carCard({ status_entity: 'sensor.car_charging' });
    fold(root);
    expect(root.querySelector('.hd-tile__value').textContent.toLowerCase())
      .toContain('charging');
  });

  it('does not fold a reading it does not have onto an offline card', () => {
    const root = sensorWidget.render({
      config: { entity_id: 'sensor.car_battery_level', name: 'Car',
                secondary_entity: 'sensor.car_battery_range' },
      state: { state: 'unavailable', attributes: {} },
      states: {},
      actions: {},
      callService: () => Promise.resolve(),
    });
    fold(root);
    expect(root.querySelector('.hd-tile__value').textContent).toBe('offline');
  });
});

describe('a fan says which speed it is running', () => {
  // USER-REPORTED: "should be able to set bedroom level not just on/off it has
  // like 6 different speeds I think." The depth existed — the hold sheet has
  // had preset chips since #119 — but the face said "On", so nothing on the
  // board hinted a speed existed, let alone which one was running.
  const fan = (state, attributes = {}) => ({
    entity_id: 'fan.master_bedroom',
    state,
    attributes: { friendly_name: 'Master bedroom fan', ...attributes },
  });

  it('names a numbered preset, because a bare 3 says nothing', () => {
    // The real bedroom fan: preset_modes ["1".."6"] and no percentage — the
    // exact shape that once rendered the speed slider as a dead gray bar.
    expect(fanFaceValue(fan('on', { preset_modes: ['1', '2', '3'], preset_mode: '3' })))
      .toBe('On · Speed 3');
  });

  it('leaves a named mode to speak for itself', () => {
    expect(fanFaceValue(fan('on', { preset_mode: 'Breeze' }))).toBe('On · Breeze');
  });

  it('reads a percentage where the fan reports one', () => {
    expect(fanFaceValue(fan('on', { percentage: 66 }))).toBe('On · 66%');
  });

  it('does not dress up a fan that is simply on', () => {
    // 100% is "On", not "On · 100%": the qualifier would be saying nothing.
    expect(fanFaceValue(fan('on', { percentage: 100 }))).toBe('On');
    expect(fanFaceValue(fan('on'))).toBe('On');
  });

  it('says Off when it is off, whatever speed it last ran at', () => {
    expect(fanFaceValue(fan('off', { preset_mode: '6' }))).toBe('Off');
  });

  it('stays honest when the fan is unavailable', () => {
    // This one is not hypothetical: the master bedroom fan reads unavailable
    // right now, and inventing "Off" for it would be the panel guessing.
    expect(fanFaceValue(fan('unavailable'))).toBe('Unavailable');
  });
});

describe('a timer can be set, paused and cancelled', () => {
  /* USER-REPORTED twice: "can we set timer pause / start / stop / set the
   * timer etc from the UI?" and then "can you set an exact number or only the
   * predefined?" The widget counted down and offered nothing at all — the
   * kitchen's Timer tile read "—" and did not respond to a press.
   */
  const timer = (state, attributes = {}) => ({
    entity_id: 'timer.kitchen',
    state,
    attributes: { friendly_name: 'Kitchen timer', ...attributes },
  });
  const ctxFor = (state, callService) => ({
    config: { entity_id: 'timer.kitchen' },
    state: timer(state),
    states: { 'timer.kitchen': timer(state) },
    callService,
    notify: vi.fn(),
  });
  const buttons = () =>
    [...document.querySelectorAll('.hd-sheet .hd-btn')].map((b) => b.textContent.trim());

  afterEach(() => closeControlSheet());

  it('a paused timer still says how long is left', () => {
    // Caught driving the real kitchen timer, not in a test: pausing a
    // three-minute timer replaced the countdown with the word "Paused",
    // losing the answer to "how long is left" at exactly the moment you ask.
    // A paused timer has no `finishes_at` — there is no future moment it ends
    // at — but it carries `remaining`.
    const root = timerWidget.render({
      config: { entity_id: 'timer.kitchen' },
      state: timer('paused', { remaining: '0:02:34' }),
      states: {},
      callService: vi.fn(),
    });
    expect(root.querySelector('.hd-timer__countdown').textContent).toBe('2:34');
  });

  it('offers presets and an exact field when idle — no transport to show', () => {
    openTimerSheet(ctxFor('idle', vi.fn()));
    expect(buttons()).toContain('10 min');
    expect(buttons()).toContain('1 hr');
    expect(document.querySelector('.hd-timerset__field')).not.toBeNull();
    expect(buttons()).not.toContain('Pause');
  });

  it('a running timer offers Pause and Cancel', () => {
    openTimerSheet(ctxFor('active', vi.fn()));
    expect(buttons()).toContain('Pause');
    expect(buttons()).toContain('Cancel');
    expect(buttons()).not.toContain('Resume');
  });

  it('leaves once the errand is done, so you are not stuck on a stale sheet', () => {
    // Caught driving the real kitchen timer: the sheet is built from the state
    // it opened with, so setting a timer from an idle sheet left nine preset
    // buttons and no way to stop what you had just started.
    openTimerSheet(ctxFor('idle', vi.fn().mockResolvedValue({})));
    expect(document.querySelector('.hd-sheet')).not.toBeNull();
    [...document.querySelectorAll('.hd-sheet .hd-btn')]
      .find((b) => b.textContent.trim() === '5 min').click();
    expect(document.querySelector('.hd-sheet')).toBeNull();
  });

  it('a paused timer resumes — which is a start with no duration', () => {
    const callService = vi.fn().mockResolvedValue({});
    openTimerSheet(ctxFor('paused', callService));
    const resume = [...document.querySelectorAll('.hd-sheet .hd-btn')]
      .find((b) => b.textContent.trim() === 'Resume');
    resume.click();
    // No `duration`: `timer.start` without one picks up where it was paused.
    expect(callService).toHaveBeenCalledWith('timer', 'start', {
      target: { entity_id: 'timer.kitchen' },
      serviceData: {},
    });
  });

  it('a preset starts the timer at HH:MM:SS, the only format the service takes', () => {
    const callService = vi.fn().mockResolvedValue({});
    openTimerSheet(ctxFor('idle', callService));
    [...document.querySelectorAll('.hd-sheet .hd-btn')]
      .find((b) => b.textContent.trim() === '10 min').click();
    expect(callService).toHaveBeenCalledWith('timer', 'start', {
      target: { entity_id: 'timer.kitchen' },
      serviceData: { duration: '00:10:00' },
    });
  });

  it('an exact number of minutes works, including a fraction', () => {
    // "can you set an exact number or only the predefined?" — 7 minutes is not
    // a preset anywhere, and 1.5 is ninety seconds.
    const callService = vi.fn().mockResolvedValue({});
    openTimerSheet(ctxFor('idle', callService));
    const field = document.querySelector('.hd-timerset__field');
    field.value = '7';
    document.querySelector('.hd-timerset__exact').dispatchEvent(
      new Event('submit', { bubbles: true, cancelable: true }),
    );
    expect(callService).toHaveBeenLastCalledWith('timer', 'start', {
      target: { entity_id: 'timer.kitchen' },
      serviceData: { duration: '00:07:00' },
    });

    // The sheet closed on the first start, which is the point of the test
    // above — so a second duration means opening it again, exactly as a person
    // would.
    openTimerSheet(ctxFor('idle', callService));
    document.querySelector('.hd-timerset__field').value = '1.5';
    document.querySelector('.hd-timerset__exact').dispatchEvent(
      new Event('submit', { bubbles: true, cancelable: true }),
    );
    expect(callService).toHaveBeenLastCalledWith('timer', 'start', {
      target: { entity_id: 'timer.kitchen' },
      serviceData: { duration: '00:01:30' },
    });
  });

  it('refuses nonsense rather than starting a zero-length timer', () => {
    const callService = vi.fn().mockResolvedValue({});
    const ctx = ctxFor('idle', callService);
    openTimerSheet(ctx);
    for (const bad of ['', 'soon', '0', '-5']) {
      document.querySelector('.hd-timerset__field').value = bad;
      document.querySelector('.hd-timerset__exact').dispatchEvent(
        new Event('submit', { bubbles: true, cancelable: true }),
      );
      // Refused means the sheet is still there — it only leaves on success.
      expect(document.querySelector('.hd-sheet')).not.toBeNull();
    }
    expect(callService).not.toHaveBeenCalled();
    expect(ctx.notify).toHaveBeenCalledWith('Enter a number of minutes', 'error');
  });
});

describe('an idle timer offers a way to start one', () => {
  /* It rendered a bare em-dash in the middle of an empty card — a card that
   * has understood the question and refused to answer, on the one widget in
   * the house that is only ever touched to start something. */
  const stateOf = (state, attributes = {}) => ({
    entity_id: 'timer.kitchen', state, attributes,
  });
  const mount = (state) => {
    const ctx = {
      config: { entity_id: 'timer.kitchen' },
      state,
      states: { 'timer.kitchen': state },
      actions: {},
      callService: vi.fn().mockResolvedValue({}),
      notify: vi.fn(),
    };
    const root = timerWidget.render(ctx);
    document.body.append(root);
    return { root, ctx };
  };

  it('shows three durations and a way to the rest', () => {
    const { root } = mount(stateOf('idle'));
    const presets = [...root.querySelectorAll('.hd-timer__preset')].map((b) => b.textContent);
    expect(presets).toEqual(['5 min', '10 min', '20 min', 'More…']);
    expect(root.querySelector('.hd-timer__quick').hidden).toBe(false);
  });

  it('starts one for the duration it names', () => {
    const { root, ctx } = mount(stateOf('idle'));
    root.querySelectorAll('.hd-timer__preset')[1].click();
    expect(ctx.callService).toHaveBeenCalledWith('timer', 'start', {
      target: { entity_id: 'timer.kitchen' },
      serviceData: { duration: '00:10:00' },
    });
  });

  it('gets out of the way once something is running', () => {
    // A row of durations beside a running clock reads as an offer to throw
    // away the four minutes still on it.
    const { root } = mount(stateOf('active', { remaining: '0:04:00' }));
    expect(root.querySelector('.hd-timer__quick').hidden).toBe(true);
  });

  it('comes back when the timer finishes', () => {
    const { root, ctx } = mount(stateOf('active', { remaining: '0:04:00' }));
    const idle = stateOf('idle');
    timerWidget.update(root, { ...ctx, state: idle, states: { 'timer.kitchen': idle } });
    expect(root.querySelector('.hd-timer__quick').hidden).toBe(false);
  });

  /* An inline fold, driven: the row's own width is the budget and the widest
   * chip is the pitch. jsdom lays nothing out, so both are stubbed — which is
   * also the point of the fold, because the two numbers it reads are a WIDTH
   * and a font metric, and V19 holds the width equal across the dock edge. */
  const foldAt = (root, { roomFor }) => {
    const quick = root.querySelector('.hd-timer__quick');
    const chips = [...quick.children];
    for (const chip of chips) {
      chip.getBoundingClientRect = () => ({ width: 100, height: 52 });
    }
    // `wholeItemsThatFit(room, 100, 0)` — n chips need n*100.
    Object.defineProperty(quick, 'clientWidth', {
      configurable: true, get: () => roomFor * 100,
    });
    root._fitPlan();
    return quick;
  };

  it('folds the duration chips to a count and never sheds one', () => {
    // Contract §5: "how many fit" is an expected answer, not a loss. The old
    // ladder shed presets longest-first off a WRAPPING row, whose height
    // moved with the band; a single row folded by width cannot.
    const { root } = mount(stateOf('idle'));
    const quick = foldAt(root, { roomFor: 3 });
    expect(quick.dataset.fold).toBe('3');
    const shown = [...quick.children].filter((c) => !c.hidden).map((c) => c.textContent);
    // DOM order, which is presets-then-More…; the CANDIDATE order is
    // More…-first, so the longest preset is the first to fold away.
    expect(shown).toEqual(['5 min', '10 min', 'More…']);
    // `[hidden]`, never `.hd-shed` — core/fit.js:438-441.
    expect([...quick.children].filter((c) => c.classList.contains('hd-shed'))).toEqual([]);
    expect(root._fitPlan().steps).toEqual([]);
  });

  it('keeps the way into the sheet when only one chip fits', () => {
    // "More…" is first in the candidate list because foldToFit hides the
    // tail: a card that keeps one chip keeps a way to start any timer.
    const { root } = mount(stateOf('idle'));
    const quick = foldAt(root, { roomFor: 1 });
    expect(quick.dataset.fold).toBe('1');
    expect([...quick.children].filter((c) => !c.hidden).map((c) => c.textContent))
      .toEqual(['More…']);
  });

  it('writes the face before the pass measures it', () => {
    /* `updateTile` ends in `root._fit?.reflow()`, so whatever `update()`
     * writes AFTER that call is written to a card the fold has already
     * counted. Shipped that way, a timer going running -> idle unhid four
     * chips into a row the fold had measured at width 0 and therefore left
     * alone: on a one-unit card the last chip ended 178px outside the tile,
     * while a fresh load of the same board folded to 1. Same card, same
     * state, two faces. The pin is the ORDER, which is the defect. */
    const { root, ctx } = mount(stateOf('active', { remaining: '0:04:00' }));
    const seen = [];
    root._fit = { reflow: () => seen.push({
      quickHidden: root.querySelector('.hd-timer__quick').hidden,
      prisHidden: root.querySelector('.hd-timer__pris').hidden,
      idleClass: root.classList.contains('is-idle'),
    }) };
    const idle = stateOf('idle');
    timerWidget.update(root, { ...ctx, state: idle, states: { 'timer.kitchen': idle } });
    expect(seen.length).toBeGreaterThan(0);
    // The pass saw the idle face, not the running one it was leaving.
    expect(seen[0]).toEqual({ quickHidden: false, prisHidden: true, idleClass: true });
  });

  it('the fold reads the pitch of the list, not of the last pass\'s survivors', () => {
    /* A hidden chip measures 0, and `foldToFit` restores the list before it
     * counts — so a pitch read before that restore is a pitch read off
     * whatever the previous pass left standing. It is harmless only while
     * the widest chip is one the fold never hides; make a PRESET the widest
     * and the count starts depending on its own history. Here the second
     * pass must reach the same answer as the first. */
    const { root } = mount(stateOf('idle'));
    const quick = root.querySelector('.hd-timer__quick');
    for (const chip of quick.children) {
      // "20 min" is the first chip the fold hides, and the widest.
      const wide = chip.textContent === '20 min';
      // A hidden element measures 0, as it does in a browser — which is the
      // whole of the defect.
      chip.getBoundingClientRect = () => (chip.hidden
        ? { width: 0, height: 0 }
        : { width: wide ? 200 : 100, height: 52 });
    }
    Object.defineProperty(quick, 'clientWidth', { configurable: true, get: () => 420 });
    root._fitPlan();
    const first = quick.dataset.fold;
    root._fitPlan();
    expect(quick.dataset.fold).toBe(first);
    // wholeItemsThatFit(420, 200, 0) === 2, from the widest of the four.
    expect(first).toBe('2');
  });

  it('an idle timer hides its countdown and a running one shows it', () => {
    // The CSS that promised this could never match: the body was
    // [countdown, cap, quick, pris], so `cap` sat between the two sides of
    // both sibling selectors and every idle timer in the house drew its
    // em-dash. One owner, widget intent, `[hidden]` — and no `:has()`.
    const { root, ctx } = mount(stateOf('idle'));
    expect(root.querySelector('.hd-timer__countdown').hidden).toBe(true);
    const active = stateOf('active', { remaining: '0:04:00' });
    timerWidget.update(root, { ...ctx, state: active, states: { 'timer.kitchen': active } });
    expect(root.querySelector('.hd-timer__countdown').hidden).toBe(false);
    expect(bareCss).not.toContain('.hd-timer__countdown:has(');
  });

  it('puts its control row in the tile\'s foot slot and measures it', () => {
    // A foot outside `regions` reopens the hole the quick row's clip hid:
    // `installFit` defaults `regions` to `[refs.body]`.
    const { root } = mount(stateOf('idle'));
    const foot = root.querySelector('.hd-tile__foot');
    expect(foot).not.toBeNull();
    expect(foot.querySelector('.hd-timer__quick')).not.toBeNull();
    expect(foot.querySelector('.hd-timer__pris')).not.toBeNull();
    expect(root.querySelector('.hd-timer').children.length).toBe(2);
    expect(root._fitPlan().regions).toContain(foot);
  });

  it('a preset wears the round trip and its outcome', async () => {
    let settle;
    const state = stateOf('idle');
    const root = timerWidget.render({
      config: { entity_id: 'timer.kitchen' },
      state,
      states: { 'timer.kitchen': state },
      actions: {},
      callService: vi.fn(() => new Promise((resolve) => { settle = resolve; })),
      notify: vi.fn(),
    });
    const chip = root.querySelectorAll('.hd-timer__preset')[0];
    chip.click();
    expect(chip.getAttribute('aria-busy')).toBe('true');
    settle({});
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(chip.hasAttribute('aria-busy')).toBe(false);
    expect(chip.dataset.result).toBe('ok');
  });
});

describe('the input tiles: header top, control at the foot, honest state line', () => {
  const ctxFor = (entity, extra = {}) => ({
    config: { entity_id: entity.entity_id },
    state: entity,
    states: { [entity.entity_id]: entity },
    actions: {},
    callService: vi.fn().mockResolvedValue({}),
    notify: vi.fn(),
    ...extra,
  });

  it('the date/time tile keeps its state line quiet — the field is the value', () => {
    // It was repeating the raw "2026-08-19 09:30:00" over the field, or a
    // dash when nothing was set; the text and select inputs already do not.
    const entity = { entity_id: 'input_datetime.potty', state: '2026-08-19 09:30:00', attributes: {} };
    const root = datetimeWidget.render(ctxFor(entity));
    expect(root.querySelector('.hd-tile__value').textContent).toBe('');
    expect(root.querySelector('.hd-input').value).toBe('2026-08-19T09:30');
  });

  it('a select chip wears the round trip, and the dropdown does too', async () => {
    const entity = {
      entity_id: 'input_select.sleep', state: 'Awake',
      attributes: { options: ['Awake', 'Asleep'] },
    };
    let settle;
    const ctx = ctxFor(entity, { callService: vi.fn(() => new Promise((resolve) => { settle = resolve; })) });
    const root = selectWidget.render(ctx);
    root._ctx = ctx;
    const chip = root.querySelectorAll('.hd-selectchips .hd-btn')[1];
    chip.click();
    expect(chip.getAttribute('aria-busy')).toBe('true');
    settle({});
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(chip.dataset.result).toBe('ok');
    expect(ctx.callService).toHaveBeenCalledWith('input_select', 'select_option', {
      target: { entity_id: 'input_select.sleep' },
      serviceData: { option: 'Asleep' },
    });
  });
});

describe('the rosters of the composite family (the Hallmark pass)', () => {
  const person = (id, state, name) => ({ entity_id: id, state, attributes: { friendly_name: name } });
  const light = (id, state, name) => ({ entity_id: id, state, attributes: { friendly_name: name } });

  it('the map speaks the people card\'s vocabulary and builds its row', () => {
    // "Not home" beside a people card saying "Away" was two words for one
    // fact; the two cards wear one grammar now — a face in its ring, the name
    // over the place — and `describePresence` names the place for both.
    const states = {
      'person.alex': person('person.alex', 'home', 'Alex'),
      'person.sam': person('person.sam', 'not_home', 'Sam'),
      'person.jo': person('person.jo', 'Work', 'Jo'),
    };
    const ctx = { config: { entities: Object.keys(states) }, state: null, states, actions: {}, openMoreInfo: vi.fn() };
    const root = mapWidget.render(ctx);
    const rows = [...root.querySelectorAll('.hd-map__person')];
    expect(rows.map((row) => row.querySelector('.hd-map__where').textContent)).toEqual(['Home', 'Away', 'Work']);
    expect(rows.map((row) => row.classList.contains('is-home'))).toEqual([true, false, false]);
    expect(rows[0].querySelector('.hd-map__portrait')).not.toBeNull();
    // A row is a button, for the keyboard as well as the finger.
    expect(rows[1].getAttribute('role')).toBe('button');
    rows[1].dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    expect(ctx.openMoreInfo).toHaveBeenCalledWith('person.sam');
    // The rows are on the fit ladder, counted, and the counter sits in the list.
    const plan = root._fitPlan();
    expect(plan.steps.filter((step) => step.counts)).toHaveLength(3);
    expect(root.querySelector('.hd-map__more')).not.toBeNull();
  });

  it('the auto-list sheds whole rows to the ladder instead of scrolling, and its rows take the keyboard', () => {
    const states = {
      'light.a': light('light.a', 'on', 'Lamp A'),
      'light.b': light('light.b', 'off', 'Lamp B'),
      'light.c': light('light.c', 'on', 'Lamp C'),
    };
    const ctx = { config: { domain: 'light', name: 'Lights' }, state: null, states, actions: {}, openMoreInfo: vi.fn() };
    const root = autoListWidget.render(ctx);
    const items = [...root.querySelectorAll('.hd-autolist__item')];
    expect(items).toHaveLength(3);
    expect(items[0].getAttribute('role')).toBe('button');
    items[2].dispatchEvent(new KeyboardEvent('keydown', { key: ' ', bubbles: true }));
    expect(ctx.openMoreInfo).toHaveBeenCalledWith('light.c');
    const plan = root._fitPlan();
    expect(plan.steps.map((step) => step.node)).toEqual([...items].reverse());
    expect(plan.counter.text(2)).toBe('+2 more');
    expect(root.querySelector('.hd-autolist__more').hidden).toBe(true);
  });
});

// --- the fan instrument (the D grammar) --------------------------------------

describe('the fan speed model and its one step', () => {
  const presetFan = (preset) => ({ entity_id: 'fan.master', state: 'on',
    attributes: { preset_modes: ['1', '2', '3', '4', '5', '6'], preset_mode: preset, percentage: null } });
  const pctFan = (percentage) => ({ entity_id: 'fan.pct', state: 'on',
    attributes: { percentage, percentage_step: 25 } });

  it('reads a preset fan as an index in its own list', () => {
    expect(fanSpeedModel(presetFan('5'))).toMatchObject({ kind: 'preset', index: 4, count: 6 });
  });

  it('steps a preset fan to its neighbour, and refuses past the ends', () => {
    expect(fanStepCall(presetFan('5'), 1)).toEqual(['set_preset_mode', { preset_mode: '6' }]);
    expect(fanStepCall(presetFan('6'), 1)).toBeNull();
    expect(fanStepCall(presetFan('1'), -1)).toBeNull();
  });

  it('steps a percentage fan by its own step, clamped', () => {
    expect(fanStepCall(pctFan(50), 1)).toEqual(['set_percentage', { percentage: 75 }]);
    expect(fanStepCall(pctFan(100), 1)).toBeNull();
    expect(fanStepCall(pctFan(10), -1)).toEqual(['set_percentage', { percentage: 0 }]);
  });
});

describe('the fan card is an instrument', () => {
  const state = { entity_id: 'fan.master', state: 'on',
    attributes: { friendly_name: 'Master bedroom fan',
      preset_modes: ['1', '2', '3', '4', '5', '6'], preset_mode: '5', percentage: null } };
  const ctxFor = (st = state) => ({
    config: { entity_id: 'fan.master', name: 'Master bedroom fan' },
    state: st, states: { 'fan.master': st }, actions: {},
    callService: vi.fn().mockResolvedValue({}),
  });

  it('says the speed large, with its manual under it', () => {
    const root = fanWidget.render(ctxFor());
    expect(root.querySelector('.hd-inst__big').textContent).toBe('5');
    expect(root.querySelector('.hd-inst__cap').textContent).toBe('of 6 · −/+ steps · power stops');
    expect(root.querySelector('.hd-tile__hint').textContent).toBe('hold for speeds');
  });

  it('the + steps to the next preset with one call', () => {
    const ctx = ctxFor();
    const root = fanWidget.render(ctx);
    root.querySelector('[aria-label="Faster"]').click();
    expect(ctx.callService).toHaveBeenCalledWith('fan', 'set_preset_mode', {
      target: { entity_id: 'fan.master' }, serviceData: { preset_mode: '6' },
    });
  });

  it('⏻ stops a running fan and starts a stopped one', () => {
    const ctx = ctxFor();
    const root = fanWidget.render(ctx);
    const power = root.querySelector('.hd-fan__power');
    expect(power.classList.contains('is-running')).toBe(true);
    power.click();
    expect(ctx.callService).toHaveBeenCalledWith('fan', 'turn_off', expect.anything());

    const offCtx = ctxFor({ ...state, state: 'off' });
    const offRoot = fanWidget.render(offCtx);
    expect(offRoot.querySelector('.hd-inst__big').textContent).toBe('Off');
    offRoot.querySelector('.hd-fan__power').click();
    expect(offCtx.callService).toHaveBeenCalledWith('fan', 'turn_on', expect.anything());
  });

  it('the strip rung keeps the primaries and yields the figure, by declaration', () => {
    const root = fanWidget.render(ctxFor());
    // No ladder step at all: the figure's stand-down is CSS at the rung, so
    // the widget contributes nothing to the fit pass.
    expect(root._fitPlan).toBeUndefined();
    expect(root.querySelector('[aria-label="Faster"]')).not.toBeNull();
    // The header still says the speed, so nothing is lost.
    expect(root.querySelector('.hd-tile__value').textContent).toBe('On · Speed 5');
    // And the rule that does the yielding names the figure and nothing else.
    const rule = bareCss.match(/\.hd-tile--fan\[data-rung='strip'\] \.hd-fan__figure[^{]*\{[^}]*\}/)[0];
    expect(rule).toContain('.hd-fan__figure');
    expect(rule).toContain('display: none');
    expect(rule).not.toContain('.hd-inst__pris');
  });
});

// --- the timer instrument's running face --------------------------------------

describe('the running timer offers +5 and pause, and says when it lands', () => {
  const active = {
    entity_id: 'timer.kitchen', state: 'active',
    attributes: { friendly_name: 'Timer', duration: '0:20:00',
      finishes_at: new Date(Date.now() + 12 * 60000).toISOString(), remaining: '0:12:40' },
  };
  const ctxFor = (st) => ({
    config: { entity_id: 'timer.kitchen', name: 'Timer' },
    state: st, states: { 'timer.kitchen': st }, actions: {},
    callService: vi.fn().mockResolvedValue({}),
  });

  it('shows the primaries while running, the presets while idle', () => {
    const running = timerWidget.render(ctxFor(active));
    expect(running.querySelector('.hd-timer__pris').hidden).toBe(false);
    expect(running.querySelector('.hd-timer__quick').hidden).toBe(true);

    const idle = timerWidget.render(ctxFor({ ...active, state: 'idle', attributes: { friendly_name: 'Timer' } }));
    expect(idle.querySelector('.hd-timer__pris').hidden).toBe(true);
    expect(idle.querySelector('.hd-timer__quick').hidden).toBe(false);
  });

  it('+5 buys five minutes with timer.change', () => {
    const ctx = ctxFor(active);
    const root = timerWidget.render(ctx);
    root.querySelector('[aria-label="Add five minutes"]').click();
    expect(ctx.callService).toHaveBeenCalledWith('timer', 'change', {
      target: { entity_id: 'timer.kitchen' },
      serviceData: { duration: '00:05:00' },
    });
  });

  it('the pause button pauses a running timer and resumes a paused one', () => {
    const ctx = ctxFor(active);
    const root = timerWidget.render(ctx);
    root.querySelector('.hd-timer__pris [aria-label="Pause"]').click();
    expect(ctx.callService).toHaveBeenCalledWith('timer', 'pause', expect.anything());

    const paused = { ...active, state: 'paused', attributes: { ...active.attributes, finishes_at: undefined } };
    const pausedCtx = ctxFor(paused);
    const pausedRoot = timerWidget.render(pausedCtx);
    pausedRoot.querySelector('.hd-timer__pris [aria-label="Resume"]').click();
    expect(pausedCtx.callService).toHaveBeenCalledWith('timer', 'start', expect.anything());
  });

  it('the header says running · ends h:mm, paused, or ready', () => {
    expect(timerValueText(active)).toMatch(/^running · ends \d{1,2}:\d{2}/);
    expect(timerValueText({ state: 'paused', attributes: {} })).toBe('paused');
    expect(timerValueText({ state: 'idle', attributes: {} })).toBe('ready');
  });
});

describe('the countdown rests with the panel', () => {
  // MEASURED on the kitchen (2026-09-15): the timer tile's one-second tick
  // ran on under the opaque ambient face — a DOM write a second for a number
  // nobody could see. The same restingInterval every other loader uses.
  beforeEach(() => vi.useFakeTimers({ now: new Date(2026, 6, 30, 18, 42, 12) }));
  afterEach(() => {
    vi.useRealTimers();
    setResting(false);
  });

  it('skips its ticks under the saver and repays one on wake', () => {
    const state = {
      entity_id: 'timer.kitchen',
      state: 'active',
      attributes: {
        friendly_name: 'Kitchen timer',
        finishes_at: new Date(Date.now() + 300_000).toISOString(),
      },
    };
    const root = timerWidget.render({
      config: { entity_id: 'timer.kitchen' }, state, states: {}, callService: vi.fn(),
    });
    const countdown = root.querySelector('.hd-timer__countdown');
    expect(countdown.textContent).toBe('5:00');

    setResting(true);
    vi.advanceTimersByTime(3000);
    expect(countdown.textContent).toBe('5:00');

    setResting(false);
    expect(countdown.textContent).toBe('4:57');
    vi.advanceTimersByTime(1000);
    expect(countdown.textContent).toBe('4:56');
    root._destroy();
  });
});
