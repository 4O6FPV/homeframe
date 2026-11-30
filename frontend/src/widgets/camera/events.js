/**
 * Camera — the event strip's content: Frigate's events ranked, folded and
 * drawn as chips (with or without thumbnails).
 */

import { el, icon as iconEl } from '../../core/dom.js';
import { formatTime } from '../../core/format.js';
import { ICONS } from '../../core/icons.js';
import { currentTier } from '../../core/motion.js';

/* --- the event strip's order: what matters, then when ---------------------
 *
 * Frigate hands events back newest-first, and pure recency made `speech` the
 * dominant chip everywhere — the frontdoor's strip was five speech events
 * deep while the person and the dog sat off the end of it. The strip is a
 * glance surface, so it orders by what deserves the glance; the expanded
 * view keeps raw recency, because full-screen is where you reconstruct what
 * actually happened, in order.
 */

/** Frigate object labels that are vehicles. */
const VEHICLE_LABELS = new Set(['car', 'truck', 'bus', 'motorcycle', 'bicycle', 'vehicle']);
/** Frigate object labels that are animals. */
const ANIMAL_LABELS = new Set([
  'dog', 'cat', 'bird', 'animal', 'squirrel', 'rabbit', 'deer', 'fox', 'raccoon',
  'horse', 'cow', 'goat', 'bear',
]);
/**
 * Frigate 0.16 audio detections share /api/events with objects and are told
 * apart only by label. `bark` is here, not with the animals: the dog *object*
 * is labelled `dog`; `bark` is the microphone hearing one.
 */
const AUDIO_LABELS = new Set([
  'speech', 'bark', 'yell', 'scream', 'crying', 'laughing', 'babbling', 'music',
  'fire_alarm', 'smoke_alarm', 'car_alarm', 'glass_breaking', 'sound',
]);

const RANK = { person: 0, vehicle: 1, animal: 2, unknown: 3, audio: 4 };

/** person > vehicle > animal > (anything new Frigate learns) > sounds. */
export function eventRank(label) {
  const name = String(label ?? '').toLowerCase();
  if (name === 'person') return RANK.person;
  if (VEHICLE_LABELS.has(name)) return RANK.vehicle;
  if (ANIMAL_LABELS.has(name)) return RANK.animal;
  if (AUDIO_LABELS.has(name)) return RANK.audio;
  // An unknown label is an *object* Frigate was taught after this list was
  // written — a package, a possum. It outranks the ambient soundscape and
  // sits below the things the strip explicitly cares about.
  return RANK.unknown;
}

/** The strip's comparator: by rank, then newest first within a rank. */
export function compareEvents(a, b) {
  const byRank = eventRank(a?.label) - eventRank(b?.label);
  if (byRank) return byRank;
  return (b?.start_time ?? 0) - (a?.start_time ?? 0);
}

/**
 * Fold runs of the same audio label into one chip with a count.
 *
 * Input is Frigate's raw newest-first list; "consecutive" means consecutive
 * in that timeline, so `speech, bark, speech` stays three chips — the bark
 * between them is information the fold must not erase. Each group is
 * represented by its newest event (the thumbnail and time shown), with the
 * run length riding along. Objects never collapse: two person events are two
 * visits.
 */
export function collapseEvents(events) {
  const chips = [];
  for (const event of events) {
    const previous = chips.at(-1);
    if (
      previous &&
      eventRank(event?.label) === RANK.audio &&
      previous.event?.label === event?.label
    ) {
      previous.count += 1;
      continue;
    }
    chips.push({ event, count: 1 });
  }
  return chips;
}

/** Collapse, then rank: the strip's whole pipeline in one call. */
export function stripChips(events) {
  return collapseEvents(events).sort((a, b) => compareEvents(a.event, b.event));
}

