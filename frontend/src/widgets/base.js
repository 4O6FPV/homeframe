/**
 * Shared tile scaffolding for entity widgets.
 *
 * Every Tier-1 widget is a tile with an icon, a name, and a value, differing in
 * what sits underneath. Building that once means the touch target, the
 * unavailable treatment (FR-HA-9), and the action wiring (FR-W-5) are correct
 * everywhere by construction rather than by each widget remembering.
 */

import {
  attachGestures,
  defaultHoldAction,
  defaultTapAction,
  isReportOnly,
  runAction,
} from '../core/actions.js';
import { NAME, el, icon as iconEl, setText } from '../core/dom.js';
import { SHED_CLASS, keepFitted, overflowOf } from '../core/fit.js';
import { formatState, friendlyName, isActive, isMissing, isUnavailable, isolate } from '../core/format.js';
import { haAway, needsHouse } from '../core/health.js';
import { t } from '../core/i18n.js';
import { iconForEntity } from '../core/icons.js';
import { motionProfile } from '../core/motion.js';
import { rungOf } from '../core/rung.js';
import { houseGate } from '../pages/window-away.js';

/** What inside a card is a control of its own, apart from the card. */
const INNER_CONTROLS = 'button, a[href], input, select, textarea, [role="button"], [role="slider"]';

/**
 * Build a standard entity tile.
 *
 * One hidden vocabulary, two meanings, and they must not be conflated:
 * `[hidden]` is the WIDGET's intent (nothing to show, not supported, folded
 * away by count) and `.hd-shed` is the FIT pass's outcome (there was no room).
 * A selector that anchors a foot or stands a container down has to name both
 * — `:not([hidden]):not(.hd-shed)` — or a card the fit pass touched loses its
 * anchoring, which is how the media idle face came unstuck.
 *
 * @returns {{root: HTMLElement, refs: object}}
 */
