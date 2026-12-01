/**
 * Group detail — the master above, every member below.
 *
 * The card handles the daily case: tap turns the kitchen on, drag dims it. This
 * is the once-a-month case — the one pendant over the sink — and the whole
 * design of it is that the rare case costs exactly one extra tap and the common
 * case still costs none.
 *
 * The master ring shows the group's *average* level — the same number the
 * card's face shows, from the same helper (`core/levels.js`), so the two can
 * never disagree. Dragging the ring moves that average and carries every
 * member with it **relatively**: the differences the rows underneath manage
 * are exactly what the master must not flatten. A group at 0/100 dragged from
 * 50 to 60 leaves the full one full and lifts the dark one to 10.
 */

import { attachGestures } from '../core/actions.js';
import {
  describePosition, groupCloseCalls, groupOpenCalls, memberPositionCalls,
} from '../core/covers.js';
import { NAME, el, icon as iconEl } from '../core/dom.js';
import { activeEffect, brightnessData, memberBrightnessCalls } from '../core/effects.js';
import { disambiguateNames, friendlyName, isActive, isUnavailable, isolate } from '../core/format.js';
import { iconForEntity } from '../core/icons.js';
import { groupLevels, lightLeaves, memberLevel, relativeTargets } from '../core/levels.js';
import { createSlider } from '../core/slider.js';
import { createRing } from './ring.js';
import { detailSection, openDetail } from './screen.js';

/** A member's level as a percentage, or null when it has no level to give.
 *  Delegates to the shared helper so this screen, the card and the drag all
 *  read one arithmetic — covers through their travel limits, off lights as 0. */
export function levelOf(state, domain, entityId = null) {
  return memberLevel(state, domain, entityId ?? state?.entity_id ?? null);
}

/**
 * The number the master dial shows: the mean over *all* available members,
 * zeros included — one of four lights at full is 25%, exactly what the card
 * says. This used to average only the lit members so that an absolute drag
 * would not lurch; the drag is relative now (it moves the average from
 * wherever it truly is), so the honest number and the draggable number are
 * finally the same one.
 */
export function masterLevel(levels) {
  const known = levels.filter((level) => Number.isFinite(level));
  if (!known.length) return 0;
  return Math.round(known.reduce((total, level) => total + level, 0) / known.length);
}

function serviceFor(domain, on) {
  if (domain === 'cover') return on ? 'open_cover' : 'close_cover';
  return on ? 'turn_on' : 'turn_off';
}

function levelService(domain, percent, state = null) {
  if (domain === 'cover') return ['set_cover_position', { position: Math.round(percent) }];
  if (domain === 'light') {
    // Dimming keeps the effect running (core/effects.js): brightness alone
    // makes some lamps drop their effect and go plain white.
    return percent <= 0
      ? ['turn_off', {}]
      : ['turn_on', brightnessData(state, Math.round((percent / 100) * 255))];
  }
  return [percent > 0 ? 'turn_on' : 'turn_off', {}];
}

