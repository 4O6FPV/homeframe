/**
 * The doorbell's ring on the glass (#135, backend intercom/calls.py
 * `ring_door`, moments/doorbell.py). It is a call from the door, so it comes
 * as the intercom's own call (core/intercom.js, mode `doorbell`) and is drawn
 * on the intercom's card (runtime/intercom.js); this is what a door adds:
 *
 * - **The camera**, live, above the line: the newest snapshot at once and the
 *   stream over it (the camera sheet's own layering, window-sheets.js
 *   `cameraSheet`), started when the ring arrives rather than when the card
 *   has the front. No camera (none found, or a profile that may not see
 *   cameras): the words alone.
 * - **Who is there**: the faces Frigate knows ("Sam is at the front door"),
 *   and a package it sees. Without Frigate, or before it knows: "Someone".
 * - **I'll get it** takes the ring (the server gives it to the first, and
 *   every other screen stops ringing and says who has it); the camera stays
 *   here until Done. **Dismiss** stops it in this room.
 *
 * - **Quick replies** (#211), for a door with a speaker (`door.replies`): one
 *   tap says "Be right there" out there. The ring stays as it is; the card
 *   says what was said for a moment, on every screen still showing it.
 *
 * Nothing here is `live` in the intercom's sense: no microphone opens, unless
 * somebody presses Talk (runtime/camera-talk.js), for a camera that takes sound.
 *
 * On demand with the intercom's part (intercom-boot.js): not in the start-up
 * bundle, and neither are its words (doorbell-words.js) or its styles.
 */

import cssUrl from './doorbell.css?url';
import { el, setText } from '../core/dom.js';
import { isolate } from '../core/format.js';
import { formatList, t } from '../core/i18n.js';
import { cameraSheet } from '../pages/window-sheets.js';
import cameraWidget from '../widgets/camera.js';
import { cameraPlayer } from '../widgets/camera/stream.js';
import { doorbellWords } from './doorbell-words.js';

/** The door's camera stays up this long on the screen that answered. */
export const DOOR_WATCH_MS = 120_000;
/** What was just said at the door stays on the card this long. */
export const DOOR_SAID_MS = 6000;
/** A falling third, held: a doorbell's ding-dong ([frequency, delay] pairs). */
export const DING_DONG = [[659.25, 0], [523.25, 0.45]];

/** The door's own call, as against one between rooms. */
export const isDoor = (call) => call?.mode === 'doorbell';
/** Answered on this screen: the camera stays until Done. */
export const isWatching = (call) => isDoor(call) && call.state === 'ended' && call.reason === 'answered';

const placeOf = (call) => isolate(call.door?.place || call.peer?.name || '');

/** "Sam is at the front door", "Someone is at the front door". Pure. */
function whoLine(call) {
  const place = placeOf(call);
  const names = (call.door?.who?.names ?? []).filter((name) => typeof name === 'string' && name).map(isolate);
  if (names.length === 1) return t('doorbell.ring.named', { name: names[0], place });
  if (names.length > 1) return t('doorbell.ring.namedMany', { names: formatList(names), place });
  return t('doorbell.ring.someone', { place });
}

/**
 * One line for the card or the note: who is at the door while it rings (and
 * on the screen that answered), then how it ended here. Empty when it just
 * goes: dismissed here, or taken back. Pure.
 */
export function doorLine(call) {
  if (!isDoor(call)) return '';
  if (call.state === 'ringing' || isWatching(call)) return whoLine(call);
  if (call.reason === 'answered_elsewhere') {
    return call.door?.by ? t('doorbell.ended.elsewhere', { name: isolate(call.door.by) }) : t('intercom.ended.elsewhere');
  }
  // A test ring nobody took is not a missed doorbell: the card just goes.
  if (call.reason === 'no_answer') return call.door?.test ? '' : t('doorbell.ended.missed', { place: placeOf(call) });
  return '';
}

/** The line under it: that this is a test, that this screen has the door, or a package Frigate sees. Pure. */
export function doorNote(call) {
  const test = call?.door?.test ? t('doorbell.test') : '';
  if (isWatching(call)) return [test, t('doorbell.answered')].filter(Boolean).join(' · ');
  return [test, call?.door?.who?.package ? t('doorbell.who.package') : ''].filter(Boolean).join(' · ');
}

/** The quick replies this door's card offers: only a door with a speaker has any. Pure. */
export function doorReplies(call) {
  const list = isDoor(call) && Array.isArray(call.door?.replies) ? call.door.replies : [];
  return list.filter((words) => typeof words === 'string' && words);
}

/** The chime's turn: once for the ring, and once more for each press while it rings. Silent for a silent test. Pure. */
export const dingKey = (call) => (call?.door?.silent ? null : `${call.id}:${call.door?.rings ?? 1}`);

let styles = false;
function linkStyles(doc) {
  if (styles || !doc?.head) return;
  styles = true;
  const link = doc.createElement('link');
  link.rel = 'stylesheet';
  link.href = cssUrl;
  link.dataset.hdDoorbell = '';
  doc.head.append(link);
}

/**
 * The door's part of the intercom's card.
 *
 * @param {object} options
 * @param {HTMLElement} options.root the card (runtime/intercom.js)
 * @param {HTMLElement} options.line its line: the note goes under it
 * @param {object|null} options.rt the runtime (index.js): its `frigate`, and
 *   its renderer's widget context for the live picture. Without one (a test,
 *   a page with no board) the card has the words alone.
 * @param {(name: string) => HTMLElement} [options.renderCamera] the live picture, for tests
 * @param {(call: object, index: number) => Promise<object>} [options.reply] say
 *   a quick reply at the door; resolves with the call as the server sees it now
 */