export function createTile(
  ctx,
  {
    extraClass = null,
    body = null,
    icon = null,
    domain = null,
    onIconTap = null,
    // Controls that belong beside the name rather than under it. Passed in
    // rather than appended afterwards, because whether the header holds a
    // control decides where the accessible role goes — and appending after the
    // fact meant that decision was made against a header that was still empty.
    headerExtra = null,
    /* Whose tile this is (D20).
     *
     * `auto` — today's behavior, byte for byte: the entity comes off the
     * config, the availability treatment and the actions are wired, and the
     * accessible role lands on the innermost control-free element.
     *
     * `none` — the tile has no entity at all. The five hand-rolled roots
     * (`navigation`, `energy`, `media-center`, the music face, the recipes
     * face) each built a bare `.hd-tile` by hand for exactly one reason, and
     * `energy.js` wrote it down: "that helper is entity-shaped … a card with
     * no entity would render permanently unavailable through it". It is not
     * a preference. `isReportOnly('')` is false, `isMissing(null)` and
     * `isUnavailable(null)` are both true, so a subjectless tile through the
     * `auto` path comes out `role="button" tabindex="0" aria-disabled="true"`
     * wearing `is-missing is-unavailable` — an inert button on a card that is
     * working perfectly. `subject: 'none'` is what lets those five roots come
     * through here and pick up the measurement (the rung stamp, the fit pass,
     * the size container, the composing `_destroy`) that they have never had.
     */
    subject = 'auto',
    // A subjectless tile builds a header only when it asks for one; there is
    // no entity to name, so an empty header slot would be a reserved band
    // with nothing in it. The `auto` path always has a subject to announce.
    header: wantHeader = true,
    // A subjectless tile that is nonetheless pressable — `navigation` is the
    // whole card, and its <button> root is what this replaces. The role goes
    // on the ROOT: there is no entity, so there is no more-info to open and
    // nothing to narrow the role away from.
    role = null,
    onActivate = null,
    label = null,
  } = {},
) {
  if (subject === 'none') {
    return createSubjectlessTile(ctx, {
      extraClass, body, icon, domain, headerExtra, header: wantHeader, role, onActivate, label,
    });
  }
  const entityId = ctx.config?.entity_id ?? ctx.config?.entity ?? '';

  // The icon is the toggle where a card has one — the Hue idiom, and the reason
  // those cards need no button row. It is already the thing you recognize from
  // across the room, so making it the control adds no chrome whatsoever.
  const iconHolder = onIconTap
    ? el('button', {
        class: 'hd-tile__icon hd-tile__icon--tap',
        attrs: { type: 'button', 'aria-label': `Toggle ${isolate(friendlyName(ctx.state, ctx.config, entityId))}` },
        on: {
          click: (event) => {
            event.stopPropagation();
            onIconTap();
          },
          // The card body is a drag surface; a press that started on the icon
          // must not also become a drag.
          pointerdown: (event) => event.stopPropagation(),
        },
      })
    : el('div', { class: 'hd-tile__icon' });
  const nameNode = el('div', { class: 'hd-tile__name', attrs: { ...NAME } });
  // A state can be a name too: a zone, an input_select option.
  const valueNode = el('div', { class: 'hd-tile__value', attrs: { ...NAME } });

  const labels = el('div', {
    class: 'hd-tile__labels',
    children: [nameNode, valueNode],
  });
  const header = el('div', {
    class: 'hd-tile__header',
    children: [iconHolder, labels, headerExtra],
  });

  const root = el('div', {
    class: ['hd-tile', extraClass],
    // The entity's domain, so styling can be per-kind rather than uniform. A
    // light, a blind and a lock doing different jobs should not be three
    // identical white rectangles — color is the fastest way to tell them
    // apart from across a room, well before you have read any text.
    attrs: {
      'data-domain':
        domain ?? (entityId.includes('.') ? entityId.split('.')[0] : 'none'),
    },
    children: [header, body],
  });

  /* The composition switch, on every tile without exception (contract §4).
   *
   * The TYPE is declared here and the NAMES stay in the stylesheet, which is
   * the only split that is neutral on every root there is. An inline
   * `container-name` would beat the prominent sensor's runtime swap
   * (`.hd-tile--sensor.is-prominent { container: hd-sensor-prominent / size }`),
   * and a `.hd-tile { container-type: size }` in the sheet would reach the
   * five hand-rolled roots that never came through here — where a newly
   * size-contained box resolves its `cqw` caps against a different container
   * and contributes nothing to a `minmax()` row that is only `min-height`
   * tall. Declared per tile, only the tiles this function built are contained,
   * and the five roots join in batch 2. */
  root.style.setProperty('container-type', 'size');

  // WCAG 4.1.2 / axe `nested-interactive`: a control must not contain another
  // control. Some tiles (cover, floorplan) put real buttons in their body, and
  // making the whole tile role="button" as well hides those inner buttons from
  // assistive tech entirely — the screen reader announces one button where
  // there are four.
  //
  // Detected rather than declared per widget. A flag would be one more thing to
  // remember when a widget grows a button, and the failure mode is silent; the
  // DOM already knows the answer.
  const CONTROLS = 'button, a[href], input, select, textarea, [tabindex]';
  const bodyHasControls = Boolean(body?.querySelector?.(CONTROLS));
  // The icon circle is itself a control on cards that toggle from it — the Hue
  // idiom, and the reason those cards need no button row. Which means the
  // *header* can hold a control too, and making the header the activator would
  // put a button inside a button.
  const headerHasControls = Boolean(header.querySelector(CONTROLS));

  // Innermost thing that holds no control of its own. Tapping it still opens
  // more-info and holding it still opens the detail screen, and every real
  // button inside stays reachable to a screen reader.
  const activator = headerHasControls ? labels : bodyHasControls ? header : root;

  // A tile that cannot be commanded does not dress as a button.
  //
  // USER-REPORTED: "you shouldnt click a front door open/close that makes no
  // sense it should just status report". The tap itself is already inert for
  // these domains (`defaultTapAction`), but an inert button is arguably worse
  // than a wrong one — it invites the press and then absorbs it, which reads
  // as a broken panel rather than a deliberate read-only tile. So the role,
  // the tab stop and the press affordance all come off together, and the card
  // is marked so the stylesheet can drop the pointer cursor and active state.
  //
  // An author who *did* name an action on a sensor still gets the button: a
  // deliberate configuration is not the default guessing.
  const configured = ctx.actions ?? {};
  const named = (spec) => Boolean(spec && spec.action && spec.action !== 'none');
  const commandable =
    !isReportOnly(entityId) || named(configured.tap) || named(configured.hold);

  if (commandable) {
    activator.setAttribute('role', 'button');
    activator.setAttribute('tabindex', '0');
  } else {
    root.dataset.report = 'true';
    activator.setAttribute('role', 'group');
  }
  nameActivator(activator, labels, friendlyName(ctx.state, ctx.config, entityId));

  // Gestures go on the whole card; only the accessible *role* is narrowed.
  //
  // These are two different questions and conflating them broke the long press.
  // A screen reader must be told about one button rather than a button
  // containing three, so the role sits on the innermost control-free element.
  // But a finger does not care where the role is: holding a blinds card
  // anywhere has to open its members, and putting the gesture on that same
  // narrow element meant a hold only registered on the name text.
  //
  // Inner buttons stop propagation on click, so a tap on the icon toggles
  // without also firing the card's own tap action.
  const gestureHost = root;
  if (bodyHasControls || headerHasControls) root.classList.add('hd-tile--has-controls');
  // Body controls specifically, apart from the combined flag: the short-card
  // name clamp needs to know whether anything below the header wants the
  // room. An icon that toggles lives *in* the header and crowds nothing, so
  // the combined flag would take the second name line from every lock card
  // that never needed to give it up.
  if (bodyHasControls) root.classList.add('hd-tile--body-controls');
  // Controls that arrive after the tile is built (a calendar's events, a
  // people tile's faces, a glance's doors: their data comes later) would sit
  // inside a card that is itself a button, one control in another to a screen
  // reader and a keyboard (WCAG 4.1.2). When the first one comes, the role
  // narrows to the header, as it would have at build.
  if (activator === root && body && commandable && typeof MutationObserver === 'function') {
    const later = new MutationObserver(() => {
      if (!body.querySelector(CONTROLS)) return;
      later.disconnect();
      for (const name of ['role', 'tabindex', 'aria-label', 'aria-disabled']) {
        const value = root.getAttribute(name);
        if (value !== null) header.setAttribute(name, value);
        root.removeAttribute(name);
      }
      header._ctx = root._ctx;
      refs.activator = header;
      // A keyboard sitting on the card keeps its place, on the new activator.
      if (root.ownerDocument?.activeElement === root) header.focus({ preventScroll: true });
    });
    later.observe(body, { childList: true, subtree: true });
  }

  // A widget that knows its own icon says so. Otherwise a tile backed by
  // something other than an HA entity — a Frigate camera, a clock — falls
  // through entity-icon resolution to the unknown-entity glyph and shows a
  // question mark next to a perfectly working camera feed.
  const refs = { iconHolder, nameNode, valueNode, labels, entityId, body, header,
                 activator, gestureHost, iconOverride: icon };
  defineFoot(root, refs);
  // The live context lives on the element, not in a closure. A tile is
  // rendered once and updated thereafter, so a handler that captured the
  // render-time ctx would act on the state as it was at mount — which is
  // `null` for every widget, because the dashboard arrives before the first
  // state snapshot does.
  root._ctx = ctx;
  // Gestures read `_ctx` off the element they fire on, so the activator needs
  // its own reference when it is not the root.
  activator._ctx = ctx;
  wireActions(gestureHost, entityId);
  // The gesture layer reads `_ctx` off whatever it is attached to.
  gestureHost._ctx = ctx;
  collectCleanups(root);
  // Every tile, not only the ones that were caught overflowing. A card that
  // fits today is a card whose entity has not yet been renamed to something
  // long, whose group has not yet gained a member, whose panel has not yet
  // been moved to a profile with a bigger scale. The guarantee is worth more
  // than the twenty fixes, and it only costs a measurement.
  installFit(root, refs);
  updateTile(root, refs, ctx);
  return { root, refs };
}

