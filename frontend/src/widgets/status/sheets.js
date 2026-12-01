/**
 * The sheets a strip chip opens — the alert list, the panel list, a category's
 * entities, and the overflow fold's contents. Split out of `status.js`.
 */

import { actOnAlert, sinceText } from '../../core/alerts.js';
import { NAME, el, icon as iconEl } from '../../core/dom.js';
import { formatTime, isActive, isolateIn } from '../../core/format.js';
import { ICONS } from '../../core/icons.js';
import { playerPhase } from '../../core/playing.js';
import { closeControlSheet, openControlSheet } from '../../core/sheet.js';
import { buildIndividualRows } from '../entity-group.js';
import { panelPhrase } from './alerts.js';
import { alertPhrase, phrase, singularName } from './summary.js';

/**
 * Which panels, how long, and since when — and nothing to press.
 *
 * Not routed through `actOnAlert`: `remedyFor` returns null for a `panel.`
 * entity and its fallback is `ctx.openMoreInfo(alert.entity_id)`
 * (core/alerts.js), which would open a detail sheet over a state that does not
 * exist — an unknown readout and no controls, aimed at the operator during an
 * outage. There is no service that reboots a Pi from here; the agent holds no
 * privileged path to its own machine and no rung for its own link being down.
 * `remedyFor`'s own doctrine is that offering a remedy that silently does
 * nothing is worse than offering none, which the `houseOffline` chip already
 * follows with `open: null`.
 *
 * This sheet exists rather than `open: null` only because with two panels down
 * the chip can say a count and nothing else, and the rooms and the durations
 * have to live somewhere.
 *
 * The rows are <div>s, not disabled <button>s. This file already settled that
 * argument one layer up (the `spec.report` chip): `disabled` is wrong twice
 * over — it grays the most urgent thing on the surface so it reads as the least
 * available, and it still announces a control that does not exist. A panel
 * standing dark is not an unavailable action; it is information, at full
 * strength.
 *
 * Deliberately out of scope, and named so it is not left unowned: a per-panel
 * recovery action (a smart plug that power-cycles the Pi) is the right eventual
 * answer, the house does not have the plug, and it is a config-shaped feature.
 * Owner: the agent recovery lane.
 *
 * "Last seen" is derived from `seconds` rather than carried as a second wire
 * field: `seconds` is already the server's clock, and deriving from it keeps one
 * clock in the answer instead of two — which is this module's whole argument.
 */
export function openPanelHealthSheet(list, _ctx) {
  if (!list.length) return;
  const rows = list.map((alert) => {
    const seconds = Number(alert?.seconds);
    const seenAt = Number.isFinite(seconds) ? new Date(Date.now() - seconds * 1000) : null;
    const since = sinceText(alert?.seconds);
    return el('div', {
      class: ['hd-summary-sheet__alert', 'hd-summary-sheet__alert--report'],
      attrs: { 'data-entity': alert.entity_id },
      children: [
        iconEl(ICONS.alert, { size: 18 }),
        alert.name ? el('span', { text: alert.name, attrs: { ...NAME } }) : el('span', { text: isolateIn(alert.text, alert.name) }),
        el('em', {
          class: 'hd-summary-sheet__age',
          text: seenAt && since
            ? `offline ${since} · last seen ${formatTime(seenAt)}`
            : 'offline',
        }),
      ],
    });
  });
  openControlSheet({
    title: panelPhrase(list),
    children: [el('div', { class: 'hd-summary-sheet', children: rows })],
  });
}

/**
 * What is actually wrong, spelled out.
 *
 * The chip's own rule applies: reading it and doing something about it are one
 * tap apart, so every row opens the entity behind the alert rather than merely
 * restating it.
 */
