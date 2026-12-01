/**
 * The tile's availability semantics — specifically the multi-entity case.
 *
 * A People card backed by two live trackers rendered dimmed (opacity 0.55,
 * below AA), aria-disabled, with dead taps — while displaying "1 of 2 home".
 * Because the tile had no singular state, and `isUnavailable(null)` is true.
 * The members are the truth for list-backed tiles.
 */

import { afterEach, describe, expect, it, vi } from 'vitest';

import { el } from '../core/dom.js';
import { SHED_CLASS } from '../core/fit.js';
import { createTile, tileAvailability, updateTile } from './base.js';

const on = { state: 'home' };
const dead = { state: 'unavailable' };

describe('tileAvailability', () => {
  it('a list-backed tile with live members is neither unavailable nor missing', () => {
    const ctx = {
      state: null,
      config: { entities: ['person.a', 'person.b'] },
      states: { 'person.a': on, 'person.b': dead },
    };
    expect(tileAvailability(ctx)).toEqual({ missing: false, unavailable: false });
  });

  it('unavailable only when every resolving member is', () => {
    const ctx = {
      state: null,
      config: { entities: ['person.a', 'person.b'] },
      states: { 'person.a': dead, 'person.b': dead },
    };
    expect(tileAvailability(ctx).unavailable).toBe(true);
  });

  it('missing only when no member resolves at all', () => {
    const ctx = {
      state: null,
      config: { entities: ['person.gone', 'person.also_gone'] },
      states: {},
    };
    expect(tileAvailability(ctx)).toEqual({ missing: true, unavailable: false });
  });

  it('entity_ids lists (media sets) count the same as entities', () => {
    const ctx = {
      state: null,
      config: { entity_ids: ['media_player.a'] },
      states: { 'media_player.a': { state: 'playing' } },
    };
    expect(tileAvailability(ctx).unavailable).toBe(false);
  });

  it('a singular state keeps the singular semantics, even beside a list', () => {
    // A media tile with a broken main entity must still read unavailable —
    // the list path only speaks when there is no singular state to consult.
    const ctx = {
      state: dead,
      config: { entity_ids: ['media_player.b'] },
      states: { 'media_player.b': { state: 'playing' } },
    };
    expect(tileAvailability(ctx).unavailable).toBe(true);
  });

  it('no state and no lists is still unavailable — the old semantics', () => {
    expect(tileAvailability({ state: null, config: {}, states: {} }).unavailable).toBe(true);
  });
});

describe('the glyph swap moment (#113)', () => {
  // On the icon-first cards the glyph *is* the state — the padlock opens with
  // the lock. `data-swap` is what lets the stylesheet give the fresh glyph a
  // one-shot entrance, and the rules about *when* it is stamped are the test:
  // never on first paint, never on a tier with no transforms to spend.
  const lockState = (state) => ({ entity_id: 'lock.front', state, attributes: {} });
  const ctx = (state) => ({
    config: { entity_id: 'lock.front' },
    state,
    states: { 'lock.front': state },
  });

  afterEach(() => {
    delete document.documentElement.dataset.tier;
  });

  it('marks a swap, so the stylesheet can animate the fresh glyph', () => {
    const { root, refs } = createTile(ctx(lockState('locked')));
    // First paint is the board arriving, not a state change.
    expect(refs.iconHolder.dataset.swap).toBeUndefined();

    const before = refs.iconHolder.dataset.path;
    updateTile(root, refs, ctx(lockState('unlocked')));
    expect(refs.iconHolder.dataset.path).not.toBe(before);
    expect(refs.iconHolder.dataset.swap).toBe('true');
  });

  it('a repaint with the same glyph replaces nothing', () => {
    // The animation targets the <svg> because a swap inserts a fresh one; a
    // state batch that changes nothing must not re-insert it and replay.
    const { root, refs } = createTile(ctx(lockState('locked')));
    const svg = refs.iconHolder.firstChild;
    updateTile(root, refs, ctx(lockState('locked')));
    expect(refs.iconHolder.firstChild).toBe(svg);
  });

  it('spends nothing on the low tier — the instant swap it was promised', () => {
    // Adversarial pin on the gate: drop the motionProfile check in base.js
    // and this fails.
    document.documentElement.dataset.tier = 'low';
    const { root, refs } = createTile(ctx(lockState('locked')));
    updateTile(root, refs, ctx(lockState('unlocked')));
    expect(refs.iconHolder.dataset.swap).toBeUndefined();
    // The glyph itself still changed — only the moment is skipped.
    expect(refs.iconHolder.dataset.path).toBeDefined();
  });
});

