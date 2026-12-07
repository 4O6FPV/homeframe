/**
 * Group control — the D grammar's *instrument*.
 *
 * Six blinds as six identical tiles is six tiles of repetition to do the one
 * thing you actually want ("close them all"), and no way to do it in one
 * gesture. This tile inverts that: the group is the primary control, and the
 * individual entities are one long-press away for when you genuinely need one.
 *
 * The face is deliberately glanceable and nothing more (owner: "I don't need
 * to see the status of every blind on the blinds view — it's too busy"): a
 * name, a count, one big average figure, and a track. The roster and the
 * per-member segment bars that used to live here moved behind the hold, which
 * is where nuanced work belongs.
 *
 * Three gestures, no chrome:
 *   tap   — toggle everything (any on → all off; covers honor travel limits)
 *   drag  — move the *average*, carrying every member with it **relatively**:
 *           0% and 100% at average 50 dragged to 60 leaves the full one full
 *           and lifts the dark one to 10. The face drag never flattens the
 *           differences the hold screen exists to manage.
 *   hold  — the group's own screen: master dial, every member, the scenes.
 */

import { NAME, el, icon as iconEl, setText } from '../core/dom.js';
import { memberBrightnessCalls } from '../core/effects.js';
import { tweenNumber } from '../core/tween.js';
import { entityList, formatState, friendlyName, isActive, isUnavailable } from '../core/format.js';
import { haAway } from '../core/health.js';
import { t } from '../core/i18n.js';
import { iconForEntity, ICONS } from '../core/icons.js';
import {
  groupCloseCalls, groupOpenCalls, loadCoverLimits, memberPositionCalls,
} from '../core/covers.js';
import { groupAverage, groupLevels, lightLeaves, relativeTargets } from '../core/levels.js';
import { attachDragLevel } from '../core/dragcontrol.js';
import { openGroupDetail } from '../detail/group.js';
import { openLightDetail } from '../detail/light.js';
import { createTile, instFigure, tileHint, updateTile } from './base.js';
import { Measure } from '../parts/viz.js';

/** What "operate the whole group" means, per domain. */
const GROUP_ACTIONS = {
  cover: {
    icon: ICONS.blinds ?? ICONS.window,
    positional: true,
    openState: (state) => isActive(state),
  },
  light: {
    icon: ICONS.lightbulb ?? ICONS.light,
    positional: true,
    openState: (state) => isActive(state),
  },
  switch: {
    icon: ICONS.toggle ?? ICONS.power,
    positional: false,
    openState: (state) => isActive(state),
  },
};

/**
 * The domain this tile operates.
 *
 * The server resolves a group reference and tells us its domain, because it is
 * the only side that can see a nested group's members. Sniffing the entity ids
 * stays as the fallback, so a hand-written list still works.
 */
function domainFor(config, entityIds) {
  return config?.group_domain ?? domainOf(entityIds);
}

function domainOf(entityIds) {
  const first = entityIds.find((id) => typeof id === 'string' && id.includes('.'));
  return first ? first.split('.')[0] : '';
}

/** Kept as a named export for this module's tests; the logic is shared with
 *  the other multi-entity widgets so they cannot drift apart. */
export function normaliseEntities(config) {
  return entityList(config);
}

/**
 * Aggregate the group into the numbers the tile shows.
 *
 * Unavailable entities are counted separately rather than folded into "off":
 * a blind that is unreachable is not a blind that is closed, and a summary
 * that says "0 of 6 open" when five are simply unreachable would send someone
 * to check the wrong thing.
 *
 * `position` is the shared group average (`core/levels.js`): an off member
 * counts as zero, because two lights — one dark, one full — are "at 50%" in
 * the owner's arithmetic, and this same number is what the drag moves. The
 * card and the hold screen read the same helper, so they can never disagree.
 */