export function openAlertSheet(alerts, ctx) {
  // The set can empty between the chip being drawn and being tapped — a strip
  // on a page that was not showing gets no repaint to take the chip away. A
  // sheet titled "0 alerts" is worse than the tap doing nothing.
  if (!alerts.length) return;

  const rows = alerts.map((alert) => {
    const since = sinceText(alert.seconds);
    return el('button', {
      class: ['hd-summary-sheet__alert', `is-${alert.severity ?? 'warning'}`],
      attrs: { type: 'button', 'data-entity': alert.entity_id },
      children: [
        iconEl(ICONS.alert, { size: 18 }),
        el('span', { text: isolateIn(alert.text, alert.name) }),
        // "for 20 minutes" is the difference between a door somebody is walking
        // through and one that was left.
        since ? el('em', { class: 'hd-summary-sheet__age', text: `for ${since}` }) : null,
      ],
      on: {
        click: () => {
          // The sheet goes first. Whatever comes next is a bigger surface —
          // a confirmation, or more-info — and leaving this one stacked
          // behind it costs two dismissals to get out of.
          closeControlSheet();
          // Offers the fix where there is one, and falls back to more-info.
          actOnAlert(alert, ctx);
        },
      },
    });
  });

  openControlSheet({
    title: alertPhrase(alerts),
    children: [el('div', { class: 'hd-summary-sheet', children: rows })],
  });
}

export function openCategorySheet(entry, ctx) {
  const { category, entityIds } = entry;
  const rows = buildIndividualRows(entityIds, ctx, (entityId, state) => {
    const domain = entityId.split('.')[0];
    const service =
      domain === 'cover'
        ? isActive(state)
          ? 'close_cover'
          : 'open_cover'
        : domain === 'lock'
          ? state.state === 'unlocked'
            ? 'lock'
            : 'unlock'
          : domain === 'media_player'
            ? playerPhase(state) === 'playing'
              ? 'media_pause'
              : 'media_play'
            : isActive(state)
              ? 'turn_off'
              : 'turn_on';
    ctx.callService(domain, service, { target: { entity_id: entityId } }).catch(() => {});
  });

  const children = [el('div', { class: 'hd-summary-sheet', children: rows })];
  // "Turn them all off" is the reason you tapped the chip in the first place;
  // making you tap five rows to get there is the difference between a summary
  // and a list.
  if (category.off) {
    children.push(
      el('button', {
        class: 'hd-summary-sheet__all',
        attrs: { type: 'button' },
        text: category.bulk(entityIds.length),
        on: {
          click: () => {
            ctx
              .callService(category.off.domain, category.off.service, {
                target: { entity_id: entityIds },
              })
              .catch(() => {});
          },
        },
      }),
    );
  }

  openControlSheet({
    title: phrase(category, entityIds.length, singularName(entry, ctx.states)),
    children,
  });
}

/**
 * What the fold is holding, spelled out — a tap on "+N more" opens the same
 * sheets the folded chips would have, one row per chip, loudest first (they
 * are already in consequence order).
 */
export function openMoreSheet(refs) {
  const folded = (refs.chipSpecs ?? []).filter((spec, index) => refs.chipEls?.[index]?.hidden);
  if (!folded.length) return;
  // A folded chip with nowhere to go still has to be *readable* — the fold must
  // never be where an exception goes to disappear — so it is listed and simply
  // does not act. See the `ha-offline` spec.
  openControlSheet({
    title: `${folded.length} more`,
    children: [
      el('div', {
        class: 'hd-summary-sheet',
        children: folded.map((spec) =>
          el('button', {
            class: [
              'hd-summary-sheet__alert',
              spec.tone === 'alert' ? null : 'is-info',
              spec.critical ? 'is-critical' : null,
            ],
            attrs: {
              type: 'button',
              'data-category': spec.category,
              ...(spec.open ? {} : { disabled: '' }),
            },
            children: [iconEl(spec.icon, { size: 18 }), el('span', { text: spec.label })],
            on: spec.open
              ? {
                  click: () => {
                    // The sheet yields to whatever the chip opens — leaving it
                    // stacked underneath costs two dismissals to get out.
                    closeControlSheet();
                    spec.open();
                  },
                }
              : {},
          }),
        ),
      }),
    ],
  });
}