export function createDoorbell({ root, line, rt = null, renderCamera = null, repaint = null, reply = null }) {
  const note = el('p', { class: 'hd-intercom__door-who' });
  note.hidden = true;
  // The quick replies, and under them what was just said (or why it was not).
  const replies = el('div', { class: 'hd-intercom__door-replies', attrs: { role: 'group' } });
  const saidNote = el('p', { class: 'hd-intercom__door-said', attrs: { role: 'status' } });
  replies.hidden = true;
  saidNote.hidden = true;
  let offered = '';
  let sending = false;
  let saidKey = null;
  let saidTimer = null;

  function say(words) {
    clearTimeout(saidTimer);
    setText(saidNote, words);
    saidNote.hidden = !words;
    if (words) saidTimer = setTimeout(() => say(''), DOOR_SAID_MS);
  }

  async function send(call, index) {
    if (sending || !reply) return;
    sending = true;
    for (const one of replies.children) one.disabled = true;
    try {
      await reply(call, index);
    } catch (error) {
      const code = error?.detail?.code ?? error?.code;
      say(t(code === 'too_soon' ? 'doorbell.reply.wait' : 'doorbell.reply.failed'));
    } finally {
      sending = false;
      for (const one of replies.children) one.disabled = false;
    }
  }

  function showReplies(call) {
    const list = reply ? doorReplies(call) : [];
    const key = `${call.id}\n${list.join('\n')}`;
    if (key !== offered) {
      offered = key;
      replies.setAttribute('aria-label', t('doorbell.reply.label'));
      replies.replaceChildren(...list.map((words, index) => el('button', {
        class: 'hd-intercom__btn hd-intercom__door-reply',
        attrs: { type: 'button', 'data-control': '' },
        text: words,
        on: { click: () => send(call, index) },
      })));
      for (const one of replies.children) one.disabled = sending;
    }
    replies.hidden = !list.length;
    // What somebody said out there, once per reply, on every screen that shows the ring.
    const said = call.door?.said;
    const now = said?.text ? `${call.id}:${said.count ?? 0}` : null;
    if (now && now !== saidKey) say(t('doorbell.reply.said', { text: isolate(String(said.text)) }));
    saidKey = now ?? saidKey;
  }

  function hideReplies() {
    replies.hidden = true;
    replies.remove();
    saidNote.remove();
    say('');
    offered = '';
  }
  let camera = null; // { name, built }
  let asked = false;

  function liveLayer(name, poster = '') {
    const instance = { id: 'doorbell-camera', type: 'camera',
      config: { camera: name, live: true, show_events: false, expand_on_tap: false, live_min_width: 0, ...(poster ? { poster } : {}) } };
    const node = cameraWidget.render(rt.renderer.makeContext(instance, cameraWidget, rt.connection?.states ?? {}));
    node.dataset.camera = name;
    return node;
  }

  function dropCamera() {
    if (!camera) return;
    const { built } = camera;
    camera = null;
    built.sections[0].remove();
    try { built.destroy(); } catch { /* a stream that would not stop is not the card's to fix */ }
  }

  function showCamera(call) {
    const name = call.door?.camera || '';
    const can = renderCamera ?? (rt?.frigate?.snapshotUrl && rt?.renderer?.makeContext ? liveLayer : null);
    if (!name || !can) {
      dropCamera();
      return;
    }
    if (camera?.name === name) return;
    dropCamera();
    // The player's code, if the idle fetch has not brought it yet: in memory
    // before the layer below asks for it (issue 135). A failed fetch is the tile's to meet.
    if (!cameraPlayer.loaded) cameraPlayer.load().catch(() => {});
    let built;
    try {
      built = cameraSheet({ frigate: rt?.frigate ?? null }, name, [], can, null, { talk: true });
    } catch (error) {
      // The words still ring: a camera that cannot be drawn is not a missed visitor.
      console.error('homeframe: the doorbell camera could not be shown', error);
      return;
    }
    const holder = built.sections[0];
    holder.classList.add('hd-intercom__door-cam');
    holder.setAttribute('role', 'img');
    holder.setAttribute('aria-label', t('doorbell.camera', { place: placeOf(call) }));
    root.insertBefore(holder, root.firstChild);
    camera = { name, built };
    // At once: the snapshot is up and the stream negotiating before the card has the front.
    try { built.start(); } catch (error) { console.error('homeframe: the doorbell camera could not start', error); }
  }

  return {
    /** Draw the door's part for a ring here, or for the door answered here. */
    show(call) {
      linkStyles(root.ownerDocument);
      if (!asked) {
        // This screen's language, when it is not English: the card is redrawn in it.
        asked = true;
        doorbellWords().then(() => repaint?.());
      }
      if (note.parentNode !== root) line.after(note);
      const words = doorNote(call);
      setText(note, words);
      note.hidden = !words;
      if (replies.parentNode !== root) {
        note.after(replies);
        replies.after(saidNote);
      }
      showReplies(call);
      showCamera(call);
    },
    /** Take it off the card: the stream stops. */
    hide() {
      dropCamera();
      note.hidden = true;
      note.remove();
      hideReplies();
    },
    get camera() {
      return camera?.built.sections[0] ?? null;
    },
  };
}