/**
 * The foot slot: a fixed per-rung height (`--hd-tile-foot`), so the last line
 * of every card in a band sits on the same baseline by construction rather
 * than by each widget's content happening to agree.
 *
 * Lazy on purpose. An empty child appended to every tile is a flex item that
 * costs one `--hd-tile-gap` in all fifty of them and shows up in every
 * innerHTML pin the suite holds; created on first read, the tiles that never
 * ask are exactly as they were. Nothing asks yet — the media batch (D3) is
 * the first.
 */
function defineFoot(root, refs) {
  Object.defineProperty(refs, 'foot', {
    configurable: true,
    enumerable: false,
    get() {
      if (!refs._foot) {
        refs._foot = el('div', { class: 'hd-tile__foot' });
        root.append(refs._foot);
      }
      return refs._foot;
    },
  });
}

/**
 * A tile with no entity behind it (`subject: 'none'`, D20).
 *
 * Everything the entity decides is skipped — the id, the availability
 * treatment, the action wiring, the narrowed role — and everything the BOX
 * decides is kept, which is the entire point: the size container, the rung
 * stamp, the fit pass and the composing `_destroy` reach a card that has
 * never had them. `data-domain` is written explicitly rather than derived
 * from an id that does not exist.
 *
 * A header is built only on request, and then it is the header grammar the
 * rest of the system already reads: the icon circle, then `.hd-tile__labels`
 * holding the name. There is no value node, because there is no state to
 * say — the caller's body is the card's content.
 */