describe('keyboard operability (v2 interactions.keyboard)', () => {
  // "tiles have role=button tabindex=0; Enter/Space trigger click" — and the
  // activator on a plain tile is a div, which the browser gives no synthetic
  // click. The gesture layer answers the keys; this pins it end to end.
  const lightCtx = (callService) => ({
    config: { entity_id: 'light.desk' },
    state: { entity_id: 'light.desk', state: 'off', attributes: {} },
    states: { 'light.desk': { entity_id: 'light.desk', state: 'off', attributes: {} } },
    actions: {},
    callService,
  });

  it('Enter on the activator runs the tap action', () => {
    const callService = vi.fn().mockResolvedValue({});
    const { refs } = createTile(lightCtx(callService));
    refs.activator.dispatchEvent(
      new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }),
    );
    expect(callService).toHaveBeenCalledWith('light', 'toggle', {
      target: { entity_id: 'light.desk' },
    });
  });

  it('Space works too, and every activator is focusable', () => {
    const callService = vi.fn().mockResolvedValue({});
    const { refs } = createTile(lightCtx(callService));
    expect(refs.activator.getAttribute('role')).toBe('button');
    expect(refs.activator.getAttribute('tabindex')).toBe('0');
    refs.activator.dispatchEvent(
      new KeyboardEvent('keydown', { key: ' ', bubbles: true, cancelable: true }),
    );
    expect(callService).toHaveBeenCalledTimes(1);
  });

  it('a narrowed activator (header controls) still answers Enter', () => {
    // The role sits on the labels div when the header holds a real control;
    // the keydown bubbles to the gesture host and acts.
    const callService = vi.fn().mockResolvedValue({});
    const { refs } = createTile(lightCtx(callService), { onIconTap: () => {} });
    expect(refs.activator).toBe(refs.labels);
    refs.activator.dispatchEvent(
      new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }),
    );
    expect(callService).toHaveBeenCalledTimes(1);
  });
});

describe('body controls are marked apart from header controls', () => {
  // The short-card name clamp keys on this: only a card whose *body* shows a
  // control row ever gives up its second name line. An icon-toggle in the
  // header crowds nothing and must not cost "Garage door" its second line.
  const ctx = () => ({
    config: { entity_id: 'cover.garage' },
    state: { entity_id: 'cover.garage', state: 'closed', attributes: {} },
    states: {},
  });

  it('a control row in the body earns the class', () => {
    const body = document.createElement('div');
    body.append(document.createElement('button'));
    const { root } = createTile(ctx(), { body });
    expect(root.classList.contains('hd-tile--body-controls')).toBe(true);
    expect(root.classList.contains('hd-tile--has-controls')).toBe(true);
  });

  it('a header-only control does not', () => {
    const { root } = createTile(ctx(), { onIconTap: () => {} });
    expect(root.classList.contains('hd-tile--body-controls')).toBe(false);
    expect(root.classList.contains('hd-tile--has-controls')).toBe(true);
  });

  it('a plain sensor tile carries neither', () => {
    const { root } = createTile(ctx());
    expect(root.classList.contains('hd-tile--body-controls')).toBe(false);
    expect(root.classList.contains('hd-tile--has-controls')).toBe(false);
  });
});

