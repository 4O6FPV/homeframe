/**
 * The helper-entity inputs (FR-W-13): select, number, text and datetime.
 * Split out of `tier2.js`.
 */

import { NAME, el, setText } from '../../core/dom.js';
import { friendlyName, isUnavailable, isUnknown } from '../../core/format.js';
import { openControlSheet } from '../../core/sheet.js';
import { createSlider } from '../../core/slider.js';
import { createTile, trackPress, updateTile } from '../base.js';

export const selectWidget = {
  type: 'select',
  displayName: 'Select',
  category: 'entity',
  defaultSize: { w: 4, h: 2 },
  minSize: { w: 3, h: 1 },
  supportedDomains: ['select', 'input_select'],
  configSchema: [
    { key: 'entity_id', type: 'entity', label: 'Entity', required: true,
      domains: ['select', 'input_select'] },
    { key: 'name', type: 'text', label: 'Name override' },
  ],
  render(ctx) {
    const dropdown = el('select', { class: 'hd-select' });
    dropdown.addEventListener('pointerdown', (event) => event.stopPropagation());
    // `control` wears the round trip and its outcome (trackPress) — the chip
    // that was pressed, or the dropdown itself.
    const pick = (option, control = null) => {
      const live = ctx.element?._ctx ?? ctx;
      const domain = (live.config?.entity_id ?? '').split('.')[0];
      trackPress(control, live
        .callService(domain, 'select_option', {
          target: { entity_id: live.config.entity_id },
          serviceData: { option },
        }))
        .catch((error) => live.notify?.(error?.message ?? 'Could not select', 'error'));
    };
    dropdown.addEventListener('change', (event) => {
      event.stopPropagation();
      pick(dropdown.value, dropdown);
    });
    /* Chips for the short lists, a dropdown only for the long ones.
     *
     * A dropdown on glass is two taps and a scroll to answer "which one is it
     * now" — the select's own value is the only visible state. Chips show
     * every option at once with the current one lit, and cost one tap. The
     * Harmony activities card is the archetype: "Off" should be a button you
     * can see is active, not a value hiding in a closed menu. */
    const chips = el('div', { class: 'hd-selectchips' });

    const { root, refs } = createTile(ctx, {
      extraClass: 'hd-tile--select',
      body: el('div', { class: 'hd-selectwrap', children: [chips, dropdown] }),
    });
    root._refs = { ...refs, dropdown, chips, pick };
    this.update(root, ctx);
    return root;
  },
  update(root, ctx) {
    const refs = root._refs;
    if (!refs) return;
    updateTile(root, refs, ctx);
    const options = ctx.state?.attributes?.options ?? [];
    const current = ctx.state?.state;

    // Rebuild only when the option set actually changed: replacing children
    // while the dropdown is open would close it under the user's finger.
    //
    // NUL is the separator because it is the one character an HA option value
    // cannot contain, so ['a,b'] and ['a','b'] never compare equal. Written as
    // an escape rather than a literal: a raw NUL byte makes the whole file
    // binary to `grep`, `file` and anything else that sniffs, and a source file
    // that greps skip silently is a file nobody reviews.
    const existing = [...refs.dropdown.options].map((option) => option.value);
    if (existing.join('\u0000') !== options.join('\u0000')) {
      refs.dropdown.replaceChildren(
        ...options.map((option) => el('option', { text: String(option), attrs: { value: option, ...NAME } })),
      );
    }
    if (current !== undefined) refs.dropdown.value = current;
    refs.dropdown.disabled = isUnavailable(ctx.state);
    setText(refs.valueNode, '');

    // Six or fewer options render as chips; the dropdown stays for long lists
    // (an input_select of forty scenes as forty buttons is its own failure).
    const asChips = options.length > 0 && options.length <= 6;
    refs.dropdown.hidden = asChips;
    if (refs.chips) {
      refs.chips.hidden = !asChips;
      const signature = current + ' ' + options.join(' ');
      if (asChips && refs.chips.dataset.signature !== signature) {
        refs.chips.dataset.signature = signature;
        refs.chips.replaceChildren(
          ...options.map((option) =>
            el('button', {
              class: ['hd-btn', 'hd-btn--sm', option === current ? 'hd-btn--primary' : null],
              attrs: { type: 'button' },
              // power_off dressed as a person would say it; every other value
              // gets its underscores turned to spaces.
              children: [el('span', {
                text: option === 'power_off' ? 'Off' : String(option).replace(/_/g, ' '),
                attrs: { ...NAME },
              })],
              on: {
                click: (event) => {
                  event.stopPropagation();
                  refs.pick(option, event.currentTarget);
                },
                pointerdown: (event) => event.stopPropagation(),
              },
            }),
          ),
        );
      }
    }
  },
};

/* A number entity as the artifact's compact tile: the value in the state
 * line, the slider one gesture down in the sheet. A bare slider *as* the
 * card face was a control the artifact never shows on a board — and a track
 * with no readable value beside it. */