export function summarise(entityIds, states, spec) {
  let open = 0;
  let unavailable = 0;

  for (const entityId of entityIds) {
    const state = states?.[entityId];
    if (!state || isUnavailable(state)) {
      unavailable += 1;
      continue;
    }
    if (spec?.openState?.(state)) open += 1;
  }

  const known = entityIds.length - unavailable;
  return {
    total: entityIds.length,
    open,
    unavailable,
    known,
    position: groupAverage(groupLevels(entityIds, states)),
  };
}

export function summaryText(summary, { position = null, domain = null, away = false } = {}) {
  return summaryParts(summary, { position, domain, away }).join(' · ');
}

/**
 * The state word a domain actually uses.
 *
 * "0 of 4 on" for a safety strip is the panel speaking switch about locks: it
 * takes a beat to work out that "0 on" is the *good* news, which is exactly
 * the beat a glance layer does not have. Locks and openings say secured or
 * name what is not; the reading is the same direction as the hue.
 */
function securityParts(summary) {
  const openCount = summary.open;
  const parts = [openCount === 0
    ? 'All secure'
    : `${openCount} open`];
  return parts;
}

export function summaryParts(summary, { position = null, domain = null, away = false } = {}) {
  if (!summary.total) return ['No entities'];
  if (summary.unavailable === summary.total) return ['All unavailable'];
  if (domain === 'lock' || domain === 'binary_sensor') {
    // Home Assistant away: the count is from before, and "All secure" is a claim
    // nobody can make now (#180). Unknown, until it is back.
    if (away) return [t('house.unknown')];
    const parts = securityParts(summary);
    if (summary.unavailable) parts.push(`${summary.unavailable} unavailable`);
    return parts;
  }
  // Covers open, they do not switch on. "2 of 3 on · 58% open" was the card
  // using two vocabularies for one blind in a single line — and "on" is the
  // wrong half, because the number after it is already saying open. Same rule
  // as the untappable door: a domain is described in the words it uses.
  const parts = [`${summary.open} of ${summary.known} ${domain === 'cover' ? 'open' : 'on'}`];
  // The level joins the count only on faces that do not carry the big figure
  // (the D face says the number once, large). A cover's 100% adds nothing —
  // "3 of 3 open" is already the whole fact.
  if (position !== null && summary.open > 0) {
    const value = Math.round(position);
    if (domain !== 'cover') {
      parts.push(`${value}%`);
    } else if (value < 100) {
      parts.push(`${value}%`);
    }
  }
  if (summary.unavailable) parts.push(`${summary.unavailable} unavailable`);
  return parts;
}

/** Whether this summary's second part is the tweenable percentage. */
function hasPosition(summary, position) {
  return summary.total > 0
    && summary.unavailable !== summary.total
    && position !== null
    && summary.open > 0;
}

/**
 * The caption under the figure — the face's whole manual, in one quiet line.
 * It names the *next* tap ("tap: all off" while anything is on), because a
 * label that says what the control will do beats one that says what it did.
 */
export function captionFor(domain, stats, { canDrag = true } = {}) {
  const verb = domain === 'cover'
    ? (stats.open > 0 ? 'tap: close all' : 'tap: open all')
    : (stats.open > 0 ? 'tap: all off' : 'tap: all on');
  return canDrag ? `${verb} · drag: move all` : verb;
}