function createSubjectlessTile(
  ctx,
  { extraClass, body, icon, domain, headerExtra, header: wantHeader, role, onActivate, label },
) {
  const iconHolder = wantHeader && icon
    ? el('div', { class: 'hd-tile__icon', children: [iconEl(icon, { size: 28 })] })
    : null;
  const nameNode = wantHeader ? el('div', { class: 'hd-tile__name', attrs: { ...NAME } }) : null;
  const labels = wantHeader ? el('div', { class: 'hd-tile__labels', children: [nameNode] }) : null;
  const header = wantHeader
    ? el('div', { class: 'hd-tile__header', children: [iconHolder, labels, headerExtra] })
    : null;

  const root = el('div', {
    class: ['hd-tile', extraClass],
    attrs: { 'data-domain': domain ?? 'none' },
    children: [header, body],
  });
  // The composition switch, on every tile without exception (contract §4) —
  // and these five roots are the ones it never reached.
  root.style.setProperty('container-type', 'size');

  if (role === 'button' && typeof onActivate === 'function') {
    root.setAttribute('role', 'button');
    root.setAttribute('tabindex', '0');
    if (label) root.setAttribute('aria-label', label);
    root.addEventListener('click', onActivate);
    // A <div role="button"> gets no synthetic click from Enter or Space; the
    // <button> root this replaces did, and losing it would make the card
    // unreachable from a keyboard.
    root.addEventListener('keydown', (event) => {
      if (event.key !== 'Enter' && event.key !== ' ') return;
      event.preventDefault();
      onActivate(event);
    });
  }

  const refs = {
    iconHolder, nameNode, valueNode: null, labels, entityId: '', body, header,
    activator: null, gestureHost: null, iconOverride: icon,
  };
  defineFoot(root, refs);
  root._ctx = ctx;
  collectCleanups(root);
  installFit(root, refs);
  return { root, refs };
}

/**
 * Make `root._destroy = fn` *register* a cleanup rather than replace one.
 *
 * The renderer calls a single `_destroy` per element, and a dozen widgets
 * already own that property to clear their own timers and subscriptions. The
 * tile now has cleanup of its own (a ResizeObserver), and the first widget to
 * write `root._destroy = …` after `createTile` returned would have thrown it
 * away — silently, and only on unmount, which is the least observable moment
 * there is.
 *
 * Composing at the property rather than asking every widget to remember means
 * a widget written tomorrow cannot get this wrong.
 */
function collectCleanups(root) {
  const cleanups = [];
  Object.defineProperty(root, '_destroy', {
    configurable: true,
    get: () => () => {
      for (const fn of cleanups.splice(0)) {
        try { fn(); } catch { /* one broken teardown must not strand the rest */ }
      }
    },
    set: (fn) => { if (typeof fn === 'function') cleanups.push(fn); },
  });
}

/**
 * Stamp the rung, width class and shape bit of the box the pass measured.
 *
 * Nothing is stamped when the box cannot be measured — an unlaid tile, a tab
 * that is not showing, jsdom — or when the tile has left the grid (the
 * expanded camera is `position: fixed` and measures against the viewport).
 * The last honest stamp is kept instead: a guessed rung is worse than a stale
 * one, because CSS would compose on it.
 *
 * Written only when it changes, so a steady board invalidates no style.
 */
function stampRung(root, box) {
  const r = box && !box.fixed ? rungOf(box) : null;
  if (!r) return;
  const changed = root.dataset.rung !== r.rung;
  if (root.dataset.rung !== r.rung) root.dataset.rung = r.rung;
  if (root.dataset.width !== r.width) root.dataset.width = r.width;
  if (root.dataset.shape !== r.shape) root.dataset.shape = r.shape;
  // A widget whose TEXT depends on its rung — the group moves its
  // percentage into the header at `strip`, because the figure that carried
  // it is gone — needs to hear. The stamp runs before the ladder and before
  // `_fitPlan`, so the hook sees the box the tile was GIVEN.
  if (changed) root._onRung?.(r);
}

