/**
 * The domain controls: the button/slider/preset factory, the FR-W-13 widgets
 * built with it (lock, vacuum), and the fan sheet, which builds the factory's
 * preset row (`hd-domain__presets`) rather than a look-alike of its own. Split
 * out of `tier2.js`.
 */

import { el, icon as iconEl } from '../../core/dom.js';
import { friendlyName, isActive } from '../../core/format.js';
import { ICONS } from '../../core/icons.js';
import { openControlSheet } from '../../core/sheet.js';
import { createSlider } from '../../core/slider.js';
import { createTile, trackPress, updateTile } from '../base.js';

/**
 * Builds a tile with domain buttons and an optional slider. Several FR-W-13
 * widgets differ only in which services they call, and writing five nearly
 * identical modules would make a change to tile behaviour a five-file edit.
 */
function domainWidget({ type, displayName, domains, buttons, slider, presets }) {
  return {
    type,
    displayName,
    category: 'entity',
    defaultSize: { w: 4, h: slider ? 3 : 2 },
    minSize: { w: 3, h: 2 },
    supportedDomains: domains,
    configSchema: [
      { key: 'entity_id', type: 'entity', label: displayName, required: true, domains },
      { key: 'name', type: 'text', label: 'Name override' },
    ],
    render(ctx) {
      const entityId = ctx.config?.entity_id ?? '';
      const domain = entityId.split('.')[0] || domains[0];
      // `control` is the button that fired; it wears the round trip and how
      // it ended (trackPress) so a strip verb never looks un-pressed.
      const call = (service, data = {}, control = null) => {
        const live = ctx.element?._ctx ?? ctx;
        return trackPress(control, live
          .callService(domain, service, {
            target: { entity_id: live.config?.entity_id },
            serviceData: data,
          }))
          .catch((error) => live.notify?.(error?.message ?? 'Command failed', 'error'));
      };

      // A widget with no `buttons` is a press card: the tile's own tap is the
      // control, and the icon carries the state (the lock, since #127's
      // icon-first pass). No empty strip is rendered.
      const row = buttons ? el('div', { class: 'hd-domain__buttons' }) : null;
      const children = row ? [row] : [];

      let sliderControl = null;
      if (slider) {
        sliderControl = createSlider({
          value: slider.read(ctx.state),
          label: slider.label,
          onCommit: (value) => call(slider.service, slider.data(value)),
        });
        children.push(sliderControl.root);
      }
      // Preset chips for a device that speaks in modes rather than a
      // percentage. The bedroom's fan has six numbered speeds and no
      // percentage, so its speed slider rendered as a dead grey bar at zero —
      // a control that looks broken is worse than no control.
      const presetRow = presets ? el('div', { class: 'hd-domain__presets' }) : null;
      if (presetRow) children.push(presetRow);

      const { root, refs } = createTile(ctx, {
        extraClass: `hd-tile--${type}`,
        body: el('div', { class: 'hd-domain', children }),
      });
      root._refs = { ...refs, row, sliderControl, presetRow, call };
      this.update(root, ctx);
      return root;
    },
    update(root, ctx) {
      const refs = root._refs;
      if (!refs) return;
      updateTile(root, refs, ctx);

      refs.row?.replaceChildren(
        ...(buttons?.(ctx.state) ?? []).map((button) =>
          el('button', {
            class: ['hd-btn', button.primary ? 'hd-btn--primary' : null],
            attrs: { type: 'button', 'aria-label': button.label },
            children: [
              button.icon ? iconEl(button.icon, { size: 20 }) : null,
              el('span', { text: button.label }),
            ],
            on: {
              click: (event) => {
                event.stopPropagation();
                refs.call(button.service, {}, event.currentTarget);
              },
              pointerdown: (event) => event.stopPropagation(),
            },
          }),
        ),
      );

      const usePresets = presets && refs.presetRow && presets.when(ctx.state);
      if (refs.sliderControl && slider) {
        refs.sliderControl.setValue(slider.read(ctx.state));
        // One voice: the slider stands down where the presets speak.
        refs.sliderControl.root.hidden = !!usePresets;
      }
      if (refs.presetRow) {
        refs.presetRow.hidden = !usePresets;
        if (usePresets) {
          const current = presets.read(ctx.state);
          const modes = presets.list(ctx.state);
          const signature = `${current}|${modes.join(',')}`;
          if (refs.presetRow.dataset.signature !== signature) {
            refs.presetRow.dataset.signature = signature;
            refs.presetRow.replaceChildren(
              ...modes.map((mode) =>
                el('button', {
                  class: ['hd-btn', 'hd-btn--sm', mode === current ? 'hd-btn--primary' : null],
                  attrs: { type: 'button', 'aria-label': `${presets.label ?? 'Mode'} ${mode}` },
                  children: [el('span', { text: mode })],
                  on: {
                    click: (event) => {
                      event.stopPropagation();
                      refs.call(presets.service, presets.data(mode), event.currentTarget);
                    },
                    pointerdown: (event) => event.stopPropagation(),
                  },
                }),
              ),
            );
          }
        }
      }
      root.classList.toggle('is-on', isActive(ctx.state));
    },
  };
}

