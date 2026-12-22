/**
 * Talking over Home Assistant's answer on a wall screen (#241,
 * docs/REALTIME-VOICE.md "One way to talk"): the same as talking over a
 * realtime answer, so a person never has to know which one is answering.
 *
 * On a wall, Home Assistant's pipeline is run by the screen's satellite: it
 * hears the wake word and the request, and it plays the answer. The agent
 * tells the page what it is doing (`homeframe-voice`, `source: wall`). While
 * the answer plays, this page listens on the screen's microphone (the
 * intercom's path, intercom-audio.js) with the same detector realtime voice
 * uses (barge-in.js). When someone talks over the answer, it tells the server
 * (`POST /api/voice/screen/barge-in`), which tells the agent, which asks the
 * satellite to stop the answer and listen again: a new turn, no wake word.
 *
 * The microphone is open only while the satellite's answer plays, and
 * nothing it hears leaves the page: only "someone talked over it".
 */

import { postJson } from './api.js';
import { createBargeIn } from './barge-in.js';
import { openMic } from './intercom-audio.js';

const VOICE_EVENT = 'homeframe-voice';
export const BARGE_IN_PATH = '/api/voice/screen/barge-in';

export function createHaVoiceTurns({ win = window, mic = openMic, post = postJson } = {}) {
  let listening = null;
  let generation = 0;

  function close() {
    generation += 1;
    const open = listening;
    listening = null;
    open?.then((m) => m?.close()).catch(() => {});
  }

  function answering() {
    if (listening) return;
    const mine = ++generation;
    const barge = createBargeIn();
    listening = mic(win, (chunk) => {
      if (mine !== generation) return;
      if (barge.hear(chunk, true) === 'barge-in') {
        win.__hfHaBargeIn = (win.__hfHaBargeIn || 0) + 1;
        close();
        post(BARGE_IN_PATH, {}).catch(() => {});
      }
    }).then((m) => {
      if (mine !== generation) { m.close(); return null; }
      return m;
    }).catch(() => null);
  }

  function heard(detail) {
    if (detail?.source !== 'wall') return;
    if (detail.state === 'replying') answering();
    else close();
  }

  const onVoice = (event) => heard(event.detail);
  win.addEventListener(VOICE_EVENT, onVoice);
  return {
    heard,
    get listening() { return listening !== null; },
    stop() { close(); win.removeEventListener(VOICE_EVENT, onVoice); },
  };
}
