/**
 * What is playing at the window (pages/window.js): media mode, where the whole
 * face becomes now playing with the TV's remote beside it (the living-room
 * tablet), and the chip a new track in this room shows for a few seconds.
 */

import { createLayer, layerOf } from '../core/layer.js';
import { lazyPart } from '../core/lazy.js';
import { el, NAME, resolvePicture } from '../core/dom.js';
import { isolate } from '../core/format.js';
import { nowPlayingShown } from '../core/now-playing-pref.js';
import { groupOf, playerPhase } from '../core/playing.js';
import { isResting } from '../core/rest.js';
import { isTvTile } from './window-common.js';
import { mediaStage, roomName, shareable, sourceFor } from './window-media.js';
import { isPhoneFace } from './window-phone.js';
import { setBackground } from '../core/picture-bg.js';

/** The Now Playing card (#128), on demand: fetched ahead after the first paint (core/lazy.js). */
export const nowPlayingPart = lazyPart('now playing card', () => import('./window-nowplaying.js'));

/** The now-playing part of a window face: `w` is the face's shared state (pages/window.js). */
export function installPlaying(w) {
  const { config, root } = w;

  /* --- media mode and handheld (the tablet) ----------------------------- */

  let stage = null;
  // What was showing when somebody closed media mode: it stays closed until
  // that changes (a new track, the TV in another app), not for a timer.
  let dismissedMedia = null;
  // Not on a phone: the stage is a room's tablet's evening face (the TV's
  // remote over a landscape glass). On a phone it covered the whole board, its
  // parts drawn over the pill, the faces and the menu (crawl FIT, 390x844), and
  // a phone has its own player for what is playing.
  if (config.media?.entity && !isPhoneFace(config)) {
    stage = mediaStage(w.live, config.media, w.speakers().includes(config.media.entity)
      ? w.speakers() : [config.media.entity, ...w.speakers()], {
      onClose: () => {
        dismissedMedia = mediaKey(w.live.states);
        paintStage(w.live.states);
      },
      onFind: (room) => w.openFindMusic(room, null),
      onWatch: () => w.openWatch(null),
    });
    if (stage.remote) {
      const poll = async () => {
        if (!isResting()) await stage.refresh();
        paintStage(w.live.states);
      };
      poll();
      w.tvTimer = setInterval(poll, 10_000);
    }
  }

  function mediaKey(states) {
    const st = states?.[config.media?.entity];
    return `${st?.attributes?.media_title ?? ''}|${stage?.remote?.active ? 'tv' : ''}`;
  }

  function paintStage(states) {
    if (!stage) return;
    const on = stage.active(states) && dismissedMedia !== mediaKey(states);
    if (!stage.active(states)) dismissedMedia = null;
    root.classList.toggle('is-media', on);
    if (on) {
      if (!stage.root.isConnected) root.appendChild(stage.root);
      stage.paint(states);
    } else if (stage.root.isConnected) {
      stage.root.remove();
    }
  }

  /* --- what is playing here ---------------------------------------------- */

  /** This room's speaker: its speaker tile, else the tablet's media entity. */
  const roomSpeaker = () => (config.tiles ?? [])
    .find((t) => t.kind === 'media' && t.entity && !isTvTile(t) && w.speakers().includes(t.entity))?.entity
    ?? config.media?.entity ?? null;

  /** Music playing in this room (its own, or a group it is in); not a TV's sound. */
  function nowPlaying(states) {
    const here = roomSpeaker();
    if (!here) return null;
    const list = w.speakers().includes(here) ? w.speakers() : [here, ...w.speakers()];
    const source = sourceFor(here, list, states);
    const st = source ? states?.[source] : null;
    if (!st || playerPhase(st) !== 'playing' || !shareable(st)) return null;
    if (source !== here && !groupOf(st, source).includes(here)) return null;
    const a = st.attributes ?? {};
    if (!a.media_title) return null;
    return { here, source, title: a.media_title, artist: a.media_artist ?? '', picture: a.entity_picture ? resolvePicture(source, a.entity_picture) : null };
  }

  // Now Playing, for as long as music plays in this room or on the tablet
  // itself (#128, window-nowplaying.js): above the tiles, never moving them.
  // Not on a phone, which has its mini player (window-phone-player.js).
  // On demand, with its stylesheet: until both are in, the chip below says it.
  let card = null;
  let released = false;
  if (!isPhoneFace(config)) {
    nowPlayingPart.load().then((part) => part.cardStyles().then(() => {
      if (!released) card = part.mountCard(w);
    })).catch(() => {});
  }

  // The TVs' "now playing" chip: a new track in this room shows itself for a
  // few seconds, and a tap opens the music. Not on the first paint (a panel
  // booting into a song is not news), not at rest, not over an open sheet,
  // not while the card already says it, and not on a screen whose Now
  // Playing is switched off (#202).
  let lastTrack;
  let trackChip = null;
  function paintNowPlaying(states) {
    card?.paint(states);
    const np = nowPlaying(states);
    const key = np ? `${np.source}|${np.title}` : null;
    const first = lastTrack === undefined;
    if (key === lastTrack) return;
    lastTrack = key;
    if (!np || first || isResting() || w.sheet || w.card || card?.followed || !nowPlayingShown()) return;
    clearTimeout(w.trackTimer);
    if (trackChip) (layerOf(trackChip) ?? createLayer(trackChip, { kind: 'track' })).detach({ converge: true });
    const art = el('span', { class: 'hd-win__track-art' });
    // Decoded before it is drawn: the chip slides in with its cover (core/picture-bg.js).
    if (np.picture) setBackground(art, np.picture);
    trackChip = el('button', {
      class: 'hd-win__track',
      attrs: { type: 'button', 'data-control': '' },
      children: [art, el('span', { class: 'hd-win__track-text', children: [
        el('b', { text: np.title, attrs: { ...NAME } }),
        el('span', { text: [roomName(states?.[np.here], np.here), np.artist].filter(Boolean).map(isolate).join(' · ') }),
      ] })],
      on: { click: () => { dropTrack(); w.openMedia(np.here); } },
    });
    createLayer(trackChip, { kind: 'track', host: root, maxMs: 350 }).show();
    w.trackTimer = setTimeout(dropTrack, 6000);
  }
  function dropTrack() {
    clearTimeout(w.trackTimer);
    const leaving = trackChip;
    trackChip = null;
    if (!leaving) return;
    // Off through its layer (core/layer.js): lifted away, removed, the glass drawn again.
    (layerOf(leaving) ?? createLayer(leaving, { kind: 'track' })).hide({ remove: true, leaveClass: 'is-leaving', maxMs: 300 });
  }

  Object.assign(w, { paintStage, roomSpeaker, nowPlaying, paintNowPlaying, releasePlaying: () => { released = true; card?.destroy(); } });
}