export default {
  type: 'entity-group',
  displayName: 'Group control',
  category: 'system',
  defaultSize: { w: 6, h: 4 },
  minSize: { w: 3, h: 3 },

  configSchema: [
    // A group reference first, because it is the answer nine times in ten: the
    // same "kitchen lights" appears on three panels, and as a per-widget entity
    // list that is three copies that drift apart. The explicit list stays for
    // the one-off — a card holding two lights that are not a group anywhere
    // else — and for dashboards written before groups existed.
    { key: 'group_id', type: 'group', label: 'Group' },
    { key: 'entity_ids', type: 'entity-list', label: 'Entities (if no group)' },
    { key: 'name', type: 'text', label: 'Title', default: 'Group' },
    { key: 'show_position', type: 'boolean', label: 'Group position control',
      default: true },
    { key: 'show_individual', type: 'boolean', label: 'Long-press for individual control',
      default: true },
    // The room's scene presets, offered inside the long-press screen rather
    // than as their own board card — a 7in panel's rows are too dear for
    // buttons used a few times a day (#122).
    { key: 'scenes', type: 'entity-list', label: 'Scenes (in the long-press screen)' },
  ],

  render(ctx) {
    // Fetched, not awaited: the card draws immediately and the limits arrive a
    // moment later. Before they do a blind reads on its full scale, which is
    // simply the behavior without the feature.
    loadCoverLimits();
    const entityIds = normaliseEntities(ctx.config);
    const domain = domainFor(ctx.config, entityIds);
    const spec = GROUP_ACTIONS[domain] ?? GROUP_ACTIONS.switch;

    const live = () => root._ctx ?? ctx;
    const send = (service, data, target) =>
      live()
        .callService(domain, service, { target: { entity_id: target }, serviceData: data })
        .catch((error) => live().notify?.(error?.message ?? 'Group command failed', 'error'));

    const callAll = (service, data = {}) => {
      const target = normaliseEntities(live().config);
      if (!target.length) return;
      // One call with every entity in the target, not N calls: Home Assistant
      // fans it out itself, and N calls would arrive staggered and make the
      // blinds move like a wave.
      send(service, data, target);
    };

    /** Run a batch of [service, data, ids] calls — the fan-out helpers' shape. */
    const callBatch = (calls) => {
      for (const [service, data, ids] of calls) send(service, data, ids);
    };

    /* The face: one big average figure with its caption, a track that carries
     * the same number as a length, and the hold's only affordance — a quiet
     * "hold for each" hint. Nothing per-member: the roster and the segment
     * bars moved behind the hold, where nuanced work belongs. */
    const { figure, big: pct, cap: caption } = instFigure('hd-group__figure');
    const fill = el('div', { class: 'hd-group__fill' });
    const track = el('div', { class: 'hd-group__track', children: [fill] });
    const hint = tileHint('hold for each');
    hint.hidden = ctx.config?.show_individual === false;
    // The same level as the theme's other drawings of it (parts/viz.js):
    // hidden unless a theme's data-viz asks for a ring, the figure or a dial.
    const measure = Measure();
    const body = el('div', { class: 'hd-group', children: [figure, track] });

    /* What "toggle the whole group" means — the grammar's Level 0: tap
     * toggles all members. Any open, close them; none, open them. Covers go
     * through their travel limits the way every other cover command does. */
    const groupToggle = () => {
      const stats = summarise(normaliseEntities(live().config), live().states, spec);
      if (domain === 'cover') {
        return callBatch((stats.open > 0 ? groupCloseCalls : groupOpenCalls)(
          normaliseEntities(live().config),
        ));
      }
      callAll(stats.open > 0 ? 'turn_off' : 'turn_on');
    };

    const { root, refs } = createTile(ctx, {
      extraClass: 'hd-tile--group',
      body,
      icon: spec.icon,
      domain,
      // Tap the circle to toggle the whole group — a bonus target you can aim
      // for from across the room; the card's own tap runs the same toggle.
      onIconTap: groupToggle,
    });
    // Rides the context (like openGroupSheet) so `runAction` can reach it
    // without importing this module.
    root._groupToggle = groupToggle;
    // The tile's child, like the hint: drawn over the card's corner, outside
    // the body the fit pass measures.
    root.append(measure.root);
    // The hint is the tile's child, not the body's: it anchors to the card's
    // top-right corner, and a body child drawn above the body's own top edge
    // reads as upward overflow to the fit pass — which shed the whole face.
    root.append(hint);

    // Drag the card to move the whole group *relatively*. Horizontal, along
    // the same axis as the track the eye is reading, and commit-on-release
    // only: a relative move is one call per distinct landing spot, and
    // streaming that during a drag would multiply into the panel's
    // service-call budget (60/min) — a four-lamp drag streamed at 150ms
    // would spend it in seconds. The preview is local and instant; the house
    // hears one result.
    if (spec.positional && ctx.config?.show_position !== false) {
      const drag = attachDragLevel(root, {
        axis: 'horizontal',
        stream: false,
        // Never on a phone. A held board scrolls, and a face drag that shares
        // an axis with a page gesture sets every light in the room during an
        // ordinary swipe. The master dial in the hold sheet is where a phone
        // moves the level; walls keep the face drag — they don't scroll.
        enabled: () =>
          normaliseEntities(live().config).length > 0 &&
          !root.closest?.('.hd-canvas[data-held]'),
        read: () =>
          groupAverage(groupLevels(normaliseEntities(live().config), live().states)) ?? 0,
        onPreview: (percent) => paintLevel(root._refs, percent),
        onCommit: (percent) => {
          const ids = normaliseEntities(live().config);
          // Lights: the member lights, and only the lit ones move.
          const light = domain === 'light';
          const members = light ? lightLeaves(ids, live().states) : ids;
          const targets = relativeTargets(groupLevels(members, live().states), percent, { litOnly: light });
          if (!targets.length) return;
          if (domain === 'cover') return callBatch(memberPositionCalls(targets));
          if (domain === 'light') {
            return callBatch(memberBrightnessCalls(targets, live().states));
          }
          // Only cover and light are marked positional today; a new positional
          // domain must bring its own member-level fan-out — failing safe here
          // beats guessing a service name.
        },
      });
      root._dragging = () => drag.dragging;
    }

    // Long-press opens the group's detail screen: the master level above,
    // every member below with its own slider. The group is what you want nine
    // times out of ten; the tenth is "that one blind", and a press keeps it one
    // gesture away without spending nine tiles on it.
    //
    // Routed through the tile's existing hold gesture rather than a second
    // listener: `attachGestures` already distinguishes a hold from a tap and
    // from a drag, and a competing handler would fire on both.
    if (ctx.config?.show_individual !== false) {
      root._openSheet = () => {
        const now = root._ctx ?? ctx;
        openGroupDetail(
          {
            name: now.config?.name ?? 'Group',
            entityIds: normaliseEntities(now.config),
            domain,
            // The room's presets, offered where the lights are worked (#122).
            scenes: Array.isArray(now.config?.scenes) ? now.config.scenes : [],
            // The card itself, so the screen grows out of what was touched.
            origin: root,
            // From a member row straight into that one thing's own screen —
            // the light's color and effects if it is a light, and the generic
            // more-info dialog otherwise.
            onOpenMember: (entityId) =>
              entityId.startsWith('light.')
                ? openLightDetail(entityId, root._ctx ?? ctx)
                : (root._ctx ?? ctx).openMoreInfo?.(entityId),
          },
          now,
        );
      };
    }
    // This tile composes its own state line out of spans so the count can be
    // tweened; `updateTile` must not write over it.
    root._refs = { ...refs, pct, caption, figure, track, fill, hint, measure,
      spec, domain, entityIds, ownsValue: true };

    /* The compact face: the percentage the figure used to carry moves into
     * the state line, and `is-compact` slims the track from a drag target to
     * a reading. One function, because there are two ways a card arrives at
     * it and they must not fight — see below. */
    const setCompact = (compact) => {
      root.classList.toggle('is-compact', compact);
      const now = root._ctx ?? ctx;
      paintSummary(
        root._refs,
        summarise(normaliseEntities(now.config), now.states, root._refs.spec),
        { withPosition: compact },
      );
    };

    /* The short-card rung, declared rather than discovered.
     *
     * A one-row card has no room for the display figure or for a track under
     * it, and both of those are now stated at `[data-rung='strip']` in
     * `runtime/css/widgets/group.css` — composition at a rung, which CSS
     * owns. What CSS cannot do is change the header's TEXT, so the widget
     * keeps exactly that.
     *
     * The hook fires from `stampRung`, before the ladder and before
     * `_fitPlan`, so it sees the box the tile was GIVEN — not the box left
     * after something was shed. */
    root._onRung = ({ rung }) => setCompact(rung === 'strip');

    /* And the taller card keeps its one graceful step.
     *
     * Declaring the strip face is not the same as covering every card that
     * overflows. The tablet's Living Room Lights and Blinds are `card`
     * (275px with the band up, 319px with it gone) and they still do not fit
     * their figure: with this plan deleted the base ladder's only remaining
     * move was `onMinimal`, which hides the BODY — so with the music playing
     * both cards rendered as a header over nothing, and rendered the figure,
     * the track and the percentage again the moment it stopped. That is a
     * worse face flip than the one this batch set out to remove, and the
     * EXPECTED_RED map could not see it because both keys were already red.
     *
     * So the figure yields first and the track second, exactly as they did
     * before — a card that keeps its count, its percentage and a slim track
     * instead of a hollow.
     *
     * `setCompact(shed || strip)`, never `setCompact(shed)`: the ladder
     * restores before it re-derives, so an `apply(false)` on a card the rung
     * hook had just made compact would take the percentage back off a strip
     * card's only line. The rung wins; the ladder may only add. */
    root._fitPlan = () => ({
      steps: [
        { tier: 'preferred', apply: (shed) => {
          root._refs.figure.classList.toggle('hd-shed', shed);
          setCompact(shed || root.dataset.rung === 'strip');
        } },
        // Even the slim track has no honest room under the header once the
        // figure has gone, and a meter painted across the state line is
        // worse than no meter — the header already says "3 of 3 open · 61%".
        { tier: 'preferred', node: track },
      ],
    });

    this.update(root, ctx);
    return root;
  },

  update(root, ctx) {
    const refs = root._refs;
    if (!refs) return;
    // Hold opens the per-entity sheet, and `openGroupSheet` travels on the
    // context so `runAction` can reach it without importing this module.
    updateTile(root, refs, {
      ...ctx,
      openGroupSheet: root._openSheet,
      toggleGroup: root._groupToggle,
      // Only an action the author actually *set* may override the default.
      //
      // A widget arrives from the server with `{tap: null, hold: null,
      // double_tap: null}` — the model fills the shape in — so spreading
      // `ctx.actions` over the default wrote `hold: null` on top of it and the
      // long press did nothing at all. It looked fine in tests because their
      // fixtures pass `actions: {}`, which has no key to overwrite with.
      //
      // The tap default is the group toggle, not `toggle`: this tile has no
      // entity_id of its own, so the generic toggle resolved to a no-op and
      // the card's whole surface was dead to a tap.
      actions: {
        tap: { action: 'group-toggle' },
        hold: { action: 'group-sheet' },
        ...Object.fromEntries(
          Object.entries(ctx.actions ?? {}).filter(([, action]) => action != null),
        ),
      },
    });

    const entityIds = normaliseEntities(ctx.config);
    const stats = summarise(entityIds, ctx.states, refs.spec);

    setText(refs.nameNode, ctx.config?.name ?? 'Group');

    // Only a domain with a level gets the figure and the track. A lock does
    // not open 40% of the way, so a big percentage on a safety strip is the
    // card inventing a control the thing cannot have — and inviting a drag
    // that can only ever fail.
    const levelled = Boolean(
      GROUP_ACTIONS[domainFor(ctx.config, entityIds)]?.positional,
    ) && ctx.config?.show_position !== false;
    refs.figure.hidden = !levelled;
    refs.track.hidden = !levelled;
    refs.measure.root.hidden = !levelled;

    // The header's state line: the count in the domain's own words. The
    // percentage lives in the big figure — except on the compact rung, where
    // the figure has yielded and the number rides the header instead.
    paintSummary(refs, stats, { withPosition: root.classList.contains('is-compact') });

    if (levelled) {
      const canDrag = !root.closest?.('.hd-canvas[data-held]');
      setText(refs.caption, captionFor(refs.domain, stats, { canDrag }));
      // While a finger is on the card the preview owns the paint; a state
      // batch arriving mid-drag must not fight it.
      if (!root._dragging?.()) {
        const pct = stats.position ?? (stats.known ? (stats.open / stats.known) * 100 : 0);
        paintFigure(refs, pct);
      }
    }

    // "On" when any member is on: a group with one light still lit is not off,
    // and showing it as off is how a light gets left on overnight.
    root.classList.toggle('is-on', stats.open > 0);
    root.classList.toggle('is-unavailable', stats.total > 0 && stats.unavailable === stats.total);
  },
};