describe('a right-to-left name on a tile is isolated (bidi)', () => {
  const ctx = () => ({
    config: { entity_id: 'light.salon' },
    state: { entity_id: 'light.salon', state: 'on', attributes: { friendly_name: 'غرفة المعيشة 2' } },
    states: {},
  });

  it('the name node takes its own direction and the toggle label wraps the name', () => {
    const { refs } = createTile(ctx(), { onIconTap: () => {} });
    expect(refs.nameNode.textContent).toBe('غرفة المعيشة 2');
    expect(refs.nameNode.getAttribute('dir')).toBe('auto');
    expect(refs.iconHolder.getAttribute('aria-label')).toBe('Toggle \u2068غرفة المعيشة 2\u2069');
  });
});

describe('a contact sensor reports, it does not control', () => {
  // USER-REPORTED: "you shouldnt click a front door open/close that makes no
  // sense it should just status report". The failure was quiet — the default
  // tap was `toggle` for every domain, so tapping the front door fired
  // `homeassistant.toggle` at a read-only entity, nothing moved, and the panel
  // looked broken rather than read-only.
  const doorCtx = (callService) => ({
    config: { entity_id: 'binary_sensor.front_door' },
    state: { entity_id: 'binary_sensor.front_door', state: 'on', attributes: {} },
    states: {
      'binary_sensor.front_door': {
        entity_id: 'binary_sensor.front_door',
        state: 'on',
        attributes: {},
      },
    },
    actions: {},
    callService,
    openMoreInfo: vi.fn(),
  });

  // jsdom has no PointerEvent; a MouseEvent with the coordinates stamped on is
  // what the gesture layer actually reads, and it is how core/actions.test.js
  // drives the same code.
  const pointer = (node, type) => {
    const event = new MouseEvent(type, { bubbles: true, cancelable: true });
    for (const [key, value] of Object.entries({ clientX: 100, clientY: 100, pointerId: 1 })) {
      Object.defineProperty(event, key, { value });
    }
    node.dispatchEvent(event);
  };
  const press = (node) => {
    pointer(node, 'pointerdown');
    pointer(node, 'pointerup');
  };

  it('tapping a door calls no service at all', () => {
    const callService = vi.fn().mockResolvedValue({});
    const { root } = createTile(doorCtx(callService));
    press(root);
    expect(callService).not.toHaveBeenCalled();
  });

  it('and does not dress as a button — no role, no tab stop', () => {
    const { root, refs } = createTile(doorCtx(vi.fn()));
    expect(refs.activator.getAttribute('role')).toBe('group');
    expect(refs.activator.getAttribute('tabindex')).toBeNull();
    // The stylesheet hook that drops the pointer cursor and the press scale.
    expect(root.dataset.report).toBe('true');
  });

  it('a light in the same position still toggles — the rule is domain-scoped', () => {
    const callService = vi.fn().mockResolvedValue({});
    const ctx = {
      config: { entity_id: 'light.hall' },
      state: { entity_id: 'light.hall', state: 'off', attributes: {} },
      states: { 'light.hall': { entity_id: 'light.hall', state: 'off', attributes: {} } },
      actions: {},
      callService,
    };
    const { root, refs } = createTile(ctx);
    expect(refs.activator.getAttribute('role')).toBe('button');
    expect(root.dataset.report).toBeUndefined();
    press(root);
    expect(callService).toHaveBeenCalledWith('light', 'toggle', {
      target: { entity_id: 'light.hall' },
    });
  });

  it('an unavailable entity answers a control tap with the why', () => {
    // FR-HA-9 keeps the service call from firing into the void — but the tap
    // used to be swallowed with zero feedback, which reads as a broken panel
    // rather than a broken entity. It opens more-info instead: the one screen
    // that says why the thing is unavailable.
    const callService = vi.fn().mockResolvedValue({});
    const openMoreInfo = vi.fn();
    const deadLamp = { entity_id: 'light.hall', state: 'unavailable', attributes: {} };
    const ctx = {
      config: { entity_id: 'light.hall' },
      state: deadLamp,
      states: { 'light.hall': deadLamp },
      actions: {},
      callService,
      openMoreInfo,
    };
    const { root } = createTile(ctx);
    press(root);
    expect(callService).not.toHaveBeenCalled();
    expect(openMoreInfo).toHaveBeenCalledWith('light.hall', { config: ctx.config });
  });

  it('an author who names an action on a sensor gets it back', () => {
    // The rule kills the *default* guess, not a deliberate configuration —
    // a door whose tap jumps to the camera watching it is a real board.
    const openMoreInfo = vi.fn();
    const ctx = {
      ...doorCtx(vi.fn()),
      actions: { tap: { action: 'more-info' } },
    };
    ctx.openMoreInfo = openMoreInfo;
    const { root, refs } = createTile(ctx);
    expect(refs.activator.getAttribute('role')).toBe('button');
    press(root);
    expect(openMoreInfo).toHaveBeenCalledWith('binary_sensor.front_door', { config: ctx.config });
  });
});


