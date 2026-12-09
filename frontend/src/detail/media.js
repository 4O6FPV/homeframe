/**
 * Media detail — what is playing, and where.
 *
 * The "where" is the part that other dashboards leave out and the part people
 * actually want. A house with speakers in four rooms is not asking "is this
 * playing"; it is asking "is this playing in the bedroom, and can it stop". So
 * the rooms are a first-class column: every speaker that could join, each with
 * its own volume, and joining or leaving is one tap.
 *
 * Grouping is done with the media_player `join`/`unjoin` services, which Sonos,
 * Chromecast, HEOS and Squeezebox all implement. A player that does not support
 * it advertises no `GROUPING` feature, and its row simply has no join control
 * rather than a button that fails — the same rule the light screen follows for
 * color modes.
 *
 * The screen is live. It repaints from every state batch through the
 * `openDetail` update contract, and between batches the scrub line glides on
 * the same 1s motion-tier-gated ticker the dock uses — a full-page player
 * whose progress stands still for a whole song reads as stuck.
 */

import { NAME, el, icon as iconEl, resolvePicture } from '../core/dom.js';
import { friendlyName, isUnavailable, isolate } from '../core/format.js';
import { ICONS } from '../core/icons.js';
import { motionProfile } from '../core/motion.js';
import { groupOf, playerPhase, speakersFor } from '../core/playing.js';
// A module cycle on purpose: the dock already imports `progressOf`/`groupOf`
// from here, and both files use the other's exports strictly inside function
// bodies, which ESM resolves without ordering hazards. The alternative was a
// second copy of the stale-position arithmetic, which is how two progress
// lines drift apart.
import { liveProgressOf } from '../runtime/nowplaying.js';
import { createSlider } from '../core/slider.js';
import { openMusicSearch } from '../pages/music-lazy.js';
import { detailSection, openDetail } from './screen.js';

/** `supported_features` bits we care about. HA's MediaPlayerEntityFeature. */
export const FEATURE = {
  PAUSE: 1,
  PREVIOUS: 16,
  NEXT: 32,
  VOLUME_SET: 4,
  PLAY: 16384,
  GROUPING: 524288,
};

export function supports(state, feature) {
  const bits = state?.attributes?.supported_features;
  return Number.isFinite(bits) ? Boolean(bits & feature) : false;
}

// `groupOf` moved to core/playing.js (C2-core), where the one answer to "which
// rooms" lives. It is re-exported here because runtime/nowplaying.js:28 imports
// it from this path and that file belongs to another lane this week; batch 1a
// repoints it and deletes this line.
export { groupOf };

export function progressOf(state) {
  const attributes = state?.attributes ?? {};
  const duration = attributes.media_duration;
  const position = attributes.media_position;
  if (!Number.isFinite(duration) || duration <= 0 || !Number.isFinite(position)) return null;
  return Math.min(1, Math.max(0, position / duration));
}

export function formatTime(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return '';
  const whole = Math.floor(seconds);
  const minutes = Math.floor(whole / 60);
  return `${minutes}:${String(whole % 60).padStart(2, '0')}`;
}

/**
 * The identity of what is playing, for deciding whether the track changed.
 *
 * The content id is authoritative where it exists; the title is the fallback
 * for integrations that report nothing else. A track change swaps the art and
 * text and snaps the scrub line — a bar sliding leftwards for a second would
 * depict the song rewinding.
 */
export function trackKey(state) {
  const attributes = state?.attributes ?? {};
  return String(attributes.media_content_id ?? attributes.media_title ?? '');
}

function transportButton(label, path, onClick, { primary = false, enabled = true } = {}) {
  return el('button', {
    class: ['hd-transport__btn', primary ? 'is-primary' : null],
    attrs: { type: 'button', 'aria-label': label, disabled: enabled ? null : 'true' },
    children: [iconEl(path, { size: primary ? 30 : 24 })],
    on: { click: onClick },
  });
}