function memberRow(entityId, ctx, domain, { onOpen, displayName }) {
  const state = ctx.states?.[entityId] ?? null;
  // Disambiguated by the caller across the whole roster (living_room vs
  // living_room_2, both "Living Room"); the bare friendly name is the fallback
  // when a row is built without that context.
  const memberName = displayName ?? friendlyName(state, {}, entityId);
  const level = levelOf(state, domain, entityId);
  const on = isActive(state);
  const unavailable = isUnavailable(state) || !state;

  // "Off" is right for a light and wrong for a blind — a closed blind is closed,
  // not off — and a bare percentage on a blind is the ambiguity the user named.
  // A lit light says so before it says how much: the artifact's row grammar
  // reads "On · 70%", never a bare "70%" that could be either direction of dim.
  const describe = (percent) => {
    if (domain === 'cover') return describePosition(percent);
    if (!percent) return 'Off';
    return domain === 'light' ? `On · ${Math.round(percent)}%` : 'On';
  };

  // A running effect is part of what this light *is* right now — "45% · Ocean"
  // — and the row is the only place that can say so before drilling in.
  // Read live on every repaint, not captured: an effect started from another
  // panel has to reach this row too.
  let effectName = activeEffect(state);
  const withEffect = (text) => (effectName ? `${text} · ${effectName}` : text);

  const value = el('span', {
    class: 'hd-member__state',
    text: unavailable ? 'Unavailable' : withEffect(describe(level)),
  });

  const slider = createSlider({
    value: level ?? 0,
    label: `${isolate(memberName)} level`,
    disabled: unavailable || !['light', 'cover'].includes(domain),
    stream: domain !== 'cover',
    onInput: (percent) => {
      // While a finger is down, so the label under it says what releasing will
      // do — which for a blind is the only moment the direction is in question.
      value.textContent = withEffect(describe(percent));
    },
    onCommit: (percent) => {
      const [service, data] = levelService(domain, percent, state);
      ctx.callService(domain, service, {
        target: { entity_id: entityId },
        serviceData: data,
      }).catch((error) => ctx.notify?.(error?.message ?? 'Could not set level', 'error'));
    },
  });
  slider.root.classList.add('hd-member__slider');
  // The same rule the board's segments follow: a light showing a color wears
  // it. The screen used to render every fill in the house accent, so a teal
  // lamp and a warm-white one were indistinguishable in the one place built
  // for telling members apart.
  const paintColour = (current) => {
    const rgb = isActive(current) ? current?.attributes?.rgb_color : null;
    if (Array.isArray(rgb) && rgb.length === 3) {
      slider.root.style.setProperty('--member-color', `rgb(${rgb[0]}, ${rgb[1]}, ${rgb[2]})`);
    } else {
      slider.root.style.removeProperty('--member-color');
    }
  };
  paintColour(state);

  // The name is the button, not the whole row: the row also holds a slider, and
  // a control inside a control is both an accessibility failure and a way to
  // toggle a light while trying to dim it.
  const name = el('button', {
    class: 'hd-member__name',
    attrs: { type: 'button' },
    children: [
      // The artifact's row grammar opens with a state dot — lit in the hue
      // when the member is on — so the list scans as a column of states
      // before any word is read. Decorative to a screen reader: the state is
      // already in the row's text.
      el('span', { class: 'hd-member__dot', attrs: { 'aria-hidden': 'true' } }),
      el('span', {
        class: 'hd-member__icon',
        children: [iconEl(iconForEntity(entityId, state), { size: 20 })],
      }),
      el('span', {
        class: 'hd-member__text',
        children: [el('b', { text: memberName, attrs: { ...NAME } })],
      }),
    ],
  });

  // The "hold" hint pill, teaching the drill-in the way the artifact does:
  // nothing else on the row says a deeper screen exists. Only where one
  // actually does — and at the row's end, where a disclosure sits, so the
  // name keeps its column for the name.
  const hint = onOpen
    ? el('span', { class: 'hd-member__hint', text: 'hold', attrs: { 'aria-hidden': 'true' } })
    : null;

  // The columns the list shares: the name at one left edge, the level bar,
  // the state word at the right in tabular figures, the hint last — every
  // bar starting and ending on the same lines down the list, so the column
  // of states reads straight down, "On · 70%" under "On · 9%", the way the
  // tile's own roster rows do. The state sits outside the name button: it
  // is a reading, not part of the control's label.
  const row = el('div', {
    class: ['hd-member', on ? 'is-on' : null, unavailable ? 'is-unavailable' : null],
    attrs: { 'data-entity': entityId },
    children: [name, slider.root, value, hint],
  });

  // The same grammar as the board's tiles: tap acts, hold explains. Tap used
  // to be the drill-in, which made this row the one control in the house
  // where touching a light's name did not touch the light.
  let isOn = on;
  let isUnreachable = unavailable;
  const toggle = () => {
    if (isUnreachable) return;
    isOn = !isOn;
    ctx.callService(domain, serviceFor(domain, isOn), {
      target: { entity_id: entityId },
    }).catch((error) => ctx.notify?.(error?.message ?? 'Could not toggle', 'error'));
    // Acknowledge the tap at once: class flips, and the caption claims only
    // what we know — not a brightness we don't. The next state batch repaints
    // the row from the truth, which is the reconcile.
    row.classList.toggle('is-on', isOn);
    value.textContent = isOn
      ? (domain === 'cover' ? 'Opening' : 'On')
      : (domain === 'cover' ? 'Closing' : 'Off');
  };
  attachGestures(name, {
    onTap: toggle,
    onHold: () => onOpen?.(entityId, state),
  });
  // Keyboard activation arrives as a click with detail 0; pointer taps are
  // already handled above and must not fire twice.
  name.addEventListener('click', (event) => {
    if (event.detail === 0) toggle();
  });

  return {
    root: row,
    /** Repaint from live state. The slider guards its own dragging finger. */
    update(current) {
      const nowOn = isActive(current);
      isUnreachable = isUnavailable(current) || !current;
      isOn = nowOn;
      effectName = activeEffect(current);
      const nowLevel = levelOf(current, domain, entityId);
      row.classList.toggle('is-on', nowOn);
      row.classList.toggle('is-unavailable', isUnreachable);
      value.textContent = isUnreachable ? 'Unavailable' : withEffect(describe(nowLevel));
      slider.setValue(nowLevel ?? 0);
      paintColour(current);
    },
  };
}

