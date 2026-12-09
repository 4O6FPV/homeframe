/**
 * Talking back through a camera (issue 135): a Talk button on the camera's
 * sheet and on the doorbell's card, for a camera that takes sound.
 *
 * The microphone goes to the camera the way the picture comes from it: a
 * WebRTC call through the server's relay (`negotiateWebRTC`, which answers
 * only to a screen the intercom lets call), media straight to go2rtc, which
 * hands it to the camera's speaker where the camera has a back channel. The
 * camera's own sound comes back on the same call and is played.
 *
 * Whether a camera takes sound is not in Frigate's configuration, so it is
 * asked of go2rtc: an audio-only offer that sends sound is answered `recvonly`
 * (it will listen) or `sendonly`/`inactive` (it will not). That one question
 * costs a quick call and no microphone; it is asked once per stream per page
 * and the button appears only on a yes.
 *
 * On demand with the sheet that has a camera and the intercom's right to call
 * (pages/window-sheets.js): not in the start-up bundle.
 */

import { loadCatalogs, registerCatalog, registerCatalogLoaders, t } from '../core/i18n.js';
import { el, setText } from '../core/dom.js';
import { chip, chips } from '../pages/window-parts.js';
import words from '../i18n/en/talk.json';
import { negotiateWebRTC } from '../core/player.js';
import { canUseMic } from './intercom-audio.js';

registerCatalog('en', words);
registerCatalogLoaders(import.meta.glob(['../i18n/*/talk.json', '!../i18n/en/**'], { import: 'default' }));

/**
 * Did go2rtc take our sound? The answer's audio section says which way it
 * will send: `recvonly` and `sendrecv` listen to us; `sendonly` (just the
 * camera's own sound), `inactive` or a refused section (port 0) do not. Pure.
 */
export function audioAccepted(sdp) {
  let inAudio = false;
  let direction = 'sendrecv';
  let refused = false;
  for (const raw of String(sdp ?? '').split(/\r?\n/)) {
    const line = raw.trim();
    if (line.startsWith('m=')) {
      if (inAudio) break;
      inAudio = line.startsWith('m=audio ');
      refused = inAudio && /^m=audio 0 /.test(line);
    } else if (inAudio && /^a=(sendrecv|sendonly|recvonly|inactive)$/.test(line)) {
      direction = line.slice(2);
    }
  }
  return inAudio && !refused && (direction === 'recvonly' || direction === 'sendrecv');
}

/** Per stream, what was found: true, or false for a camera (or a screen) that cannot. */
const found = new Map();

/** An audio-only call to `stream`, with `track` as our sound when we have it. */
async function call(api, stream, track, { Peer = globalThis.RTCPeerConnection } = {}) {
  const peer = new Peer({ iceServers: [] });
  try {
    const audio = peer.addTransceiver('audio', { direction: 'sendrecv' });
    if (track) await audio.sender.replaceTrack(track);
    const offer = await peer.createOffer();
    await peer.setLocalDescription(offer);
    const answer = await (api.negotiateWebRTC ?? negotiateWebRTC)(stream, { type: 'offer', sdp: peer.localDescription?.sdp ?? offer.sdp });
    if (!answer?.sdp) throw new Error('no_answer');
    await peer.setRemoteDescription({ type: 'answer', sdp: answer.sdp });
    return { peer, accepted: audioAccepted(answer.sdp) };
  } catch (error) {
    peer.close();
    throw error;
  }
}

/**
 * Does the camera behind `stream` take sound from this screen? Asked once per
 * stream; a refusal of the call (403: the intercom does not let this screen
 * call) is an answer, a failure to ask is not and is asked again next time.
 */
export async function canTalkThrough(api, stream, options = {}) {
  if (found.has(stream)) return found.get(stream);
  let answer;
  try {
    const { peer, accepted } = await call(api, stream, null, options);
    peer.close();
    answer = accepted;
  } catch (error) {
    if (error?.status !== 403) return false;
    answer = false;
  }
  found.set(stream, answer);
  return answer;
}

/** Forget what was found, for a test. */
export function forgetTalk() {
  found.clear();
}

/**
 * Open the microphone and talk to `stream` until `stop()`.
 * Rejects with `code` `unsupported` (the camera did not take it) or the
 * microphone's own error (`NotAllowedError`).
 */