function roomRow(entityId, ctx, { leader, joined, onJoin, onLeave }) {
  const state = ctx.states?.[entityId] ?? null;
  const name = friendlyName(state, {}, entityId);
  const unavailable = isUnavailable(state) || !state;
  let isJoined = joined;

  const canSetVolume = !unavailable && supports(state, FEATURE.VOLUME_SET);
  const startLevel = Math.round((state?.attributes?.volume_level ?? 0) * 100);
  // The row says its number: a bar with no figure leaves "how loud" to the
  // eye, and two rows at 40% and 45% are the same bar from across the room.
  // Follows the finger while dragging, then the device.
  const level = el('span', {
    class: 'hd-room__level',
    text: canSetVolume ? `${startLevel}%` : '',
  });
  const volume = createSlider({
    value: startLevel,
    label: `${isolate(name)} volume`,
    disabled: !canSetVolume,
    onInput: (percent) => {
      level.textContent = `${Math.round(percent)}%`;
    },
    onCommit: (percent) =>
      ctx
        .callService('media_player', 'volume_set', {
          target: { entity_id: entityId },
          serviceData: { volume_level: percent / 100 },
        })
        .catch((error) => ctx.notify?.(error?.message ?? 'Could not set volume', 'error')),
  });
  volume.root.classList.add('hd-room__volume');

  const status = el('span', {
    text: entityId === leader ? 'Playing from here' : joined ? 'Joined' : 'Not playing',
  });

  const toggle = el('button', {
    class: 'hd-room__name',
    attrs: {
      type: 'button',
      'aria-pressed': joined ? 'true' : 'false',
      // The leader cannot leave its own group without stopping playback, so it
      // is shown as the source rather than as something you can switch off.
      disabled: entityId === leader ? 'true' : null,
    },
    children: [
      el('span', {
        class: 'hd-room__icon',
        children: [iconEl(ICONS.speaker ?? ICONS.mediaPlayer, { size: 20 })],
      }),
      el('span', {
        class: 'hd-room__text',
        children: [el('b', { text: name, attrs: { ...NAME } }), status],
      }),
    ],
    on: { click: () => (isJoined ? onLeave(entityId) : onJoin(entityId)) },
  });

  const root = el('div', {
    class: ['hd-room', joined ? 'is-on' : null, unavailable ? 'is-unavailable' : null],
    attrs: { 'data-entity': entityId },
    children: [toggle, volume.root, level],
  });

  return {
    root,
    /** Re-mark the row from live state: joined, leader wording, level. */
    update(next, members) {
      const nowUnavailable = isUnavailable(next) || !next;
      isJoined = members.includes(entityId);
      root.classList.toggle('is-on', isJoined);
      root.classList.toggle('is-unavailable', nowUnavailable);
      toggle.setAttribute('aria-pressed', isJoined ? 'true' : 'false');
      status.textContent =
        entityId === leader ? 'Playing from here' : isJoined ? 'Joined' : 'Not playing';
      // Finger-guarded inside the slider itself: a level under a thumb is the
      // thumb's until it lifts.
      const nowLevel = next?.attributes?.volume_level;
      if (Number.isFinite(nowLevel)) {
        volume.setValue(Math.round(nowLevel * 100));
        // The slider refuses a value while a finger is on it; the figure
        // follows the slider's own answer so the two never disagree.
        level.textContent = `${volume.root.getAttribute('aria-valuenow')}%`;
      }
    },
  };
}