describe('a card measures its own body, not just its frame', () => {
  /* `.hd-tile` children carry `min-height: 0` and most bodies clip, so a body
   * absorbs its own overflow and the tile's `scrollHeight` never sees it. The
   * media and weather widgets each hit this and each fixed it locally by
   * naming `regions: [body]`; every widget that did not think of it kept the
   * hole — the kitchen's Car card rendered a second reading outside itself on
   * all six tabs, with a plan that listed that line as sheddable.
   */
  const mount = () => {
    const body = el('div', { class: 'hd-probe-body' });
    const shed = el('span', { text: 'the sheddable line' });
    body.append(shed);
    const ctx = {
      config: {}, state: null, states: {}, actions: {},
      callService: vi.fn(), notify: vi.fn(),
    };
    const { root } = createTile(ctx, { body });
    document.body.append(root);
    return { root, body, shed };
  };

  it('sheds when the body overflows and the tile reports nothing', () => {
    const { root, body, shed } = mount();
    root._fitPlan = () => ({ steps: [{ tier: 'preferred', node: shed }] });
    // The frame is honest; the body is where the overflow actually is.
    Object.defineProperty(root, 'clientHeight', { configurable: true, get: () => 100 });
    Object.defineProperty(root, 'scrollHeight', { configurable: true, get: () => 100 });
    Object.defineProperty(body, 'clientHeight', { configurable: true, get: () => 40 });
    Object.defineProperty(body, 'scrollHeight', {
      configurable: true,
      get: () => (shed.classList.contains(SHED_CLASS) ? 40 : 90),
    });

    root._fit.reflow();

    expect(shed.classList.contains(SHED_CLASS)).toBe(true);
  });

  it('leaves a body that scrolls alone', () => {
    // Content past the bottom of a scroller is reachable by design; shedding it
    // is the card deleting rows you could have scrolled to.
    const { root, body, shed } = mount();
    body.style.overflowY = 'auto';
    root._fitPlan = () => ({ steps: [{ tier: 'preferred', node: shed }] });
    Object.defineProperty(root, 'clientHeight', { configurable: true, get: () => 100 });
    Object.defineProperty(root, 'scrollHeight', { configurable: true, get: () => 100 });
    Object.defineProperty(body, 'clientHeight', { configurable: true, get: () => 40 });
    Object.defineProperty(body, 'scrollHeight', { configurable: true, get: () => 900 });

    root._fit.reflow();

    expect(shed.classList.contains(SHED_CLASS)).toBe(false);
  });
});

