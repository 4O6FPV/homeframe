/**
 * Talking over an answer, decided on the screen (#241): the same for every
 * voice backend, so a person never has to know which one is answering to
 * know whether they may interrupt it.
 *
 * The screen owns the microphone (echo cancellation on, intercom-audio.js)
 * and the speaker, so it hears the person over its own answer itself, rather
 * than waiting for a provider's own detection. While an answer plays, a few
 * loud chunks in a row are speech: the answer stops at once and a new turn
 * starts. Used by realtime voice (realtime-voice.js); Home Assistant's
 * pipeline on a wall can use the same detector once its answer plays in the
 * page.
 *
 * `FOLLOW_UP_MS` is the one follow-up window: how long a voice conversation
 * keeps listening after an answer with nothing said, whichever backend.
 */

/** Nothing said and nothing answered for this long: the conversation is over. */
export const FOLLOW_UP_MS = 8_000;
/** Peak level (of 32767) that is somebody talking while nothing plays. */
export const LOUD = 1200;
/**
 * While the answer plays, echo cancellation leaves some of it in the
 * microphone: speech over it must be louder, and last longer.
 */
export const LOUD_OVER_ANSWER = 4000;
/** 64 ms chunks in a row: about a fifth of a second of speech over the answer. */
export const CHUNKS_OVER_ANSWER = 3;

export function peak(chunk) {
  let top = 0;
  for (let i = 0; i < chunk.length; i += 1) {
    const v = Math.abs(chunk[i]);
    if (v > top) top = v;
  }
  return top;
}

/**
 * `hear(chunk, answering)` for every microphone chunk; returns 'barge-in'
 * when the person talked over a playing answer (once per answer), 'speech'
 * for a loud chunk otherwise, and '' for quiet.
 */
export function createBargeIn({ loud = LOUD, overAnswer = LOUD_OVER_ANSWER, chunks = CHUNKS_OVER_ANSWER } = {}) {
  let run = 0;
  let fired = false;
  return {
    hear(chunk, answering) {
      const level = peak(chunk);
      if (!answering) {
        run = 0;
        fired = false;
        return level >= loud ? 'speech' : '';
      }
      run = level >= overAnswer ? run + 1 : 0;
      if (run >= chunks && !fired) {
        fired = true;
        return 'barge-in';
      }
      return level >= loud ? 'speech' : '';
    },
    reset() { run = 0; fired = false; },
  };
}