export const numberWidget = {
  type: 'number',
  displayName: 'Number',
  category: 'entity',
  defaultSize: { w: 3, h: 2 },
  minSize: { w: 2, h: 1 },
  supportedDomains: ['number', 'input_number'],
  configSchema: [
    { key: 'entity_id', type: 'entity', label: 'Entity', required: true,
      domains: ['number', 'input_number'] },
    { key: 'name', type: 'text', label: 'Name override' },
  ],
  render(ctx) {
    const { root, refs } = createTile(ctx, { extraClass: 'hd-tile--number' });
    root._openControls = () => openNumberSheet(root._ctx ?? ctx);
    root._refs = refs;
    this.update(root, ctx);
    return root;
  },
  update(root, ctx) {
    if (!root._refs) return;
    updateTile(root, root._refs, {
      ...ctx,
      openControlsSheet: root._openControls,
      // A number has nothing to toggle — tap and hold both reach the slider.
      actions: {
        tap: { action: 'control-sheet' },
        hold: { action: 'control-sheet' },
        ...Object.fromEntries(
          Object.entries(ctx.actions ?? {}).filter(([, action]) => action != null),
        ),
      },
    });
    // The value line is this card's control (tap opens the slider), so it
    // has to say something true when there is no number: the generic "—"
    // for an entity the house cannot speak for read as a value with nothing
    // in it — a name at the foot under an absent control. Offline says
    // offline in the shared spelling; an input_number that has never been
    // set says so instead of "Unknown".
    const state = ctx.state;
    if (isUnavailable(state)) {
      setText(root._refs.valueNode, 'Unavailable');
    } else if (isUnknown(state)) {
      setText(root._refs.valueNode, 'Not set');
    }
  },
};

/** The number's depth: the labelled slider, in the sheet. */
export function openNumberSheet(ctx) {
  const entityId = ctx.config?.entity_id;
  if (!entityId) return;
  const state = ctx.states?.[entityId] ?? ctx.state;
  const attributes = state?.attributes ?? {};
  const slider = createSlider({
    value: Number(state?.state) || 0,
    min: Number(attributes.min ?? 0),
    max: Number(attributes.max ?? 100),
    step: Number(attributes.step ?? 1),
    label: 'Value',
    onCommit: (value) => {
      const domain = entityId.split('.')[0];
      ctx.callService(domain, 'set_value', {
        target: { entity_id: entityId },
        serviceData: { value },
      }).catch((error) => ctx.notify?.(error?.message ?? 'Could not set value', 'error'));
    },
  });
  return openControlSheet({
    title: friendlyName(state, ctx.config, entityId),
    children: [slider.root],
  });
}

export const textWidget = {
  type: 'text-input',
  displayName: 'Text input',
  category: 'entity',
  defaultSize: { w: 4, h: 2 },
  minSize: { w: 3, h: 1 },
  supportedDomains: ['input_text'],
  configSchema: [
    { key: 'entity_id', type: 'entity', label: 'Entity', required: true,
      domains: ['input_text'] },
    { key: 'name', type: 'text', label: 'Name override' },
  ],
  render(ctx) {
    const input = el('input', { class: 'hd-input', attrs: { type: 'text', ...NAME } });
    input.addEventListener('pointerdown', (event) => event.stopPropagation());
    input.addEventListener('change', () => {
      const live = ctx.element?._ctx ?? ctx;
      trackPress(input, live
        .callService('input_text', 'set_value', {
          target: { entity_id: live.config.entity_id },
          serviceData: { value: input.value },
        }))
        .catch((error) => live.notify?.(error?.message ?? 'Could not set value', 'error'));
    });

    const { root, refs } = createTile(ctx, {
      extraClass: 'hd-tile--textinput',
      body: el('div', { class: 'hd-textinput', children: [input] }),
    });
    root._refs = { ...refs, input };
    this.update(root, ctx);
    return root;
  },
  update(root, ctx) {
    const refs = root._refs;
    if (!refs) return;
    updateTile(root, refs, ctx);
    // Never overwrite what someone is typing.
    if (document.activeElement !== refs.input) refs.input.value = ctx.state?.state ?? '';
    setText(refs.valueNode, '');
  },
};

export const datetimeWidget = {
  type: 'datetime',
  displayName: 'Date / time input',
  category: 'entity',
  defaultSize: { w: 4, h: 2 },
  minSize: { w: 3, h: 1 },
  supportedDomains: ['input_datetime'],
  configSchema: [
    { key: 'entity_id', type: 'entity', label: 'Entity', required: true,
      domains: ['input_datetime'] },
    { key: 'name', type: 'text', label: 'Name override' },
  ],
  render(ctx) {
    const input = el('input', { class: 'hd-input', attrs: { type: 'datetime-local' } });
    input.addEventListener('pointerdown', (event) => event.stopPropagation());
    input.addEventListener('change', () => {
      const live = ctx.element?._ctx ?? ctx;
      const [date, time] = input.value.split('T');
      trackPress(input, live
        .callService('input_datetime', 'set_datetime', {
          target: { entity_id: live.config.entity_id },
          serviceData: { date, time: time ? `${time}:00` : undefined },
        }))
        .catch((error) => live.notify?.(error?.message ?? 'Could not set', 'error'));
    });

    const { root, refs } = createTile(ctx, {
      extraClass: 'hd-tile--datetime',
      body: el('div', { class: 'hd-datetime', children: [input] }),
    });
    root._refs = { ...refs, input };
    this.update(root, ctx);
    return root;
  },
  update(root, ctx) {
    const refs = root._refs;
    if (!refs) return;
    updateTile(root, refs, ctx);
    if (document.activeElement !== refs.input && ctx.state?.state) {
      refs.input.value = String(ctx.state.state).replace(' ', 'T').slice(0, 16);
    }
    // The field is the value. The state line was repeating the raw
    // "2026-08-19 09:30:00" over it (or a dash when nothing was set) — the
    // text and select inputs already keep theirs quiet; this one joins them.
    setText(refs.valueNode, '');
  },
};