/**
 * Install the fit pass on a tile.
 *
 * The shared rungs live here so every tile has them whether or not its widget
 * thought about fitting: the circle and the type step down (`tight`), and if
 * that is still not enough the card collapses to name-and-state (`minimal`)
 * with its body hidden. A widget contributes the middle of that ladder — the
 * rows, the forecast, the arc — through `root._fitPlan`.
 */
function installFit(root, refs) {
  const reset = () => {
    delete root.dataset.shed;
    refs.body?.classList.remove(SHED_CLASS);
  };

  const fit = keepFitted(root, (box) => {
    // The rung first, from the pass's one measurement, before the ladder
    // touches anything: the stamp describes the box the tile was GIVEN, not
    // the box left after shedding, so it is the same number the matrix
    // re-derives from the same measurement.
    stampRung(root, box);
    reset();
    const plan = root._fitPlan?.() ?? {};
    // Regions that clip on their own.
    //
    // A card whose body scrolls or hides its own overflow absorbs the pressure:
    // the tile measures as fitting while the forecast inside it is sliced
    // through the middle. Those regions name themselves in the plan, and the
    // measure becomes the worst answer anywhere in the card rather than the
    // most flattering one.
    /* A card's own body is a measured region unless the widget says otherwise.
     *
     * `.hd-tile` children carry `min-height: 0` and most bodies clip, so a body
     * absorbs its own overflow and the tile's `scrollHeight` never sees it —
     * the card measures as fitting while its content sits past the body's edge.
     * The media and weather widgets each hit this and each fixed it locally by
     * naming `regions: [body]`; every widget that did not think of it kept the
     * hole. The kitchen's Car card is the latest: a second reading rendered
     * outside the card on all six tabs, with a fit plan that lists that very
     * line as sheddable and a pass that was told there was nothing to shed.
     *
     * Defaulting it here closes the class rather than the instance. A widget
     * with a genuinely different measure still names its own regions and wins.
     *
     * A region that *scrolls* is exempt: content past the bottom of a scroller
     * is reachable by design, and shedding it would be the card deleting rows
     * you could simply have scrolled to. */
    const scrolls = (node) => {
      const flow = typeof getComputedStyle === 'function' ? getComputedStyle(node) : null;
      return Boolean(flow && /(auto|scroll)/.test(`${flow.overflowY}${flow.overflowX}`));
    };
    const regions = (plan.regions ?? (refs.body ? [refs.body] : []))
      .filter((node) => node && !scrolls(node));
    const overflow = regions.length
      ? (box) => Math.max(overflowOf(box), ...regions.map(overflowOf))
      : undefined;
    /* `tight` is a HEADER rung, and a card with no header on show must not
     * take it (D23).
     *
     * Everything `data-shed='tight'` does lives in the header: it fixes
     * `--hd-tile-icon`, steps `.hd-tile__name` and `.hd-tile__value` back to
     * their resting sizes, and shrinks `.hd-tile__icon svg`
     * (`runtime/css/tile/shed.css:29-47`). A glance blanks its tile header at
     * render, so on that card the step changes not one pixel — and it still
     * writes `data-shed`, which the matrix reads as the card wearing a
     * different face. Measured: the desk's dh_locks stood `tight` at 4.83em
     * with the bar up and normal at 5.95em with it gone, both on the same
     * `strip` rung, and V19 called it a face flip on three pages.
     *
     * The guard is keyed on a fact the DOM already holds rather than on a
     * per-widget flag, and it is the exact mirror of the one in `onMinimal`
     * below: any widget that hides its tile header stops being flipped by a
     * step that can only shrink header parts. */
    const headerOnShow = Boolean(refs.header) && !refs.header.hidden;
    return {
      overflow,
      // Listed first, so it is the first thing given up: stepping a 211px
      // circle down to 119px is free, and dropping the forecast is not.
      steps: [
        ...(headerOnShow ? [{ tier: 'decorative', apply: (shed) => {
          if (shed) root.dataset.shed = 'tight'; else delete root.dataset.shed;
        } }] : []),
        ...(plan.steps ?? []),
      ],
      counter: plan.counter,
      onMinimal: () => {
        root.dataset.shed = 'minimal';
        // The body is what the card was *about*; at this size there is no room
        // for it, and half of it is worth less than none. The header still
        // says which thing this is and what it is doing.
        //
        // Unless the widget hid its own header — the glance draws its title
        // inside the body and blanks the tile header at render. For those
        // tiles the body IS the only face, and hiding it here left a card
        // with nothing on it at all (the h=1 strips on the tablet and desk
        // boards rendered as empty rectangles). A card that sheds must still
        // say something true; an empty card says nothing.
        // `refs.header && …`, not `!refs.header?.hidden`: a tile with NO
        // header at all (`subject: 'none'`) reads `undefined` there, which
        // negates to true, and the card would shed the only thing it has.
        if (refs.header && !refs.header.hidden) refs.body?.classList.add(SHED_CLASS);
        plan.onMinimal?.();
      },
    };
  });

  root._fit = fit;
  root._destroy = () => fit.destroy();
}

