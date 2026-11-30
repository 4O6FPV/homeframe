/**
 * The status strip's builder fields. Split out of the widget object in
 * `widget.js` so the strip's behaviour reads without its form.
 */

import { DEFAULT_CATEGORIES } from './categories.js';

export const statusConfigSchema = [
  {
    key: 'categories',
    type: 'select',
    label: 'Report',
    multiple: true,
    default: DEFAULT_CATEGORIES,
    options: DEFAULT_CATEGORIES,
  },
  {
    key: 'exclude',
    type: 'entity-list',
    label: 'Never report',
    default: [],
  },
  {
    key: 'alerts',
    type: 'boolean',
    label: 'Include alerts',
    default: true,
  },
  {
    key: 'weather_entity',
    type: 'entity',
    label: 'Outside temperature from',
    default: '',
  },
  {
    key: 'quiet_text',
    type: 'text',
    label: 'When nothing to report',
    default: 'All quiet',
  },
  {
    key: 'scenes',
    type: 'entity-list',
    label: 'Scene chips in the band',
    default: [],
  },
  {
    // The D grammar's photo chips: who is home, as faces on the strip.
    key: 'show_people',
    type: 'boolean',
    label: 'People as photo chips',
    default: true,
  },
  {
    // Off by owner's instruction, and the master switch for the two fields
    // below it — they are its settings and mean nothing while it is off. See
    // the overrule in `UNRESPONSIVE`. Worded for somebody who has never heard
    // the word "unavailable": what a household notices is that a thing has
    // stopped answering.
    key: 'unresponsive',
    type: 'boolean',
    label: 'Report things that stop answering',
    default: false,
  },
  {
    key: 'unresponsive_after',
    type: 'number',
    label: 'Say a thing is unresponsive after (minutes)',
    default: 15,
    min: 0,
    max: 1440,
  },
  {
    // Off by default: a TV that is off, and a Plex app nobody has opened
    // today, both report "unavailable" and neither is broken. See
    // `RESTING_UNAVAILABLE_DOMAINS`.
    key: 'unresponsive_media',
    type: 'boolean',
    label: 'Also report TVs and speakers that stop answering',
    default: false,
  },
];