/**
 * Whether the *tile's* event chips carry thumbnails.
 *
 * USER-REPORTED, from the small panels: "maybe we dont need to load the person
 * speech things since the screen is small so they take up a ton of room...
 * maybe if we make a camera large we can show them? but maybe just as chips
 * like 'speech' or 'person' no image and then you can click it to see that
 * event, take some load off?" A text chip is that request literally: label and
 * time, no <img> element at all, so the thumbnail is neither fetched nor
 * decoded — the "take some load off" half — and the chip shrinks to its words,
 * which is the "ton of room" half. The tap is unchanged: it still opens the
 * event in the expanded view.
 *
 * Explicit config wins in both directions. Left unset, the answer follows the
 * panel's resolved tier — the same `data-tier` the whole runtime paints by —
 * because "the screen is small" and "the tier is low" name the same panels in
 * this house. Expanded never asks this function: a large camera has the room
 * ("maybe if we make a camera large we can show them"), so the expanded strip
 * always keeps its pictures.
 *
 * Composes with `show_events` by having nothing to say: that switch decides
 * whether the tile has a strip at all, this one decides how the strip's chips
 * dress. Strip off, this option is simply never consulted until the camera is
 * expanded — and expanded does not ask.
 */
export function wantsEventThumbnails(config, tier = currentTier()) {
  if (config?.event_thumbnails === true) return true;
  if (config?.event_thumbnails === false) return false;
  return tier !== 'low';
}

export function renderEvents(container, rawEvents, ctx, { expanded = false, onSelect = null } = {}) {
  // Raw recency while expanded, ranked-and-collapsed on the tile.
  const chips = expanded
    ? rawEvents.map((event) => ({ event, count: 1 }))
    : stripChips(rawEvents);
  // Pictures always while expanded; on the tile, only when the config or the
  // panel's tier says so — see wantsEventThumbnails.
  const thumbnails = expanded || wantsEventThumbnails(ctx.config);

  // Rebuild only when the events actually changed.
  //
  // The strip refreshes every thirty seconds and almost always gets the same
  // events back. Replacing the buttons anyway threw away the decoded
  // thumbnails and re-fetched them, so the row under every camera blinked on
  // a timer whether or not anything had happened. The mode is part of the
  // signature: expanding reorders the same events, and that *is* a change.
  const signature =
    (expanded ? 'raw|' : 'ranked|') +
    // The chip mode is part of the signature too: the panel can step its tier
    // down mid-session (TierController.verify), and a strip that skipped the
    // rebuild because the events matched would keep decoding thumbnails the
    // tier had just given up.
    (thumbnails ? 'thumbs|' : 'text|') +
    chips
      .map(({ event, count }) => `${event.id}:${event.end_time ?? ''}:${count}`)
      .join(',');
  if (container.dataset.signature === signature) return;
  container.dataset.signature = signature;

  if (!chips.length) {
    container.replaceChildren();
    return;
  }
  container.replaceChildren(
    ...chips.map(({ event, count }) => {
      // "speech ×4" — one chip carrying the whole run, count and all.
      const label = count > 1 ? `${event.label} ×${count}` : event.label ?? '';
      return el('button', {
        class: thumbnails ? 'hd-camera__event' : 'hd-camera__event hd-camera__event--text',
        attrs: {
          type: 'button',
          title: `${label} — ${formatTime(event.start_time)}`,
          'data-event-id': event.id,
        },
        // A floor-height <button> that swallowed its tap was a dead
        // interactive across the tile's whole bottom band. The tap now goes
        // to the event's view — the widget's selectEvent, which expands the
        // camera and lands on this same event in the as-it-happened strip.
        on: onSelect
          ? {
              click: (clickEvent) => {
                clickEvent.stopPropagation();
                onSelect(event);
              },
            }
          : undefined,
        children: [
          // A text chip gets no <img> AT ALL — an element with a `src` is a
          // fetch and a decode whether or not anyone wanted the picture, and
          // "no image ... take some load off" asks for the work to not happen,
          // not for the picture to be hidden.
          thumbnails
            ? event.has_snapshot
              ? el('img', {
                  class: 'hd-camera__event-thumb',
                  attrs: {
                    src: ctx.frigate.eventThumbnailUrl(event.id),
                    alt: '',
                    loading: 'lazy',
                    decoding: 'async',
                  },
                })
              : iconEl(ICONS.alert, { size: 18 })
            : null,
          el('span', { class: 'hd-camera__event-label', text: label }),
          el('span', { class: 'hd-camera__event-time', text: formatTime(event.start_time) }),
        ],
      });
    }),
  );
}
