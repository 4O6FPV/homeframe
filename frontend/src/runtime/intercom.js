/**
 * The intercom on the glass (core/intercom.js, backend intercom/calls.py).
 *
 * - Ringing here: a card, "Bedside is calling", with Answer and Decline, and a
 *   chime until it is answered or runs out.
 * - Calling, on a call, sending a message: the red bar along the top, which
 *   says with whom and for how long, with Hang up (and Mute on a phone). The
 *   bar is the promise: no microphone is open here without it.
 * - A walkie-talkie message to a room's speaker: a card, "Speak your message",
 *   with Send and Cancel. A tablet app records it; a phone's browser does.
 * - Over: a line for a few seconds ("Kitchen didn't answer"), or the reply.
 * - A message to everyone, in a room with no speaker (#197): the server sends
 *   this screen the call as over with the clip to play (`reason` `message`);
 *   one chime, the clip on the page's own audio, and "Message from Kitchen".
 * - A room's tablets, or a person's room and phone, ring together and the
 *   server gives the call to the first Answer: here the card just goes, with
 *   "Answered on another screen". A ring nobody took leaves "Missed call from
 *   Bedside" and a missed call in the Intercom sheet. In quiet hours nothing
 *   arrives at all: only the missed call, at the next refresh.
 *
 * The bar and the notes sit in the shared presence layer (runtime/presence.js),
 * in the face's free space, with the edge light red while it rings or talks;
 * the two cards stay in the middle of the glass, where a hand goes to answer.
 * Over every sheet and the resting face, under a ringing alarm. A tablet's
 * audio is the app's own; on a phone it is the browser's (intercom-audio.js).
 *
 * The doorbell is a call from the door (#135, mode `doorbell`): the same
 * card, with the door's camera and who is there (runtime/doorbell.js), "I'll
 * get it" and Dismiss, one ding-dong, and no microphone. The first to take it
 * has it; the camera stays there until Done, and every other screen says who
 * has the door.
 *
 * A wall screen whose household turned its intercom on talks through this
 * page too, as a phone does. With its camera turned on as well (#242,
 * intercom-video.js), the other end sees it while the call is live: a
 * picture in the corner there, and here the wall's own picture with "Your
 * camera is on" for as long as the camera is open, and Stop camera in the bar.
 * No camera, or one that cannot be had: the call is sound only, nothing said.
 *
 * Loaded on demand (intercom-boot.js): this file and the audio are not in the
 * start-up bundle. The boot half asks who may call and passes its `refresh`;
 * made without one (a test, a page of its own), this asks for itself.
 */

import { el, setText } from '../core/dom.js';
import { getIntercom, isActive, isMissed, onIntercom, setIntercomCall, setIntercomOverview } from '../core/intercom.js';
import { t } from '../core/i18n.js';
import { getSurfaceManager, LAYER } from '../core/surface-manager.js';
import { createDoorbell, DING_DONG, DOOR_WATCH_MS, dingKey, doorLine, isDoor, isWatching } from './doorbell.js';
import { recordMessage, startCallAudio } from './intercom-audio.js';
import { startCallVideo } from './intercom-video.js';
import { callLine, deniedWords, intercomWords, refusalLine } from './intercom-words.js';

const NOTE_MS = 6_000;
const REPLY_MS = 15_000;
const CHIME_EVERY_MS = 3_000;
/** The clips this server serves (backend api/intercom.py): nothing else is ever played. */
const CLIP_PATH = /^\/api\/intercom\/clips\/[0-9a-f]{32}\.wav$/;
/** A played message's line stays this long (a clip is 20 seconds at most). */
const MESSAGE_MS = 25_000;
/** The clip starts after the chime has rung out. */
const CLIP_AFTER_MS = 700;
const REFRESH_MS = 5 * 60_000;

/** A two-note chime on the page's own audio, quiet and short (`notes`: [frequency, delay] pairs). */
function chime(win, notes = [[660, 0], [880, 0.22]]) {
  try {
    const AudioCtx = win.AudioContext ?? win.webkitAudioContext;
    if (!AudioCtx) return;
    const audio = chime.ctx ?? (chime.ctx = new AudioCtx());
    const at = audio.currentTime;
    notes.forEach(([freq, delay]) => {
      const osc = audio.createOscillator();
      const gain = audio.createGain();
      osc.frequency.value = freq;
      gain.gain.setValueAtTime(0.0001, at + delay);
      gain.gain.exponentialRampToValueAtTime(0.25, at + delay + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, at + delay + 0.35);
      osc.connect(gain).connect(audio.destination);
      osc.start(at + delay);
      osc.stop(at + delay + 0.4);
    });
  } catch { /* no audio is no chime */ }
}