describe('the tile contract: one container, one stamp, one foot slot', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    document.body.innerHTML = '';
  });

  const mount = () => {
    const ctx = {
      config: {}, state: null, states: {}, actions: {},
      callService: vi.fn(), notify: vi.fn(),
    };
    const { root, refs } = createTile(ctx, { body: el('div', { class: 'hd-probe-body' }) });
    document.body.append(root);
    return { root, refs };
  };

  /** A tile with a real box and a resolved computed style, as a browser gives one. */
  const measured = (root, { height = 200, width = 400, fontSize = '16px', position = 'relative' } = {}) => {
    Object.defineProperty(root, 'clientHeight', { configurable: true, get: () => height });
    Object.defineProperty(root, 'scrollHeight', { configurable: true, get: () => height });
    Object.defineProperty(root, 'clientWidth', { configurable: true, get: () => width });
    vi.spyOn(window, 'getComputedStyle').mockReturnValue({
      paddingTop: '14px', paddingBottom: '14px', paddingLeft: '12px', paddingRight: '12px',
      fontSize, position, overflowX: 'visible', overflowY: 'visible',
    });
  };

  it('every tile is a size container, declared by the tile and not by the sheet', () => {
    const { root } = mount();
    expect(root.style.getPropertyValue('container-type')).toBe('size');
    expect(root.style.getPropertyValue('container-name')).toBe('');
  });

  it('stamps the rung from the box it measured', () => {
    const { root } = mount();
    // 172 × 376 content px at a 16px tile font: 10.75em tall, 23.5em wide,
    // w/h 2.19 — a wide, squat card.
    measured(root);
    root._fit.reflow();
    expect(root.dataset.rung).toBe('card');
    expect(root.dataset.width).toBe('wide');
    expect(root.dataset.shape).toBe('squat');
  });

  it('an unmeasurable box keeps the last honest stamp', () => {
    const { root } = mount();
    measured(root);
    root._fit.reflow();
    measured(root, { fontSize: '' });    // the tab is not showing: no font resolves
    root._fit.reflow();
    expect(root.dataset.rung).toBe('card');
    expect(root.dataset.width).toBe('wide');
  });

  it('a tile that left the grid keeps its rung', () => {
    const { root } = mount();
    measured(root);
    root._fit.reflow();
    // The expanded camera is fixed and measures against the viewport, so its
    // box says nothing about the cell it came from.
    measured(root, { height: 900, position: 'fixed' });
    root._fit.reflow();
    expect(root.dataset.rung).toBe('card');
  });

  it('tells a widget its rung once per change, never on a re-stamp', () => {
    /* The group moves its percentage into the header at `strip`, which is
     * text and therefore not CSS's to change. The hook is how it hears —
     * and it must fire on the CHANGE, not on every pass, or a widget that
     * repaints in it repaints on every reflow. */
    const { root } = mount();
    const heard = [];
    root._onRung = (r) => heard.push(r.rung);
    measured(root);
    root._fit.reflow();
    expect(heard).toEqual(['card']);
    root._fit.reflow();
    expect(heard).toEqual(['card']);
    // 372 × 376 content px at 16px: 23.25em tall — a `tall` card.
    measured(root, { height: 400 });
    root._fit.reflow();
    expect(heard).toEqual(['card', 'tall']);
  });

  it('the foot slot is created on first use and only then', () => {
    const { root, refs } = mount();
    expect(root.querySelector('.hd-tile__foot')).toBeNull();
    const foot = refs.foot;
    expect(root.querySelector('.hd-tile__foot')).toBe(foot);
    expect(refs.foot).toBe(foot);
    // After the body, so it is the last thing in the card.
    expect(root.lastElementChild).toBe(foot);
  });
});