export function openMediaDetail(entityId, ctx, { speakers = null, origin = null } = {}) {
  const state = ctx.states?.[entityId] ?? null;
  const name = friendlyName(state, {}, entityId);

  const call = (service, data = {}, target = entityId) =>
    ctx
      .callService('media_player', service, {
        target: { entity_id: target },
        serviceData: data,
      })
      .catch((error) => ctx.notify?.(error?.message ?? 'Could not control playback', 'error'));

  // --- what is playing -----------------------------------------------------

  const blankArt = () =>
    el('div', {
      class: 'hd-art hd-art--blank',
      children: [iconEl(ICONS.speaker ?? ICONS.mediaPlayer, { size: 64 })],
    });
  const buildArt = (attributes) => {
    // Through the backend's picture proxy: HA's host-relative art URLs 404
    // against the panel's own origin, which painted a blank where the cover
    // belonged on every screen in the house.
    const artUrl = resolvePicture(entityId, attributes?.entity_picture);
    if (!artUrl) return blankArt();
    const img = el('img', {
      class: 'hd-art',
      attrs: { src: artUrl, alt: '', decoding: 'async' },
      on: {
        // A URL that stops answering degrades to the speaker glyph rather
        // than the browser's broken-image face. `art` has to follow the swap,
        // or the next track change would replaceWith() a detached node and
        // strand the blank square forever.
        error: () => {
          const fallback = blankArt();
          img.replaceWith(fallback);
          if (art === img) art = fallback;
        },
      },
    });
    return img;
  };

  let art = buildArt(state?.attributes);
  let shownArtUrl = resolvePicture(entityId, state?.attributes?.entity_picture);
  let shownTrack = trackKey(state);

  const titleNode = el('b', { attrs: { ...NAME } });
  const artistNode = el('span');
  const fill = el('i');
  const scrub = el('div', { class: 'hd-scrub', children: [fill] });
  const positionNode = el('span');
  const durationNode = el('span');
  const times = el('div', { class: 'hd-times', children: [positionNode, durationNode] });

  /* The scrub glides instead of stepping: the stylesheet carries a 1s linear
   * transition on the fill, and this repaints the played fraction so there is
   * always a next value to glide to. Time only runs forwards — a seek back or
   * a track change snaps rather than depicting the song rewinding. */
  let lastProgress = null;
  const paintProgress = (current) => {
    // The dock's own stale-position rule (`media_position` advanced by the
    // time since it was reported, while actually playing), imported rather
    // than copied so the dock's line and this one can never disagree.
    const progress = liveProgressOf(current);
    scrub.hidden = progress === null;
    times.hidden = progress === null;
    if (progress === null) {
      lastProgress = null;
      return;
    }
    scrub.classList.toggle('is-snap', lastProgress === null || progress < lastProgress);
    lastProgress = progress;
    fill.style.width = `${(progress * 100).toFixed(1)}%`;
    const duration = current?.attributes?.media_duration;
    positionNode.textContent = formatTime(progress * duration);
    durationNode.textContent = formatTime(duration);
  };

  /* The same 1s motion-tier-gated ticker the dock runs: one style write per
   * second while playing, nothing at all while paused or on the low tier —
   * honest steps are what a panel with no transforms to spend was promised. */
  let ticker = 0;
  const syncTicker = (current) => {
    const wanted =
      playerPhase(current) === 'playing' &&
      progressOf(current) !== null &&
      motionProfile().transforms;
    if (wanted && !ticker) {
      ticker = setInterval(() => {
        const shown = lastCtxStates?.[entityId];
        if (shown) paintProgress(shown);
      }, 1000);
    } else if (!wanted && ticker) {
      clearInterval(ticker);
      ticker = 0;
    }
  };
  let lastCtxStates = ctx.states ?? {};

  const previousButton = transportButton('Previous', ICONS.previous,
    () => call('media_previous_track'),
    { enabled: supports(state, FEATURE.PREVIOUS) });
  const nextButton = transportButton('Next', ICONS.next,
    () => call('media_next_track'),
    { enabled: supports(state, FEATURE.NEXT) });
  const playButton = transportButton(
    playerPhase(state) === 'playing' ? 'Pause' : 'Play',
    playerPhase(state) === 'playing' ? ICONS.pause : ICONS.play,
    () => call(playerPhase(lastCtxStates?.[entityId]) === 'playing' ? 'media_pause' : 'media_play'),
    { primary: true },
  );

  const transport = el('div', {
    class: 'hd-transport',
    children: [previousButton, playButton, nextButton],
  });

  const paintText = (current) => {
    const attributes = current?.attributes ?? {};
    const playing = playerPhase(current) === 'playing';
    titleNode.textContent = attributes.media_title || (playing ? 'Playing' : 'Nothing playing');
    artistNode.textContent = [attributes.media_artist, attributes.media_album_name]
      .filter(Boolean)
      .map(isolate)
      .join(' · ');
  };
  paintText(state);

  const nowPlaying = el('div', {
    class: 'hd-now',
    children: [
      art,
      el('div', { class: 'hd-now__text', children: [titleNode, artistNode] }),
      scrub,
      times,
      transport,
    ],
  });
  paintProgress(state);

  // --- where ---------------------------------------------------------------

  const canGroup = supports(state, FEATURE.GROUPING);
  /* The rooms this sheet is about. A caller that names a set (a tile with
   * authored `entity_ids`) has named intent and wins; everyone else gets the
   * derivation, because a sheet that lists every media_player the panel is
   * subscribed to is the "1 of 9" — CHROME_DOMAINS subscribes the whole house.
   * The subject is first either way: it is the row that explains the others. */
  const rooms = Array.isArray(speakers)
    ? [entityId, ...speakers.filter((id) => id !== entityId)]
    : speakersFor(entityId, ctx.dashboard, ctx.states, { registry: ctx.registry });
  const members = groupOf(state, entityId);
  /* The header counts members it is actually LISTING: `speakersFor` drops a
   * television and a stateless id, and a number that counts rooms the sheet
   * does not draw is the "1 of 9" bug pointing the other way. */
  const here = (list) => list.filter((id) => rooms.includes(id)).length;

  const roomRows = canGroup
    ? rooms.map((id) =>
        roomRow(id, ctx, {
          leader: entityId,
          joined: members.includes(id),
          onJoin: (target) => call('join', { group_members: [target] }, entityId),
          onLeave: (target) => call('unjoin', {}, target),
        }),
      )
    : [];

  const side = canGroup
    ? detailSection(`Playing in ${here(members)} of ${rooms.length}`, [
        el('div', { class: 'hd-speakers', children: roomRows.map((row) => row.root) }),
      ])
    : detailSection('', [
        el('p', {
          class: 'hd-detail__note',
          text: 'This player cannot be grouped with others.',
        }),
      ]);
  const sideLabel = side.querySelector('.hd-detail__label');

  const body = el('div', {
    class: 'hd-detail__split',
    children: [el('div', { class: 'hd-detail__dial hd-detail__dial--wide', children: [nowPlaying] }), side],
  });

  // Offered only where there is something to search. A house without Music
  // Assistant gets no button rather than a button that reports a fault when
  // pressed — and the check is cheap and never fails, by design.
  const searchButton = el('button', {
    class: 'hd-btn hd-detail__action',
    attrs: { type: 'button', hidden: 'hidden' },
    children: [iconEl(ICONS.search, { size: 18 }), el('span', { text: 'Search' })],
    // This screen knows which speaker it is about, so the search screen's
    // room chips start with that room pressed — the kitchen panel's search
    // should not make somebody pick "Kitchen" every time.
    on: { click: () => openMusicSearch(ctx, { origin: searchButton, preferName: name }) },
  });
  ctx.api?.musicStatus?.().then((status) => {
    if (status?.available) searchButton.hidden = false;
  }).catch(() => {});

  /** The update contract: repaint everything the state can move. */
  const update = (states) => {
    lastCtxStates = states ?? {};
    const current = lastCtxStates[entityId] ?? null;

    // Track change: swap the art and the words, snap the scrub.
    const nowTrack = trackKey(current);
    const nowArtUrl = resolvePicture(entityId, current?.attributes?.entity_picture);
    if (nowTrack !== shownTrack || nowArtUrl !== shownArtUrl) {
      shownTrack = nowTrack;
      shownArtUrl = nowArtUrl;
      const next = buildArt(current?.attributes);
      art.replaceWith(next);
      art = next;
      lastProgress = null;
    }
    paintText(current);

    // Play/pause narrates the state, whoever changed it: glyph, label, times.
    const playing = playerPhase(current) === 'playing';
    playButton.setAttribute('aria-label', playing ? 'Pause' : 'Play');
    playButton.replaceChildren(iconEl(playing ? ICONS.pause : ICONS.play, { size: 30 }));
    if (supports(current, FEATURE.PREVIOUS)) previousButton.removeAttribute('disabled');
    else previousButton.setAttribute('disabled', 'true');
    if (supports(current, FEATURE.NEXT)) nextButton.removeAttribute('disabled');
    else nextButton.setAttribute('disabled', 'true');

    paintProgress(current);
    syncTicker(current);

    // Re-mark the rooms: who joined, who left, each row's own level.
    const nowMembers = groupOf(current, entityId);
    for (const row of roomRows) {
      row.update(lastCtxStates[row.root.dataset.entity] ?? null, nowMembers);
    }
    if (sideLabel && canGroup) {
      sideLabel.textContent = `Playing in ${here(nowMembers)} of ${rooms.length}`;
    }
    screen.setSubtitle(canGroup && here(nowMembers) > 1 ? `${here(nowMembers)} rooms` : '');
  };

  const screen = openDetail({
    title: name,
    subtitle: canGroup && here(members) > 1 ? `${here(members)} rooms` : '',
    body,
    actions: [searchButton],
    origin,
    update,
    onClose: () => {
      if (ticker) clearInterval(ticker);
      ticker = 0;
    },
  });
  screen.root.dataset.domain = 'media_player';
  syncTicker(state);
  return screen;
}