/**
 * Open the detail screen for a group.
 *
 * @param {object} options
 * @param {string} options.name
 * @param {string[]} options.entityIds already flattened by the server
 * @param {string} options.domain
 * @param {object} ctx
 * @param {(entityId: string, state: object) => void} [options.onOpenMember]
 */
export function openGroupDetail(
  { name, entityIds, domain, onOpenMember, origin = null, scenes = [] },
  ctx,
) {
  const levels = entityIds.map((id) => levelOf(ctx.states?.[id] ?? null, domain, id));
  const onCount = entityIds.filter((id) => isActive(ctx.states?.[id])).length;
  const positional = domain === 'light' || domain === 'cover';
  // The states the last batch delivered — the ring commits against the truth
  // at release, not the truth at open.
  let statesNow = ctx.states;
  const latestStates = () => statesNow ?? ctx.states;

  const callSome = (service, data, ids) =>
    ctx
      .callService(domain, service, {
        // One call with every entity, not N: Home Assistant fans it out itself,
        // and N calls arrive staggered and make six blinds move like a wave.
        target: { entity_id: ids },
        serviceData: data,
      })
      .catch((error) => ctx.notify?.(error?.message ?? 'Group command failed', 'error'));

  const callAll = (service, data = {}) => callSome(service, data, entityIds);

  // A blind is never "on", and "tap to turn off" is not what tapping a group of
  // blinds does — it closes them. The dial is the one control here that acts on
  // all of them, so its caption has to describe the action honestly.
  const captionFor = (lit) => domain === 'cover'
    ? (lit === 0
        ? `All ${entityIds.length} closed · tap to open`
        : `${lit} of ${entityIds.length} open · tap to close`)
    : lit === entityIds.length
      ? `All ${entityIds.length} · tap to turn off`
      : `${lit} of ${entityIds.length} on`;

  const ring = createRing({
    value: masterLevel(levels),
    hue: `var(--tile-hue, var(--hd-accent))`,
    label: `${name} level`,
    caption: captionFor(onCount),
    // Commit on release only. Blinds are motors — streaming positions cancels
    // the travel under way — and a relative move is one call per distinct
    // landing spot, which streamed at 150ms would burn the panel's
    // service-call budget (60/min) in seconds. The arc follows the finger
    // locally; the house hears one result.
    stream: false,
    onCommit: (percent) => {
      if (!positional) return;
      // Relative, like the card: the dial moves the average and every member
      // travels with it, clamping at its own end stop. Each cover's target is
      // mapped through its own travel limit; each light keeps its effect.
      // Lights: only the lit members move; a dark one stays dark.
      const light = domain === 'light';
      const members = light ? lightLeaves(entityIds, latestStates()) : entityIds;
      const targets = relativeTargets(groupLevels(members, latestStates()), percent, { litOnly: light });
      if (!targets.length) return;
      const calls = domain === 'cover'
        ? memberPositionCalls(targets)
        : memberBrightnessCalls(targets, latestStates());
      for (const [service, data, ids] of calls) callSome(service, data, ids);
    },
  });

  if (!positional) ring.root.classList.add('is-static');

  let litNow = onCount;
  const toggle = el('button', {
    class: 'hd-detail__ringtap',
    attrs: { type: 'button', 'aria-label': onCount ? `Turn ${isolate(name)} off` : `Turn ${isolate(name)} on` },
    on: { click: () => callAll(serviceFor(domain, litNow === 0)) },
  });

  // Told apart once, across the whole roster, so two lights sharing a friendly
  // name (living_room / living_room_2) do not both read "Living Room" here or
  // in each slider's label.
  const displayNames = disambiguateNames(
    entityIds.map((id) => friendlyName(ctx.states?.[id] ?? null, {}, id)),
    entityIds,
  );
  const rows = entityIds.map((entityId, index) =>
    memberRow(entityId, ctx, domain, { onOpen: onOpenMember, displayName: displayNames[index] }),
  );

  /* Scenes live here, not as board cards (#122): "Bedroom bright" is used a
   * few times a day, and a 7in panel's prime rows should not be spent on it.
   * The lights group card is where somebody already goes to work the lights,
   * so its long-press screen is where the presets belong. Authored per widget
   * (config.scenes) — the board says which presets this room's card offers,
   * nothing is inferred. Tapping one closes the screen: the scene IS the
   * outcome, and staying open invites a second tap that re-fires it. */
  const sceneRow = (scenes ?? [])
    .filter((entityId) => typeof entityId === 'string' && entityId.includes('.'))
    .map((entityId) =>
      el('button', {
        class: 'hd-member hd-member--scene',
        attrs: { type: 'button', 'data-entity': entityId },
        children: [
          el('span', {
            class: 'hd-scenepick__name',
            text: friendlyName(ctx.states?.[entityId], {}, entityId),
            attrs: { ...NAME },
          }),
        ],
        on: {
          click: () => {
            ctx.callService('scene', 'turn_on', { target: { entity_id: entityId } })
              .catch((error) => ctx.notify?.(error?.message ?? 'Scene failed', 'error'));
            screen.close?.();
          },
        },
      }),
    );

  /* Open · Stop · Close, for covers only — the card's face is three gestures
   * with no chrome now, so the travel verbs live here, where the group is
   * worked. Stop is the one command that cannot be the opposite of what was
   * meant, so it sits between the travel verbs and wears its own ring. */
  const travel = domain === 'cover'
    ? el('div', {
        class: 'hd-detail__travel',
        children: [
          ['Open all', () => { for (const [svc, data, ids] of groupOpenCalls(entityIds)) callSome(svc, data, ids); }],
          ['Stop', () => callAll('stop_cover')],
          ['Close all', () => { for (const [svc, data, ids] of groupCloseCalls(entityIds)) callSome(svc, data, ids); }],
        ].map(([label, run]) =>
          el('button', {
            class: ['hd-btn', label === 'Stop' ? 'hd-btn--stop' : null],
            attrs: { type: 'button' },
            text: label,
            on: { click: run },
          })),
      })
    : null;

  const body = el('div', {
    class: 'hd-detail__split',
    children: [
      el('div', { class: 'hd-detail__dial', children: [ring.root, toggle, travel].filter(Boolean) }),
      // The stack, not the sections, owns the column's height. When scenes
      // arrived the sections gained an anonymous wrapper, which quietly took
      // `.hd-detail__section`'s scroll constraints out of the flex chain — the
      // column reverted to natural height, centered, and clipped at both ends:
      // "Scenes" off the top, the last light off the bottom, nothing scrollable.
      el('div', {
        class: 'hd-detail__stack',
        children: [
          sceneRow.length
            ? detailSection('Scenes', [el('div', { class: 'hd-members hd-members--scenes', children: sceneRow })])
            : null,
          detailSection('Each one', [
            el('div', { class: 'hd-members', children: rows.map((row) => row.root) }),
          ]),
        ].filter(Boolean),
      }),
    ],
  });

  const screen = openDetail({
    title: name,
    subtitle: `${entityIds.length} ${entityIds.length === 1 ? 'thing' : 'things'} · ${onCount} on`,
    body,
    origin,
    /* The update contract: the master dial, its caption and every member row
     * repaint from each state batch. The ring's own setValue refuses while a
     * finger is on it — the finger outranks the house — and each member
     * slider guards its own drag the same way. */
    update: (states) => {
      statesNow = states;
      const nowLevels = entityIds.map((id) => levelOf(states?.[id] ?? null, domain, id));
      const lit = entityIds.filter((id) => isActive(states?.[id])).length;
      litNow = lit;
      ring.setValue(masterLevel(nowLevels));
      ring.setCaption(captionFor(lit));
      toggle.setAttribute('aria-label', lit ? `Turn ${isolate(name)} off` : `Turn ${isolate(name)} on`);
      for (const [index, row] of rows.entries()) {
        row.update(states?.[entityIds[index]] ?? null);
      }
      screen.setSubtitle(
        `${entityIds.length} ${entityIds.length === 1 ? 'thing' : 'things'} · ${lit} on`,
      );
    },
  });
  // The hue comes from the same stylesheet rule the tile uses, keyed off the
  // domain — not copied here, so the dial can never be a different orange from
  // the card that opened it.
  screen.root.dataset.domain = domain;
  return screen;
}