/**
 * The state line, with the tweenable number in a node of its own.
 *
 * Rebuilt only when the *shape* changes — a group that gains an unavailable
 * member, or loses its position entirely. Replacing the nodes on every update
 * would throw away the tween in progress and make the number jump, which is
 * the whole thing this exists to avoid.
 */
function paintSummary(refs, stats, { withPosition = true } = {}) {
  // The domain the tile resolved at render, not re-sniffed here: `domainOf`
  // takes the whole list and a single id would silently give ''.
  const position = withPosition ? stats.position : null;
  const parts = summaryParts(stats, { position, domain: refs.domain, away: haAway() });
  const positionAt = withPosition && hasPosition(stats, stats.position) ? 1 : -1;
  const signature = `${parts.length}:${positionAt}`;

  if (refs.valueNode.dataset.shape !== signature) {
    refs.valueNode.dataset.shape = signature;
    // One span per part, separators included, so an update is an assignment
    // per node rather than a reconciliation. The alternative — patching a flat
    // run of text nodes by index — is where this went wrong the first time.
    refs.parts = parts.map((part) => el('span', { text: part }));
    refs.valueNode.replaceChildren(
      ...refs.parts.flatMap((span, index) =>
        index ? [el('span', { text: ' · ' }), span] : [span],
      ),
    );
    return;
  }

  refs.parts.forEach((span, index) => {
    if (index === positionAt) {
      // `readNumber` takes the first number out of the element's text, so
      // "74% open" still tweens from 74 — the direction rides along without
      // breaking the count.
      // Plain percent for covers too: the count part already says "open",
      // and the tweened "59% open" beside "2 of 3 open" said it twice
      // (photographed on the live bedroom's compact Blinds card).
      tweenNumber(span, stats.position, {
        format: (value) => `${Math.round(value)}%`,
      });
    } else {
      setText(span, parts[index]);
    }
  });
}

