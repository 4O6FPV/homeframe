/** The Cover tile (drag position, press card) — FR-W-2. Split out of `widgets/tier1.js`. */

import { describePosition } from '../../core/covers.js';
import { el, setText } from '../../core/dom.js';
import { isActive } from '../../core/format.js';
import { ICONS } from '../../core/icons.js';
import { createSlider } from '../../core/slider.js';
import { createTile, trackPress, updateTile } from '../base.js';
import { iconButton } from '../../parts/icon-button.js';

// --- Cover -----------------------------------------------------------------

export const coverWidget = {
  type: 'cover',
  displayName: 'Cover',
  category: 'entity',
  defaultSize: { w: 4, h: 3 },
  minSize: { w: 3, h: 2 },
  supportedDomains: ['cover'],
  configSchema: [
    { key: 'entity_id', type: 'entity', label: 'Cover', required: true, domains: ['cover'] },
    { key: 'name', type: 'text', label: 'Name override' },
    { key: 'show_position', type: 'boolean', label: 'Show position slider', default: true },
    // Authored, because integrations lie: this garage claims SET_POSITION and
    // sets no device_class, so neither signal can tell it from a blind.
    { key: 'press_card', type: 'boolean', label: 'Press card (garage/gate)', default: false },
  ],
  render(ctx) {
    const entityId = ctx.config?.entity_id ?? '';
    // `control` is the button that fired, so it can wear the round trip
    // (`aria-busy`) and how it ended (`data-result`) — see trackPress.
    const call = (service, data = {}, control = null) =>
      trackPress(control, ctx.callService('cover', service, {
        target: { entity_id: entityId },
        serviceData: data,
      })).catch((error) => ctx.notify?.(error?.message ?? 'Cover command failed', 'error'));

    const slider = createSlider({
      value: ctx.state?.attributes?.current_position ?? 0,
      label: 'Position',
      onCommit: (position) => call('set_cover_position', { position }),
    });

    // Open · Stop · Close, in that order, so the nearest neighbour of either
    // travel verb is Stop — a mistap lands on the safe verb, not the opposite
    // motor command. The class marks Stop for the hairline ring the
    // stylesheet draws on it.
    const stopButton = iconButton('Stop', ICONS.stop, (event) => call('stop_cover', {}, event.currentTarget));
    stopButton.classList.add('hd-iconbtn--stop');
    const buttons = el('div', {
      class: 'hd-cover__buttons',
      children: [
        iconButton('Open', ICONS.chevronUp, (event) => call('open_cover', {}, event.currentTarget)),
        stopButton,
        iconButton('Close', ICONS.chevronDown, (event) => call('close_cover', {}, event.currentTarget)),
      ],
    });

    // The position drawn as a fill behind the tile, the way a light shows its
    // brightness — you can read how open a blind is without parsing a bar.
    const level = el('div', { class: 'hd-cover__level' });

    // The drag surface is the tile body above the buttons, and the fill behind
    // it shows the position — so there is no separate track competing for
    // height. A 3-row tile cannot fit a header, three 44px controls *and* a
    // track: the first attempt squeezed the buttons to 20px and clipped their
    // icons, below the touch minimum NFR-9 sets.
    if (ctx.config?.show_position !== false) {
      slider.root.classList.add('hd-cover__drag');
      slider.root.setAttribute('aria-label', 'Position');
    }

    const body = el('div', {
      class: 'hd-cover',
      children: [
        ctx.config?.show_position === false ? null : slider.root,
        level,
        buttons,
      ],
    });

    const { root, refs } = createTile(ctx, { extraClass: 'hd-tile--cover', body });
    // The position goes in the tile's own value slot rather than in an overlay.
    //
    // It used to be a `.hd-cover__percent` positioned absolutely with
    // `top: calc(-44px * var(--hd-scale))` — reaching up out of the cover body
    // into the header, a region it does not own and cannot measure. The offset
    // was chosen at scale 1, where the header is short and its right side is
    // empty; at the desk's 2.2 it became -97px and printed "0%" straight through
    // the words "Garage Door". It was also duplicate state: the tile already
    // said "Closed" beside it.
    //
    // `ownsValue` is the existing way for a widget to write its own value, and
    // it inherits the container query that stacks the name and the value in a
    // column — so this cannot collide at any card size.
    root._refs = { ...refs, slider, level, buttons, ownsValue: true };
    this.update(root, ctx);
    return root;
  },
  update(root, ctx) {
    const refs = root._refs;
    if (!refs) return;

    // A cover with no position to set — a garage, a gate — is a press card:
    // tap toggles it, the glyph shows the door up or down, and the open/stop/
    // close strip disappears. Icons read faster than three buttons, and a
    // garage has no 40%. Detected from SET_POSITION (bit 4) where the
    // integration is honest, authored via press_card where it is not.
    const features = ctx.state?.attributes?.supported_features ?? 0;
    const pressable = ctx.config?.press_card === true
      || (ctx.state ? (features & 4) === 0 : false);
    root.classList.toggle('is-pressable', pressable);
    refs.buttons.hidden = pressable;
    refs.slider.root.hidden = pressable;
    // The door glyph rises with the door. Only where nothing better is known:
    // a config icon or a device_class keeps going through iconForEntity.
    refs.iconOverride =
      pressable && !ctx.config?.icon && !ctx.state?.attributes?.device_class
        ? (isActive(ctx.state) ? ICONS.garageOpen : ICONS.garage)
        : null;

    updateTile(root, refs, ctx);

    const position = ctx.state?.attributes?.current_position;
    if (position !== undefined && position !== null) {
      const shut = Math.max(0, Math.min(100, Math.round(position)));
      refs.slider.setValue(position);
      refs.level.style.height = `${shut}%`;
      refs.level.style.setProperty('--hd-level', `${shut}%`);
      // Words at the extremes, a number in between. "0%" and "Closed" are the
      // same fact, and printing both was the duplication that made the overlay
      // look like a rendering bug rather than a layout one.
      //
      // Through the shared describer rather than inline: this tile said "80%
      // open" while the group card beside it said "80%" and the group's own
      // sheet said "80%" again, so the one surface that answered "open or
      // closed?" was the one you were least likely to be looking at.
      setText(refs.valueNode, describePosition(shut));
    } else {
      // A cover with no position reports open/closed only. Showing 0% would
      // claim a precision it does not have.
      refs.level.style.height = isActive(ctx.state) ? '100%' : '0%';
      refs.level.style.setProperty('--hd-level', isActive(ctx.state) ? '100%' : '0%');
      setText(refs.valueNode, isActive(ctx.state) ? 'Open' : 'Closed');
    }
    root.classList.toggle('is-on', isActive(ctx.state));
  },
};