/**
 * What "unavailable" means for this tile.
 *
 * A tile backed by a *list* of entities (people, group lights, blinds) has no
 * singular `ctx.state`, and `isUnavailable(null)` is true — so a People card
 * showing live "1 of 2 home" data rendered dimmed, aria-disabled, with dead
 * taps. For those tiles the members are the truth: unavailable only when every
 * member that resolves is unavailable, missing only when none resolve at all.
 * A tile with its own state keeps the singular semantics untouched.
 */
export function tileAvailability(ctx) {
  const state = ctx?.state ?? null;
  if (state === null) {
    const ids = [];
    for (const key of ['entities', 'entity_ids']) {
      const value = ctx?.config?.[key];
      if (Array.isArray(value)) ids.push(...value.filter((v) => typeof v === 'string'));
    }
    if (ids.length) {
      const resolved = ids.map((id) => ctx.states?.[id]).filter((s) => s != null);
      return {
        missing: resolved.length === 0,
        unavailable: resolved.length > 0 && resolved.every((s) => isUnavailable(s)),
      };
    }
  }
  return { missing: isMissing(state), unavailable: isUnavailable(state) };
}

/**
 * Whether this tile is held because Home Assistant is away (#151, #178): it
 * names an entity of Home Assistant's, and Home Assistant has been unreachable
 * for the pill's wait (core/health.js). Homeframe's own calendars, lists and
 * weather, and a tile with no entity, are never held.
 */
export function tileHouseAway(ctx, entityId = null) {
  if (!haAway()) return false;
  // The tile's own entity and its members: not every entity its config names
  // (Watch browses through one, and searches and requests without it).
  const ids = [entityId];
  for (const key of ['entities', 'entity_ids']) {
    const value = ctx?.config?.[key];
    if (Array.isArray(value)) ids.push(...value);
  }
  return needsHouse(ids);
}

/**
 * Name a tile's activator.
 *
 * A button is named by what it shows: the name and value lines ("Kitchen lights
 * On"), and on a card that is the button whatever else it shows (the weather's
 * "Outside Sunny 12°"). A label of the entity's name alone left the visible
 * value out of it, and WCAG 2.5.3 (Label in Name; axe `label-content-name-mismatch`)
 * wants the name to contain the visible text, so a voice user can say what they
 * see. A report-only tile is a group, which takes no name from its content: the
 * entity's name labels it.
 */
function nameActivator(activator, labels, name) {
  if (activator.getAttribute('role') === 'button') activator.removeAttribute('aria-label');
  else activator.setAttribute('aria-label', name);
}