function button(text, onClick, extra = '') {
  return el('button', {
    class: ['hd-intercom__btn', extra || null],
    attrs: { type: 'button', 'data-control': '' },
    text,
    on: { click: onClick },
  });
}

/** A call ringing here: over alerts and popups, under a critical alert, a cook timer and an alarm. */
export const CARD_PRIORITY = LAYER.alert + 5;
/** Said on the window while the door's camera stays up on the screen that answered: `detail.watching`. */
export const DOOR_WATCH_EVENT = 'homeframe-door-watch';

export function createIntercom({
  host = document.body, api = null, win = window, notify = null, presence = null, manager = getSurfaceManager(),
  refresh: askAgain = null, rt = null, renderCamera = null,
} = {}) {
  const line = el('span', { class: 'hd-intercom__line' });
  const actions = el('div', { class: 'hd-intercom__actions' });
  const root = el('div', {
    class: 'hd-intercom',
    attrs: { role: 'status', 'aria-live': 'assertive' },
    children: [el('span', { class: 'hd-intercom__dot', attrs: { 'aria-hidden': 'true' } }), line, actions],
  });
  root.hidden = true;
  host.appendChild(root);
  // The bar in the presence layer; a card (ringing here, speak your message) on the host.
  const isCard = () => root.classList.contains('is-card');
  if (presence) presence.add(root, 30, (n) => !n.hidden && !isCard());
  /* The card (ringing here, speak your message) asks the arbiter for the front
   * (core/surface-manager.js) like every other thing that covers the glass: an
   * alarm or a critical alert raised while it rings covers it (hidden, inert)
   * and hands it back; a sheet or page under it is covered rather than taking
   * a tap meant for Answer. It used to draw itself over everything. */
  let card = null;
  function cover(covered) {
    root.style.visibility = covered ? 'hidden' : '';
    if (covered) root.setAttribute('inert', '');
    else root.removeAttribute('inert');
  }
  function syncCard() {
    const want = !root.hidden && isCard();
    if (want && !card && manager?.request) {
      card = manager.request({
        key: 'intercom-card',
        priority: CARD_PRIORITY,
        show: () => cover(false),
        resume: () => cover(false),
        suspend: () => cover(true),
        onEnd: () => { card = null; cover(false); },
      });
      cover(!card.front);
    } else if (!want && card) {
      const h = card;
      card = null;
      h.end();
      cover(false);
    }
  }
  function lay() {
    syncCard();
    if (!presence) return;
    const { call } = getIntercom();
    const live = call && !root.hidden;
    presence.setLight('intercom', !live ? 'idle' : call.state === 'ringing' ? (isDoor(call) ? 'door' : 'ringing')
      : ['live', 'sending', 'waiting', 'recording'].includes(call.state) ? 'call' : 'idle');
    presence.update();
    if (isCard() && root.parentNode !== host) host.appendChild(root);
  }

  // A wall's camera in the call (#242): the other end's picture, and this
  // end's own while its camera is open. In a corner, over the page.
  const peerPicture = el('canvas', { class: 'hd-intercom-video__peer-picture' });
  const peerButton = el('button', {
    class: 'hd-intercom-video__peer',
    attrs: { type: 'button', 'data-control': '' },
    children: [peerPicture],
    on: { click: () => tile.classList.toggle('is-large') },
  });
  // This end's own picture is shown as a mirror shows it, on a wall as on a
  // tablet: a hand raised on the right rises on the right. Only the preview is
  // turned (CSS); what the other end is sent is not.
  const selfPicture = el('video', { class: 'hd-intercom-video__self-picture is-mirrored', attrs: { playsinline: '', 'aria-hidden': 'true' } });
  selfPicture.muted = true;
  // A tablet's own picture comes from its app, a few a second (intercom-video.js): mirrored, as a mirror is.
  const selfImage = el('img', { class: 'hd-intercom-video__self-picture is-mirrored', attrs: { alt: '', 'aria-hidden': 'true' } });
  selfImage.hidden = true;
  const selfLabel = el('span', { class: 'hd-intercom-video__self-label' });
  const selfBox = el('div', {
    class: 'hd-intercom-video__self',
    children: [selfPicture, selfImage, el('span', { class: 'hd-intercom-video__on', attrs: { 'aria-hidden': 'true' } }), selfLabel],
  });
  const tile = el('div', { class: 'hd-intercom-video', children: [peerButton, selfBox] });
  tile.hidden = true;
  host.appendChild(tile);
  let video = null;
  let videoFor = null;
  let deniedFor = null;

  // The door's part of the card: its camera and who is there (doorbell.js).
  let gone = false;
  const door = createDoorbell({
    root, line, rt, renderCamera, repaint: () => { if (!gone) paint(); },
    // A quick reply at the door (#211): the ring stays; the card says what was said.
    reply: api?.intercomDoorReply ? async (call, index) => {
      const view = await api.intercomDoorReply(call.id, index);
      if (!gone && getIntercom().call?.id === view?.id) setIntercomCall(view);
      return view;
    } : null,
  });
  // The doorbell rings once per ring: the door has rung already.
  let dingFor = null;
  let shownId = null;
  let hideTimer = null;
  let chimeTimer = null;
  let clockTimer = null;
  let audio = null;
  let recording = null;
  let muted = false;

  const said = (error) => {
    if (notify) notify(refusalLine(error), 'warning');
  };
  async function act(call, action) {
    try {
      setIntercomCall(await api.intercomAction(call.id, action));
    } catch (error) {
      said(error);
    }
  }

  function stopChime() {
    clearInterval(chimeTimer);
    chimeTimer = null;
  }

  function stopAudio() {
    audio?.close();
    audio = null;
    recording?.cancel();
    recording = null;
    muted = false;
  }

  function layVideo() {
    const call = getIntercom().call;
    const showing = Boolean(video?.showing);
    const sending = Boolean(video?.sending);
    peerButton.hidden = !showing;
    selfBox.hidden = !sending;
    tile.hidden = !(showing || sending);
    if (tile.hidden) tile.classList.remove('is-large');
    if (showing) peerButton.setAttribute('aria-label', t('intercom.video.peer', { name: call?.peer?.name ?? t('intercom.line.someone') }));
    if (sending) setText(selfLabel, t('intercom.video.self'));
  }

  function stopVideo() {
    video?.close();
    video = null;
    videoFor = null;
    layVideo();
  }

  /** The call is live and has a camera in it: this end's, the other's, or both. */
  function startVideo(call) {
    const plan = call.video ?? {};
    if (!plan.send && !plan.receive) {
      if (video) stopVideo();
      return;
    }
    if (video && videoFor === call.id) {
      video.setOff(Boolean(plan.off));
      return;
    }
    stopVideo();
    videoFor = call.id;
    const native = Boolean(plan.native);
    selfPicture.classList.toggle('is-upside-down', Boolean(plan.upside_down));
    selfPicture.hidden = native;
    selfImage.hidden = !native;
    video = startCallVideo(call.id, {
      win, send: Boolean(plan.send), receive: Boolean(plan.receive), upsideDown: Boolean(plan.upside_down),
      local: selfPicture, remote: peerPicture,
      native, off: Boolean(plan.off), localImage: selfImage,
      // A tablet's Stop camera: the server keeps it, and the app follows.
      onCamera: (on) => act(call, on ? 'camera_on' : 'camera_off'),
      onChange: () => {
        if (gone) return;
        // The app was refused the camera: said once a call, and the call goes on.
        if (video?.denied && deniedFor !== call.id) {
          deniedFor = call.id;
          if (notify) notify(deniedWords(video.device), 'warning');
        }
        paint();
      },
    });
    if (video.denied && deniedFor !== call.id) {
      deniedFor = call.id;
      if (notify) notify(deniedWords(video.device), 'warning');
    }
    layVideo();
  }

  async function startBrowserAudio(call) {
    if (audio || getIntercom().audio !== 'browser') return;
    audio = { close() {} };
    try {
      audio = await startCallAudio(call.id, { win, onError: said });
      if (!isActive(getIntercom().call)) stopAudio();
    } catch (error) {
      audio = null;
      said(error);
    }
  }

  async function sendMessage(call) {
    if (getIntercom().audio === 'browser') {
      const taken = recording;
      recording = null;
      if (!taken) return;
      try {
        setIntercomCall(await api.intercomClip(call.id, taken.stop()));
      } catch (error) {
        said(error);
      }
      return;
    }
    // A tablet: the app is recording, and uploads when told the message is done.
    act(call, 'send');
  }

  // Ended calls whose note has had its time: every refresh repaints the last
  // call, and an ended one said "Message not sent" again each time (2026-11-03).
  const noted = new Set();
  // Missed calls already asked after, so each asks the server once.
  const missedAsked = new Set();
  // Messages already played here: a repaint does not say one twice.
  const played = new Set();
  let clip = null;
  let clipTimer = null;

  function stopClip() {
    clearTimeout(clipTimer);
    clipTimer = null;
    try { clip?.pause(); } catch { /* gone already */ }
    clip = null;
  }

  /** A message for everyone, on this screen's own audio: a chime, then the clip. */
  function playMessage(call) {
    if (played.has(call.id) || !CLIP_PATH.test(String(call.clip ?? ''))) return;
    played.add(call.id);
    stopClip();
    chime(win);
    clipTimer = setTimeout(() => {
      try {
        const Player = win.Audio ?? globalThis.Audio;
        clip = new Player(call.clip);
        clip.play()?.catch?.(() => {});
      } catch { /* no audio: the line still says who it is from */ }
    }, CLIP_AFTER_MS);
  }

  // The door's camera is up here, answered on this screen: said on the
  // window so what plays on this screen waits for it (pages/wall-watch/player.js).
  let doorWatching = false;
  function sayDoorWatching() {
    const on = !gone && !root.hidden && isWatching(getIntercom().call);
    if (on === doorWatching) return;
    doorWatching = on;
    globalThis.dispatchEvent?.(new CustomEvent(DOOR_WATCH_EVENT, { detail: { watching: on } }));
  }

  function paint() {
    draw();
    sayDoorWatching();
  }

  function draw() {
    const { call } = getIntercom();
    clearTimeout(hideTimer);
    // The doorbell dismissed here, or taken back: it just goes, with no note.
    const quietEnd = isDoor(call) && call.state === 'ended' && !doorLine(call);
    if (quietEnd) noted.add(call.id);
    if (call?.state === 'ended' && noted.has(call.id)) {
      root.hidden = true;
      door.hide();
      if (quietEnd) stopChime();
      lay();
      return;
    }
    if (!call) {
      root.hidden = true;
      door.hide();
      stopChime();
      stopAudio();
      stopVideo();
      lay();
      return;
    }
    shownId = call.id;
    root.dataset.state = call.state;
    root.dataset.role = call.role;
    const ringingHere = call.state === 'ringing' && call.role === 'callee';
    const atDoor = isDoor(call);
    // The door answered here: its camera stays on the card until Done.
    const watching = isWatching(call);
    const doorCard = atDoor && (ringingHere || watching);
    root.classList.toggle('is-card', ringingHere || call.state === 'recording' || watching);
    root.classList.toggle('is-door', doorCard);
    root.classList.toggle('is-urgent', Boolean(call.urgent));
    if (doorCard) door.show(call);
    else door.hide();
    setText(line, atDoor ? doorLine(call) : callLine(call));
    const buttons = [];
    if (ringingHere && atDoor) {
      buttons.push(button(t('doorbell.answer'), () => act(call, 'answer'), 'is-answer'),
        button(t('doorbell.dismiss'), () => act(call, 'decline')));
      stopChime();
      const ding = dingKey(call);
      if (ding && dingFor !== ding) {
        dingFor = ding;
        chime(win, DING_DONG);
      }
    } else if (ringingHere) {
      buttons.push(button(t('intercom.action.answer'), () => act(call, 'answer'), 'is-answer'),
        button(t('intercom.action.decline'), () => act(call, 'decline')));
      if (!chimeTimer) {
        chime(win);
        chimeTimer = setInterval(() => chime(win), CHIME_EVERY_MS);
      }
    } else {
      stopChime();
    }
    if (watching) buttons.push(button(t('doorbell.done'), () => { noted.add(call.id); paint(); }));
    if (call.state === 'live' && call.role === 'callee' && call.auto && !root.dataset.chimed) {
      // Answered by itself: the chime still says somebody is here.
      chime(win);
      root.dataset.chimed = call.id;
    }
    if (call.state === 'live') {
      startBrowserAudio(call);
      if (getIntercom().audio === 'browser' && audio && !audio.listenOnly) {
        buttons.push(button(t(muted ? 'intercom.action.unmute' : 'intercom.action.mute'), () => { muted = !muted; audio?.mute?.(muted); paint(); }));
      }
      startVideo(call);
      // This end's camera is open, or the person turned it off: theirs to
      // turn off and on. A camera that could not be had has no button.
      if (video && call.video?.send && (video.sending || !video.wanted)) {
        const on = video.wanted;
        buttons.push(button(t(on ? 'intercom.action.cameraOff' : 'intercom.action.cameraOn'), () => { video?.setCamera(!on); paint(); }));
      }
    } else {
      stopVideo();
    }
    layVideo();
    if (call.state === 'recording' && call.role === 'caller') {
      if (getIntercom().audio === 'browser' && !recording) {
        recordMessage({ win }).then((r) => { recording = r; }, said);
      }
      buttons.push(button(t('intercom.action.send'), () => sendMessage(call), 'is-answer'),
        button(t('intercom.action.cancel'), () => act(call, 'hangup')));
    } else if (['ringing', 'live', 'sending', 'waiting'].includes(call.state) && !(call.state === 'ringing' && call.role === 'callee')) {
      buttons.push(button(t(call.state === 'waiting' ? 'intercom.action.done' : 'intercom.action.hangUp'), () => act(call, 'hangup'), 'is-hangup'));
    }
    actions.replaceChildren(...buttons);
    root.hidden = false;
    lay();
    clearInterval(clockTimer);
    clockTimer = call.state === 'live' ? setInterval(() => setText(line, callLine(getIntercom().call)), 1000) : null;
    if (call.state === 'ended') {
      stopAudio();
      const id = call.id;
      const message = call.reason === 'message';
      if (message) playMessage(call);
      if (call.role === 'callee' && isMissed(call) && !missedAsked.has(id)) {
        // The sheet's missed calls (and the menu's count) follow at once.
        missedAsked.add(id);
        refresh();
      }
      hideTimer = setTimeout(() => {
        noted.add(id);
        if (shownId === id && !isActive(getIntercom().call)) {
          root.hidden = true;
          door.hide();
        }
        lay();
        sayDoorWatching();
      }, call.reply ? REPLY_MS : watching ? DOOR_WATCH_MS : message ? MESSAGE_MS : NOTE_MS);
      if (call.reply && getIntercom().audio === 'browser' && win.speechSynthesis) {
        try { win.speechSynthesis.speak(new win.SpeechSynthesisUtterance(call.reply)); } catch { /* text is shown */ }
      }
    }
  }

  function refresh() {
    return askAgain ? askAgain() : api?.intercom?.().then(setIntercomOverview, () => {});
  }
  const unlisten = onIntercom(paint);
  // This screen's language may arrive after the first ring: say it again then
  // (not while a message is being recorded: a repaint would ask for the microphone twice).
  intercomWords().then(() => {
    if (!gone && ['ringing', 'live', 'sending', 'waiting'].includes(getIntercom().call?.state)) paint();
  });
  // Who may call, now, once more soon and every few minutes: the boot half's
  // when it mounted this (intercom-boot.js), else this one's own.
  if (!askAgain) refresh();
  const soonTimer = askAgain ? null : setTimeout(refresh, 30_000);
  const refreshTimer = askAgain ? null : setInterval(refresh, REFRESH_MS);

  return {
    root,
    paint,
    destroy() {
      gone = true;
      sayDoorWatching();
      door.hide();
      unlisten();
      clearInterval(refreshTimer);
      clearTimeout(soonTimer);
      clearInterval(clockTimer);
      clearTimeout(hideTimer);
      stopChime();
      stopAudio();
      stopVideo();
      stopClip();
      root.remove();
      tile.remove();
      card?.end();
      card = null;
      presence?.setLight('intercom', 'idle');
    },
  };
}