// No button row. The card *is* the control: tap toggles the lock (the tile
// grammar every other card speaks), the padlock glyph opens and closes with
// the state, and the hue answers before the word does — red locked, green
// unlocked. A Lock|Unlock text pair was a second control saying the same
// thing, and at short card heights it painted over the name saying it.
export const lockWidget = domainWidget({
  type: 'lock',
  displayName: 'Lock',
  domains: ['lock'],
});

export const vacuumWidget = domainWidget({
  type: 'vacuum',
  displayName: 'Vacuum',
  domains: ['vacuum'],
  // Icon-first (#127 pass, finally applied here): play/pause/home glyphs, and
  // primary follows the job — Pause while cleaning (it was never primary
  // mid-job before), Dock while returning, Start otherwise.
  buttons: (state) => {
    const status = state?.state;
    return [
      { label: 'Start', service: 'start', icon: ICONS.play,
        primary: status !== 'cleaning' && status !== 'returning' },
      { label: 'Pause', service: 'pause', icon: ICONS.pause,
        primary: status === 'cleaning' },
      { label: 'Dock', service: 'return_to_base', icon: ICONS.home,
        primary: status === 'returning' },
    ];
  },
});

/** The fan's depth: speed as a slider where the fan reports a percentage,
 *  chips where it speaks in preset modes (#119/#122 — six numbered speeds
 *  and no percentage rendered the slider as a dead grey bar at zero). */
export function openFanSheet(ctx) {
  const entityId = ctx.config?.entity_id;
  if (!entityId) return;
  const call = (service, data = {}) =>
    ctx.callService('fan', service, {
      target: { entity_id: entityId },
      serviceData: data,
    }).catch((error) => ctx.notify?.(error?.message ?? 'Command failed', 'error'));

  const state = ctx.states?.[entityId] ?? ctx.state;
  const presetModes = state?.attributes?.preset_modes ?? [];
  const usePresets = state?.attributes?.percentage == null && presetModes.length > 0;

  const children = [];
  if (usePresets) {
    const current = state?.attributes?.preset_mode;
    children.push(el('div', {
      class: 'hd-domain__presets',
      children: presetModes.map((mode) =>
        el('button', {
          class: ['hd-btn', 'hd-btn--sm', mode === current ? 'hd-btn--primary' : null],
          attrs: { type: 'button', 'aria-label': `Speed ${mode}` },
          children: [el('span', { text: mode })],
          on: { click: () => call('set_preset_mode', { preset_mode: mode }) },
        }),
      ),
    }));
  } else {
    const slider = createSlider({
      value: state?.attributes?.percentage ?? 0,
      label: 'Speed',
      onCommit: (value) => call('set_percentage', { percentage: value }),
    });
    children.push(slider.root);
  }

  return openControlSheet({
    title: friendlyName(state, ctx.config, entityId),
    children,
  });
}