describe('a tile with no subject (D20)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    document.body.innerHTML = '';
  });

  const ctx = () => ({
    config: {}, state: null, states: {}, actions: {},
    callService: vi.fn(), notify: vi.fn(),
  });

  /* The regression `subject: 'none'` exists to answer. Nobody may "simplify"
   * the option away without this failing first: `isReportOnly('')` is false,
   * `isMissing(null)` and `isUnavailable(null)` are both true, so the default
   * path dresses a perfectly working subjectless card as a dead button. It is
   * the reason five widgets hand-rolled a `.hd-tile` root and went without
   * the measurement. */
  it('the default path renders a subjectless card as a dead button', () => {
    const { root } = createTile(ctx(), { body: el('div') });
    expect(root.getAttribute('role')).toBe('button');
    expect(root.getAttribute('tabindex')).toBe('0');
    expect(root.getAttribute('aria-disabled')).toBe('true');
    expect(root.classList.contains('is-missing')).toBe(true);
    expect(root.classList.contains('is-unavailable')).toBe(true);
  });

  it("subject:'none' is a card, not a control, and says no entity is behind it", () => {
    const { root, refs } = createTile(ctx(), { subject: 'none', header: false, body: el('div', { class: 'hd-probe-body' }) });
    expect(root.getAttribute('role')).toBeNull();
    expect(root.getAttribute('tabindex')).toBeNull();
    expect(root.getAttribute('aria-disabled')).toBeNull();
    expect(root.classList.contains('is-missing')).toBe(false);
    expect(root.classList.contains('is-unavailable')).toBe(false);
    expect(root.querySelector('.hd-tile__header')).toBeNull();
    expect(root.dataset.domain).toBe('none');
    expect(refs.header).toBeNull();
    expect(refs.nameNode).toBeNull();
    expect(refs.valueNode).toBeNull();
    expect(refs.iconHolder).toBeNull();
  });

  it('keeps the measurement every hand-rolled root went without', () => {
    const { root, refs } = createTile(ctx(), { subject: 'none', header: false, body: el('div') });
    expect(root.style.getPropertyValue('container-type')).toBe('size');
    expect(root.style.getPropertyValue('container-name')).toBe('');
    expect(typeof root._fit?.reflow).toBe('function');
    // `_destroy` composes rather than replaces, so a widget assigning its own
    // teardown after the fact keeps the tile's ResizeObserver cleanup too.
    const mine = vi.fn();
    root._destroy = mine;
    root._destroy();
    expect(mine).toHaveBeenCalledTimes(1);
    expect(root.lastElementChild).not.toBe(refs.foot);
  });

  it('a subjectless tile that must be pressable takes the role on the ROOT', () => {
    const fired = vi.fn();
    const { root } = createTile(ctx(), {
      subject: 'none', header: false, body: el('div'),
      role: 'button', onActivate: fired, label: 'Go to Kitchen',
    });
    expect(root.tagName).toBe('DIV');
    expect(root.getAttribute('role')).toBe('button');
    expect(root.getAttribute('tabindex')).toBe('0');
    expect(root.getAttribute('aria-label')).toBe('Go to Kitchen');
    root.click();
    expect(fired).toHaveBeenCalledTimes(1);
    // A <div role="button"> gets no synthetic click from the keyboard.
    root.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    expect(fired).toHaveBeenCalledTimes(2);
  });

  it('builds the shared header grammar when it asks for one, with no value line', () => {
    const { root, refs } = createTile(ctx(), {
      subject: 'none', header: true, icon: 'M0 0h1v1H0z', domain: 'energy', body: el('div'),
    });
    expect(root.dataset.domain).toBe('energy');
    expect(refs.header).toBe(root.querySelector('.hd-tile__header'));
    expect(refs.nameNode).toBe(root.querySelector('.hd-tile__name'));
    expect(root.querySelector('.hd-tile__value')).toBeNull();
    expect(refs.iconHolder.querySelector('svg')).not.toBeNull();
    // Not a control: the icon circle here toggles nothing.
    expect(refs.iconHolder.tagName).toBe('DIV');
  });

  it('a headerless card at the minimal rung keeps the only thing it has', () => {
    /* `installFit`'s guard read `!refs.header?.hidden`, which is `true` when
     * there is no header at all — so the one card whose body IS its whole
     * face was the one card that shed it. */
    const body = el('div', { class: 'hd-probe-body' });
    const { root } = createTile(ctx(), { subject: 'none', header: false, body });
    document.body.append(root);
    Object.defineProperty(root, 'clientHeight', { configurable: true, get: () => 40 });
    Object.defineProperty(root, 'scrollHeight', { configurable: true, get: () => 400 });
    Object.defineProperty(body, 'clientHeight', { configurable: true, get: () => 40 });
    Object.defineProperty(body, 'scrollHeight', { configurable: true, get: () => 400 });

    root._fit.reflow();

    expect(root.dataset.shed).toBe('minimal');
    expect(body.classList.contains(SHED_CLASS)).toBe(false);
  });

  it('a headerless card that overflows does not stamp the tight rung (D23)', () => {
    /* The falsifiable pair. `tight`'s whole effect is on header parts, so on
     * a card with no header on show it is a no-op that writes `data-shed` —
     * and the matrix reads `data-shed` as the card wearing a different face
     * across the dock edge. */
    const body = el('div', { class: 'hd-probe-body' });
    const { root } = createTile(ctx(), { subject: 'none', header: false, body });
    document.body.append(root);
    Object.defineProperty(root, 'clientHeight', { configurable: true, get: () => 40 });
    Object.defineProperty(root, 'scrollHeight', { configurable: true, get: () => 400 });
    Object.defineProperty(body, 'clientHeight', { configurable: true, get: () => 40 });
    Object.defineProperty(body, 'scrollHeight', { configurable: true, get: () => 400 });
    root._fit.reflow();
    expect(root.dataset.shed).not.toBe('tight');
  });

  it('a card with a VISIBLE header still steps through tight on its way down', () => {
    const body = el('div', { class: 'hd-probe-body' });
    const shed = el('span', { text: 'the sheddable line' });
    body.append(shed);
    const { root } = createTile(ctx(), { body });
    document.body.append(root);
    root._fitPlan = () => ({ steps: [{ tier: 'preferred', node: shed }] });
    Object.defineProperty(root, 'clientHeight', { configurable: true, get: () => 100 });
    Object.defineProperty(root, 'scrollHeight', { configurable: true, get: () => 100 });
    Object.defineProperty(body, 'clientHeight', { configurable: true, get: () => 40 });
    Object.defineProperty(body, 'scrollHeight', {
      configurable: true,
      get: () => (shed.classList.contains(SHED_CLASS) ? 40 : 90),
    });
    root._fit.reflow();
    expect(root.dataset.shed).toBe('tight');
  });

  it('a card WITH a header still sheds its body at the minimal rung', () => {
    const body = el('div', { class: 'hd-probe-body' });
    const { root } = createTile(ctx(), { body });
    document.body.append(root);
    Object.defineProperty(root, 'clientHeight', { configurable: true, get: () => 40 });
    Object.defineProperty(root, 'scrollHeight', { configurable: true, get: () => 400 });
    Object.defineProperty(body, 'clientHeight', { configurable: true, get: () => 40 });
    Object.defineProperty(body, 'scrollHeight', { configurable: true, get: () => 400 });

    root._fit.reflow();

    expect(root.dataset.shed).toBe('minimal');
    expect(body.classList.contains(SHED_CLASS)).toBe(true);
  });
});

