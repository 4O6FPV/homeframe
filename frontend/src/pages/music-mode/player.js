/**
 * Music mode — the player: the art, what is playing, the live progress bar
 * with seek, the transport and the global volume. Painted from the session
 * view only; a tap goes through the controller and comes back as a repaint.
 */

import { NAME, el, icon as iconEl } from '../../core/dom.js';
import { isolate } from '../../core/format.js';
import { ICONS } from '../../core/icons.js';
import { clock, coverAt, sessionPhase, sessionTimeline } from '../../core/music-mode.js';
import { preloadPicture } from '../../core/picture-bg.js';
import { createProgressDriver } from '../../core/progress.js';
import { createSlider } from '../../core/slider.js';
import { coverImage, iconButton, percentReadout, setGlyph } from './parts.js';
import { t } from '../../core/i18n.js';

/**
 * `limited`: a screen that may not change the music (a guest's, "queue only",
 * #67): what plays and how far in, and none of the controls (no transport, no
 * seek, no volume). The server refuses them anyway; these are not drawn.
 */
export function createPlayer({ controller, layout, motion = true, aside = null, limited = false }) {
  const artBox = el('div', { class: 'hd-mm__art' });
  const title = el('h3', { class: 'hd-mm__title', attrs: { ...NAME } });
  const byline = el('p', { class: 'hd-mm__byline' });
  const meta = el('div', { class: 'hd-mm__meta', children: [title, byline] });
  // A control beside what is playing (a phone's lyrics), the way an app puts it.
  const metaRow = aside ? el('div', { class: 'hd-mm__metarow', children: [meta, aside] }) : meta;

  /* The bar. One timeline drives the fill, the knob and the times
   * (core/progress.js): the compositor animates the fill, a push moves it only
   * when it says something new. A finger anywhere on the track seeks, and the
   * arrow keys step ten seconds. */
  const fill = el('i', { class: 'hd-mm__fill' });
  const knob = el('b', { class: 'hd-mm__knob' });
  const track = el('div', {
    class: ['hd-mm__track', limited ? 'is-static' : null],
    attrs: limited
      ? { role: 'progressbar', 'aria-label': t('music.guest.position'), 'aria-valuemin': '0' }
      : { role: 'slider', tabindex: '0', 'aria-label': 'Position in the track', 'aria-valuemin': '0' },
    children: [el('span', { class: 'hd-mm__rail', children: [fill, knob] })],
  });
  const elapsed = el('span', { class: 'hd-mm__time' });
  const remaining = el('span', { class: 'hd-mm__time hd-mm__time--end' });
  const progress = el('div', { class: 'hd-mm__progress', children: [elapsed, track, remaining] });

  const shuffle = iconButton('shuffle', 'Shuffle', () => controller.setShuffle(!last?.shuffle), { className: 'hd-mm__mode' });
  const prev = iconButton('previous', 'Previous', () => controller.previous(), { size: 26 });
  const play = iconButton('play', 'Play', () => controller.toggle(), { size: 34, className: 'hd-mm__play' });
  const next = iconButton('next', 'Next', () => controller.next(), { size: 26 });
  const repeat = iconButton('repeat', 'Repeat', () => controller.cycleRepeat(), { className: 'hd-mm__mode' });
  const transport = el('div', {
    class: 'hd-mm__transport',
    attrs: { role: 'group', 'aria-label': 'Playback' },
    children: layout === 'minimal' ? [prev, play, next] : [shuffle, prev, play, next, repeat],
  });

  /* The only control that mutes the whole house, and says so. */
  const mute = iconButton('volumeHigh', 'Mute all rooms', () => {
    controller.setMute(!last?.all_muted);
  }, { className: 'hd-mm__mute' });
  /* When every room is muted, nothing is heard anywhere: said in words, with
   * the way back one tap away. */
  const unmuteAll = el('button', {
    class: 'hd-mm__allmuted',
    attrs: { type: 'button', hidden: '' },
    children: [iconEl(ICONS.volumeOff, { size: 20 }), el('span', { text: 'Every room is muted' }),
      el('b', { text: 'Unmute all' })],
    on: { click: (event) => { event.stopPropagation(); controller.setMute(false); } },
  });
  const volPct = percentReadout();
  const volume = createSlider({
    value: 0,
    label: 'Volume, every room',
    stream: false,
    onInput: (value) => { volPct.textContent = `${Math.round(value)}%`; },
    onCommit: (value) => controller.setVolume(value),
  });
  volume.root.classList.add('hd-mm__vol');
  const volRow = el('div', { class: 'hd-mm__volrow', children: [mute, volume.root, volPct] });

  const root = el('section', {
    class: 'hd-mm__player',
    attrs: { 'aria-label': 'Now playing' },
    children: limited ? [artBox, metaRow, progress] : [artBox, metaRow, progress, transport, volRow, unmuteAll],
  });

  let last = null;
  let artKey;
  let scrubbing = null;

  const durationOf = () => Number(last?.now_playing?.duration) || 0;

  const paintText = (position) => {
    const duration = durationOf();
    const at = clock(position);
    if (elapsed.textContent !== at) elapsed.textContent = at;
    const left = duration > 0 ? `-${clock(duration - position)}` : '';
    if (remaining.textContent !== left) remaining.textContent = left;
    track.setAttribute('aria-valuenow', String(Math.round(position)));
    track.setAttribute('aria-valuetext', duration ? `${at} of ${clock(duration)}` : at);
  };

  const driver = createProgressDriver({
    fill, knob, knobUnit: 'cqw', smooth: motion,
    onSecond: (position) => { if (!scrubbing) paintText(position); },
  });
  const paintTime = (position) => {
    driver.hold(position);
    paintText(position);
  };
  /** A push or a reply: the bar takes it only when it says something new. */
  const tick = () => {
    if (scrubbing) return;
    driver.set(sessionTimeline(last?.now_playing));
  };

  const positionAt = (clientX) => {
    const rect = track.getBoundingClientRect();
    const ratio = rect.width ? (clientX - rect.left) / rect.width : 0;
    return Math.max(0, Math.min(1, ratio)) * durationOf();
  };
  track.addEventListener('pointerdown', (event) => {
    if (limited || !durationOf()) return;
    event.stopPropagation();
    scrubbing = { id: event.pointerId, position: positionAt(event.clientX) };
    track.setPointerCapture?.(event.pointerId);
    track.classList.add('is-scrubbing');
    paintTime(scrubbing.position);
  });
  track.addEventListener('pointermove', (event) => {
    if (!scrubbing || scrubbing.id !== event.pointerId) return;
    scrubbing.position = positionAt(event.clientX);
    paintTime(scrubbing.position);
  });
  const release = (event, commit) => {
    if (!scrubbing || scrubbing.id !== event.pointerId) return;
    const { position } = scrubbing;
    scrubbing = null;
    track.classList.remove('is-scrubbing');
    if (commit) controller.seek(Math.round(position));
    driver.resume();
    tick();
  };
  track.addEventListener('pointerup', (event) => release(event, true));
  track.addEventListener('pointercancel', (event) => release(event, false));
  track.addEventListener('keydown', (event) => {
    const step = { ArrowLeft: -10, ArrowRight: 10, ArrowDown: -10, ArrowUp: 10 }[event.key];
    if (limited || !step || !durationOf()) return;
    event.preventDefault();
    const target = Math.max(0, Math.min(durationOf(), driver.position() + step));
    controller.seek(Math.round(target));
  });

  function paint(session) {
    last = session;
    const now = session.now_playing;
    /* The clocks' columns are as wide as this track's longest time, in
     * tabular figures: a bar whose ends moved when 9:59 became 10:00 (or the
     * remaining time lost a digit) shifted every push. */
    const width = `${clock(Number(now?.duration) || 0).length + 1}ch`;
    if (progress.style.getPropertyValue('--mm-time') !== width) progress.style.setProperty('--mm-time', width);
    const key = `${now?.image ?? ''}|${now?.title ?? ''}`;
    if (key !== artKey) {
      artKey = key;
      const width = layout === 'full' || layout === 'phone' ? 768 : 320;
      const cover = coverImage(now?.image, now?.title ?? now?.album, width, 'hd-mm__cover');
      /* The old cover stays until the new one is decoded: swapped at once,
       * the art went empty for a few frames at every track change. */
      const swap = () => { if (artKey === key) artBox.replaceChildren(cover); };
      if (cover.tagName === 'IMG' && artBox.firstChild && typeof cover.decode === 'function') {
        cover.loading = 'eager';
        cover.decode().then(swap, swap);
      } else {
        swap();
      }
      // The next track's cover, decoded ahead, so it lands with its track.
      const queue = session.queue;
      const upNext = queue?.items?.[(Number(queue.index) || 0) + 1];
      if (upNext?.image) preloadPicture(coverAt(upNext.image, width));
    }
    const titleText = now?.title || (session.active ? 'Nothing playing yet' : 'Music mode is off');
    if (title.textContent !== titleText) title.textContent = titleText;
    const by = [now?.artist, now?.album].filter(Boolean).map(isolate).join(' · ');
    if (byline.textContent !== by) byline.textContent = by;
    track.setAttribute('aria-valuemax', String(Math.round(durationOf())));
    progress.hidden = !now || !durationOf();

    const playing = sessionPhase(now) === 'playing';
    setGlyph(play, playing ? 'pause' : 'play', 34);
    play.setAttribute('aria-label', playing ? 'Pause' : 'Play');
    play.title = playing ? 'Pause' : 'Play';
    play.disabled = !session.active;
    for (const button of [prev, next]) button.disabled = !session.active;

    shuffle.setAttribute('aria-pressed', String(session.shuffle));
    const repeatName = session.repeat === 'one' ? 'repeatOne' : 'repeat';
    setGlyph(repeat, repeatName);
    repeat.setAttribute('aria-pressed', String(session.repeat !== 'off'));
    const repeatLabel = { off: 'Repeat: off', all: 'Repeat: all', one: 'Repeat: this track' }[session.repeat];
    repeat.setAttribute('aria-label', repeatLabel);
    repeat.title = repeatLabel;

    const inRooms = session.rooms.filter((room) => room.in);
    const allMuted = Boolean(session.all_muted);
    setGlyph(mute, allMuted ? 'volumeOff' : 'volumeHigh');
    mute.setAttribute('aria-pressed', String(allMuted));
    const muteLabel = allMuted ? 'Unmute all rooms' : 'Mute all rooms';
    mute.setAttribute('aria-label', muteLabel);
    mute.title = muteLabel;
    unmuteAll.hidden = !(allMuted && session.active);
    volume.setValue(session.volume);
    if (!volume.isDragging()) volPct.textContent = `${Math.round(session.volume)}%`;
    volRow.hidden = !inRooms.length;
    tick();
  }

  return {
    root, paint, tick,
    /** Where the bar says the track is (the lyrics follow it). */
    position: () => driver.position(),
    pause: () => driver.pause(),
    resume: () => driver.resume(),
    destroy: () => { driver.destroy(); volume.destroy(); },
  };
}