/** Apply state to an existing tile — the in-place update path (§7½). */
export function updateTile(root, refs, ctx) {
  root._ctx = ctx;
  const { state, config } = ctx;
  const entityId = refs.entityId;

  setText(refs.nameNode, friendlyName(state, config, entityId));
  // A widget that composes its own value line keeps it. The group tile builds
  // "6 of 6 on · 74%" out of spans so the percentage can be tweened, and a
  // generic write here would empty that on every update — leaving the tween
  // animating nodes that are no longer in the document.
  if (!refs.ownsValue) setText(refs.valueNode, formatState(state));

  // How loudly this value deserves to be said.
  //
  // A tall tile promotes its value to display size, which is right for "24%"
  // and wrong for "Clear": the kitchen occupancy sensor ended up the single
  // loudest thing on the page, in 40px light type, announcing that nothing was
  // happening. A page where everything shouts has no entry point, and the
  // thing shouting loudest should not be the thing that matters least.
  //
  // A measurement is a number you came to read. A binary state is a fact you
  // came to check. They are not the same size.
  root.dataset.value = valueKind(state);

  const iconPath = refs.iconOverride ?? iconForEntity(entityId, state, config);
  // The identity a glyph is tracked by. The outline set's values are
  // `{ d, stroke }` objects, and a stringified object is '[object Object]'
  // for every one of them — which would make every glyph "the same" and the
  // swap moment unreachable. The path data is the identity either way.
  const iconKey = typeof iconPath === 'string' ? iconPath : iconPath?.d ?? '';
  const existing = refs.iconHolder.firstChild;
  if (!existing || refs.iconHolder.dataset.path !== iconKey) {
    // On the icon-first cards the glyph *is* the state — the padlock opens,
    // the garage door rises — so a glyph swap is a state change worth a
    // moment: `data-swap` selects a one-shot entrance for the fresh <svg>
    // (#113). Only on a swap, never on first paint (a board arriving is not a
    // change), and only where the motion profile has transforms to spend —
    // the low tier and reduced motion get the instant swap they were
    // promised, and skip even the attribute write.
    if (existing && motionProfile().transforms) {
      refs.iconHolder.dataset.swap = 'true';
    } else {
      delete refs.iconHolder.dataset.swap;
    }
    refs.iconHolder.replaceChildren(iconEl(iconPath, { size: 28 }));
    refs.iconHolder.dataset.path = iconKey;
  }

  const availability = tileAvailability(ctx);
  root.classList.toggle('is-active', isActive(state));
  root.classList.toggle('is-unavailable', availability.unavailable);
  root.classList.toggle('is-missing', availability.missing);

  // The raw state as data, so the stylesheet can color by it — a lock reads
  // red locked and green unlocked without a class per domain per state.
  if (state?.state) {
    root.dataset.state = state.state;
  } else {
    delete root.dataset.state;
  }

  // FR-HA-9: an unavailable entity shows an unavailable state, and its
  // controls stop responding rather than firing calls into the void.
  // Home Assistant away: the same treatment, with the reason in words under
  // the value (not color alone), gone again when Home Assistant is back. The
  // line exists only while it is needed, so a tile is otherwise as it was.
  const away = tileHouseAway(ctx, entityId);
  root.classList.toggle('is-house-away', away);
  if (away && refs.labels) {
    refs.awayNode ??= el('div', { class: 'hd-tile__away' });
    setText(refs.awayNode, t('house.away'));
    if (refs.awayNode.parentNode !== refs.labels) refs.labels.append(refs.awayNode);
  } else {
    refs.awayNode?.remove();
  }
  // The buttons inside the card too (an icon that toggles, a row of chips, a
  // slider): marked disabled, described by the reason, and a press on one says
  // why (pages/window-away.js). The card's own press is `wireActions`'.
  if (away && !refs.houseGate && refs.awayNode) {
    refs.houseGate = houseGate(root, {
      reason: refs.awayNode,
      say: (text) => root._ctx?.notify?.(text, 'info'),
      needs: () => tileHouseAway(root._ctx, entityId),
      skip: (target) => {
        const control = target.closest(INNER_CONTROLS);
        return !control || control === root || control === (refs.activator ?? root) || !root.contains(control);
      },
    });
  }
  refs.houseGate?.paint();
  const activator = refs.activator ?? root;
  activator._ctx = ctx;
  activator.setAttribute('aria-disabled', availability.unavailable || away ? 'true' : 'false');
  nameActivator(activator, refs.labels, friendlyName(state, config, entityId));

  // What changed may be how much room the content wants — a name that grew a
  // word, a group that gained a member, a sensor whose value went from "on" to
  // "1,024 W". Re-measuring here means a widget gets the guarantee by calling
  // the update path it already calls, rather than by remembering to ask.
  root._fit?.reflow();
}

/**
 * Wire tap/hold/double-tap onto an element.
 *
 * Reads `element._ctx` at *event* time rather than closing over a context, so
 * an action always sees current state. Action config itself is dashboard
 * configuration and cannot change while mounted, so it is safe to read once —
 * and `attachGestures` needs to know about double-tap up front anyway, since
 * its presence is what decides whether a tap waits.
 */