describe('controls that arrive after the tile is built (WCAG 4.1.2)', () => {
  it('the button role narrows to the header: no control inside a control', async () => {
    const body = document.createElement('div');
    const state = { entity_id: 'switch.kettle', state: 'on', attributes: {} };
    const ctx = { config: { entity_id: 'switch.kettle' }, state, states: { 'switch.kettle': state } };
    const { root, refs } = createTile(ctx, { body });
    expect(root.getAttribute('role')).toBe('button');

    body.append(el('button', { text: 'Dentist' }));
    await Promise.resolve();
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(root.getAttribute('role')).toBeNull();
    expect(root.getAttribute('tabindex')).toBeNull();
    expect(refs.header.getAttribute('role')).toBe('button');
    expect(refs.header.getAttribute('tabindex')).toBe('0');
    // Named by what it shows (WCAG 2.5.3), not a label that leaves its value out.
    expect(refs.header.getAttribute('aria-label')).toBeNull();
    // The tile's own updates follow the role.
    expect(refs.activator).toBe(refs.header);
    updateTile(root, refs, ctx);
    expect(refs.header.textContent).toMatch(/kettle/i);
    expect(refs.header.getAttribute('aria-label')).toBeNull();
    expect(root.getAttribute('aria-disabled')).toBeNull();
    expect(refs.header.getAttribute('aria-disabled')).toBe('false');
  });
});