/** The big figure and the track, kept in step; the number tweens on updates. */
function paintFigure(refs, percent, { skipTween = false } = {}) {
  const clamped = Math.max(0, Math.min(100, percent));
  if (skipTween) {
    setText(refs.pct, `${Math.round(clamped)}%`);
  } else {
    tweenNumber(refs.pct, clamped, { format: (value) => `${Math.round(value)}%` });
  }
  refs.fill.style.width = `${clamped}%`;
  refs.measure?.set(clamped / 100);
  // The same number as a custom property, for the low tier's flat bar.
  refs.track.style.setProperty('--hd-level', `${clamped}%`);
}

/** Paint a dragged level immediately, without waiting for the house to reply. */
function paintLevel(refs, percent) {
  if (!refs?.fill) return;
  paintFigure(refs, percent, { skipTween: true });
}

/** Rows for the long-press sheet: one control per entity. */
export function buildIndividualRows(entityIds, ctx, onAction) {
  return entityIds.map((entityId) => {
    const state = ctx.states?.[entityId] ?? null;
    return el('button', {
      class: ['hd-group-row', isActive(state) ? 'is-on' : null],
      attrs: { type: 'button' },
      children: [
        el('span', {
          class: 'hd-group-row__icon',
          children: [iconEl(iconForEntity(entityId, state), { size: 20 })],
        }),
        el('span', { class: 'hd-group-row__name', text: friendlyName(state, {}, entityId), attrs: { ...NAME } }),
        el('span', { class: 'hd-group-row__state', text: formatState(state) }),
      ],
      on: { click: () => onAction(entityId, state) },
    });
  });
}