export function wireActions(element, entityId) {
  const actions = element._ctx?.actions ?? {};
  const hasDoubleTap = actions.double_tap && actions.double_tap.action !== 'none';
  const live = () => element._ctx;
  // Home Assistant away: a press is answered with the reason, and goes nowhere.
  const held = (ctx) => {
    if (!tileHouseAway(ctx, entityId)) return false;
    ctx.notify?.(t('house.away'), 'info');
    return true;
  };

  return attachGestures(element, {
    onTap: () => {
      const ctx = live();
      if (!ctx || held(ctx)) return;
      // An unavailable entity never fires control calls into the void
      // (FR-HA-9) — but it used to swallow the tap outright, and a press
      // that is absorbed with zero feedback reads as a broken panel rather
      // than a broken entity. The tap opens more-info instead, which is the
      // one screen that says *why* it is unavailable.
      const tap = ctx.actions?.tap ?? defaultTapAction(entityId);
      if (tileAvailability(ctx).unavailable && tap.action !== 'more-info') {
        runAction({ action: 'more-info' }, ctx, entityId);
        return;
      }
      runAction(tap, ctx, entityId);
    },
    onHold: () => {
      const ctx = live();
      if (ctx && !held(ctx)) runAction(ctx.actions?.hold ?? defaultHoldAction(entityId), ctx, entityId);
    },
    onDoubleTap: hasDoubleTap
      ? () => {
          const ctx = live();
          if (ctx && !held(ctx)) runAction(ctx.actions.double_tap, ctx, entityId);
        }
      : undefined,
  });
}

/**
 * `number` | `binary` | `text` — what kind of thing this entity's state is.
 *
 * Domain rather than content where it can be: a switch reading "on" and a
 * binary sensor reading "Detected" are the same kind of fact whatever words
 * they use, and a sensor reading "72.4" is a different kind whatever domain it
 * came from.
 */
function valueKind(state) {
  if (!state) return 'text';
  const raw = state.state;
  if (raw !== '' && raw !== null && !Number.isNaN(Number(raw))) return 'number';
  const domain = String(state.entity_id ?? '').split('.')[0];
  if (BINARY_DOMAINS.has(domain)) return 'binary';
  return 'text';
}

/** Domains whose state is a yes/no, whatever words it is spelled with. */
const BINARY_DOMAINS = new Set([
  'binary_sensor', 'switch', 'input_boolean', 'lock', 'cover', 'person',
  'device_tracker', 'automation', 'script', 'schedule', 'update',
]);

/** A labeled placeholder for a widget that cannot render (FR-HA-9). */
export function brokenWidget(message, detail) {
  return el('div', {
    class: ['hd-tile', 'hd-tile--broken'],
    attrs: { role: 'note' },
    children: [
      el('div', { class: 'hd-tile__name', text: message }),
      detail ? el('div', { class: 'hd-tile__value', text: detail }) : null,
    ],
  });
}

/**
 * The states a control wears while it works — the three a touch panel tends
 * to forget.
 *
 * A chip or strip button on a tile had a default, a press and a focus ring,
 * and nothing between the tap and the state change arriving over the socket:
 * a "10 min" chip pressed on a slow evening looked exactly like one that was
 * never pressed, so people pressed it again. `aria-busy` marks the round
 * trip (the stylesheet dims the control and holds its press); `data-result`
 * names how it ended for a moment — `ok` a quiet success ring that fades,
 * `error` the alert ring, beside the toast the caller already raises. The
 * attributes are the whole contract; the stylesheet reads them on every
 * `.hd-btn`, `.hd-iconbtn` and chip in the tile family, so a control gets
 * all eight states by routing its call through here.
 *
 * Never rethrows and never swallows: the promise is handed back as given, so
 * a caller's own `.catch` (the notify) still runs.
 */
export function trackPress(control, promise) {
  if (!control || !promise || typeof promise.then !== 'function') return promise;
  control.setAttribute('aria-busy', 'true');
  delete control.dataset.result;
  const settle = (result) => {
    control.removeAttribute('aria-busy');
    control.dataset.result = result;
    const ours = Symbol('result');
    control._pressResult = ours;
    setTimeout(() => {
      if (control._pressResult === ours) delete control.dataset.result;
    }, result === 'ok' ? 1200 : 1800);
  };
  promise.then(() => settle('ok'), () => settle('error'));
  return promise;
}

/**
 * The D grammar's shared instrument furniture, built in one place so the
 * component-name census sees one owner. The hint is the hold's doorway,
 * named; the figure is the one display number and its one-line manual.
 */
export function tileHint(text) {
  return el('div', { class: 'hd-tile__hint', text });
}

/** The instrument's one-line manual, alone (the timer pairs it with its own
 *  tweened countdown rather than the shared big figure). */
export function instCaption(text = '') {
  return el('span', { class: 'hd-inst__cap', text });
}

export function instFigure(extraClass = null) {
  const big = el('span', { class: ['hd-inst__big', 'hd-figure'] });
  const cap = el('span', { class: 'hd-inst__cap' });
  const figure = el('div', { class: extraClass ? ['hd-inst__figure', extraClass] : 'hd-inst__figure',
    children: [big, cap] });
  return { figure, big, cap };
}

