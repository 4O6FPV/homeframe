/**
 * The strip's chips as DOM — one element per spec, and the fold chip at the
 * end of the row. Split out of `statusWidget.update` (`widget.js`).
 */

import { NAME, el, icon as iconEl } from '../../core/dom.js';
import { isolate } from '../../core/format.js';
import { ICONS } from '../../core/icons.js';
import { initialsFor } from '../people.js';
import { openMoreSheet } from './sheets.js';

/** A person's face on a chip: the photo, or the initials when there is none.
 *
 * The initials are drawn by the stylesheet (`data-initials`, summary-strip.css),
 * not written: as text they were visible words the chip's name never says, and
 * WCAG 2.5.3 (Label in Name; axe `label-content-name-mismatch`) wants the name to
 * contain what is shown. They are a face, not a word. */
function personPhoto(person) {
  return el('span', {
    class: ['hd-summary__chip-photo', person.home ? null : 'is-away'],
    children: [
      person.picture
        ? el('img', {
            attrs: { src: person.picture, alt: '', decoding: 'async' },
            on: { error: (event) => event.target.replaceWith(
              el('span', { class: 'hd-summary__chip-initials', attrs: { 'data-initials': initialsFor(person.fullName), 'aria-hidden': 'true' } }),
            ) },
          })
        : el('span', { class: 'hd-summary__chip-initials', attrs: { 'data-initials': initialsFor(person.fullName), 'aria-hidden': 'true' } }),
    ],
  });
}

/** One element per spec, in consequence order — the order the fold reads. */
export function buildChipEls(specs) {
  return specs.map((spec) => {
    if (spec.kind === 'person') {
      const person = spec.person;
      return el('button', {
        class: ['hd-summary__chip', 'hd-summary__chip--person', person.home ? null : 'is-away'],
        attrs: {
          type: 'button',
          'data-category': spec.category,
          'aria-label': `${isolate(person.fullName)} — ${[person.label, person.since].filter(Boolean).join(' · ')}`,
        },
        children: [
          personPhoto(person),
          el('span', { class: 'hd-summary__chip-label', text: person.name, attrs: { ...NAME } }),
        ],
        on: { click: spec.open },
      });
    }
    if (spec.kind === 'people') {
      return el('button', {
        class: ['hd-summary__chip', 'hd-summary__chip--person'],
        attrs: { type: 'button', 'data-category': spec.category, 'aria-label': spec.label },
        children: [
          el('span', { class: 'hd-summary__chip-stack',
            children: spec.people.slice(0, 3).map((person) => personPhoto(person)) }),
          el('span', { class: 'hd-summary__chip-label', text: spec.label }),
        ],
        on: { click: spec.open },
      });
    }
    const body = [
      el('span', {
        class: 'hd-summary__chip-icon',
        children: [iconEl(spec.icon, { size: 20 })],
      }),
      el('span', { class: 'hd-summary__chip-label', text: spec.label }),
    ];
    /* A report is a <span>, not a disabled <button>.
     *
     * `disabled` was the old answer and it is the wrong one twice over: it
     * grays the chip, so the most urgent thing on the strip reads as the
     * least available; and it still announces a button, so a screen reader
     * offers a control that does not exist. A door standing open is not an
     * unavailable action — it is information, at full strength. */
    if (spec.report) {
      return el('span', {
        class: [
          'hd-summary__chip',
          `hd-summary__chip--${spec.tone}`,
          'hd-summary__chip--report',
          spec.critical ? 'is-critical' : null,
        ],
        attrs: { 'data-category': spec.category, 'data-report': 'true', role: 'status' },
        children: body,
      });
    }
    return el('button', {
      class: [
        'hd-summary__chip',
        `hd-summary__chip--${spec.tone}`,
        spec.critical ? 'is-critical' : null,
      ],
      attrs: {
        type: 'button',
        'data-category': spec.category,
        // A chip with nowhere to go says so rather than looking pressable and
        // doing nothing — the doctrine is "every chip is a control", and the
        // honest exception is marked, not faked.
        ...(spec.open ? {} : { disabled: '' }),
        /* The bar is folded away behind this chip: the stylesheet turns
         * its chevron up (the bar is below; the tap brings it up) and the
         * name says what the tap does as well as what the chip counts.
         * The visible label leads, because WCAG 2.5.3 (Label in Name)
         * wants the accessible name to CONTAIN the visible text — a chip
         * reading "Office playing" that announced only "Show the playback
         * bar" is a voice user naming a control that is not there.
         * The count is this board's own music players (D2, batch 1a). */
        ...(spec.folded
          ? { 'data-dock': 'folded', 'aria-label': `${spec.label} — show the playback bar` }
          : {}),
      },
      children: [
        ...body,
        // The chevron is the promise. It appears only where a tap genuinely
        // lands somewhere, so the strip can be read without touching it.
        spec.open
          ? el('span', {
            class: 'hd-summary__chip-go',
            attrs: { 'aria-hidden': 'true' },
            children: [iconEl(ICONS.chevronRight ?? ICONS.chevronDown, { size: 16 })],
          })
          : null,
      ],
      on: spec.open ? { click: spec.open } : {},
    });
  });
}

export function buildMoreChip(refs) {
  // The fold chip rides at the end of the row, hidden until the measuring
  // pass finds chips that do not fit. It never animates in — it appears as
  // part of a re-fold, not as news of its own.
  const more = el('button', {
    class: ['hd-summary__chip', 'hd-summary__chip--more'],
    attrs: { type: 'button', 'data-category': 'more' },
    on: { click: () => openMoreSheet(refs) },
  });
  more.hidden = true;
  return more;
}