export async function startTalk(api, stream, { win = window, options = {} } = {}) {
  const mic = await win.navigator.mediaDevices.getUserMedia({
    audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 },
  });
  const [track] = mic.getAudioTracks();
  const release = () => mic.getTracks().forEach((each) => each.stop());
  let made;
  try {
    made = await call(api, stream, track, options);
  } catch (error) {
    release();
    throw error;
  }
  if (!made.accepted) {
    made.peer.close();
    release();
    throw Object.assign(new Error('unsupported'), { code: 'unsupported' });
  }
  // The camera's own sound, if it has any, on the same call.
  const hear = win.document.createElement('audio');
  hear.autoplay = true;
  made.peer.ontrack = (event) => {
    if (event.streams?.[0]) {
      hear.srcObject = event.streams[0];
      hear.play?.().catch(() => {});
    }
  };
  return {
    stop() {
      release();
      hear.srcObject = null;
      made.peer.close();
    },
  };
}

/**
 * The Talk row for one sheet: empty until the camera is known to take sound.
 *
 * @param {object} options
 * @param {HTMLElement} options.row the sheet's row for it
 * @param {object} options.api the frigate API (runtime/frigate.js)
 * @param {Window} [options.win]
 * @returns {{ show: (camera: string) => Promise<void>, destroy: () => void }}
 */
/** Said on the window while somebody talks to a camera from this screen: `detail.talking`. */
export const TALK_EVENT = 'homeframe-camera-talk';

export function mountTalk({ row, api, win = window, probe = canTalkThrough, start = startTalk }) {
  let current = '';
  let talking = null;
  let busy = false;
  let gone = false;
  const status = el('span', { class: 'hd-win__camera-talk-status', attrs: { role: 'status' } });
  const button = chip(t('camera.talk.start'), () => toggle(), { iconName: 'phone' });
  button.setAttribute('aria-pressed', 'false');
  const label = button.querySelector('span');
  row.append(chips([button]), status);
  row.hidden = true;

  let said = false;
  const paint = (on) => {
    button.setAttribute('aria-pressed', String(on));
    button.classList.toggle('is-solid', on);
    if (label) setText(label, on ? t('camera.talk.stop') : t('camera.talk.start'));
    if (on === said) return;
    // A video playing on this screen waits while the microphone is open
    // (pages/wall-watch/player.js): the camera would hear the film.
    said = on;
    globalThis.dispatchEvent?.(new CustomEvent(TALK_EVENT, { detail: { talking: on } }));
  };

  function hangUp() {
    talking?.stop();
    talking = null;
    paint(false);
  }

  async function toggle() {
    if (busy || gone) return;
    if (talking) {
      hangUp();
      setText(status, '');
      return;
    }
    busy = true;
    button.setAttribute('aria-busy', 'true');
    setText(status, t('camera.talk.starting'));
    try {
      const stream = await api.getCamera(current).then((camera) => camera?.substream ?? camera?.default_stream);
      talking = await start(api, stream, { win });
      if (gone) hangUp();
      else {
        paint(true);
        setText(status, t('camera.talk.on'));
      }
    } catch (error) {
      setText(status, error?.name === 'NotAllowedError' ? t('camera.talk.denied') : t('camera.talk.failed'));
    } finally {
      busy = false;
      button.removeAttribute('aria-busy');
    }
  }

  return {
    async show(camera) {
      hangUp();
      setText(status, '');
      row.hidden = true;
      current = camera;
      if (!canUseMic(win)) return;
      await loadCatalogs().catch(() => {});
      const info = await api.getCamera(camera).catch(() => null);
      const stream = info?.substream ?? info?.default_stream;
      if (!stream || gone || current !== camera) return;
      const yes = await probe(api, stream);
      if (yes && !gone && current === camera) row.hidden = false;
    },
    destroy() {
      gone = true;
      hangUp();
    },
  };
}

/**
 * Add the Talk row under a camera's picture (`holder`, in the page) for a screen
 * that may call (the sheet has checked: pages/window-sheets.js).
 */
export function addTalk(holder, live, options = {}) {
  const row = holder.ownerDocument.createElement('div');
  row.className = 'hd-win__camera-talk';
  holder.after(row);
  const talk = mountTalk({ row, api: live.frigate, ...options });
  return {
    show: (camera) => talk.show(camera),
    destroy() {
      talk.destroy();
      row.remove();
    },
  };
}
