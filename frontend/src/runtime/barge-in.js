/**
 * Talking over an answer, decided on the screen (#241): the same for every
 * voice backend, so a person never has to know which one is answering to
 * know whether they may interrupt it.
 *
 * The screen owns the microphone (echo cancellation on, intercom-audio.js)
 * and the speaker, so it hears the person over its own answer itself, rather
 * than waiting for a provider's own detection. While an answer plays, a few
 * loud chunks in a row are speech: the answer stops at once and a new turn
 * starts. Used by realtime voice (realtime-voice.js) and by Home
 * Assistant's pipeline on a wall (ha-voice-turns.js).
 *
 * "Louder than the echo" follows the answer itself: the level the
 * microphone hears while the answer plays is followed slowly (`echo`), and
 * speech over it has to be `ECHO_MARGIN` times that. That matters most for
 * Home Assistant's answer on a wall, which the satellite plays outside the
 * browser, so the browser's echo cancellation does not take it out.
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
/** Speech over the answer is this many times the answer's own echo. */
export const ECHO_MARGIN = 2.5;
/** How fast the echo level follows (per chunk, of 1). */
const ECHO_FOLLOW = 0.08;
/** The first chunks of an answer only learn its echo: about a third of a second. */
export const ECHO_LEARN = 5;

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
  let echo = 0;
  let learned = 0;
  return {
    hear(chunk, answering) {
      const level = peak(chunk);
      if (!answering) {
        run = 0;
        fired = false;
        echo = 0;
        learned = 0;
        return level >= loud ? 'speech' : '';
      }
      if (learned < ECHO_LEARN) {
        learned += 1;
        echo = Math.max(echo, level);
        return level >= loud ? 'speech' : '';
      }
      const over = Math.max(overAnswer, echo * ECHO_MARGIN);
      run = level >= over ? run + 1 : 0;
      // The echo is what is heard while nobody talks over it.
      if (run === 0) echo += (level - echo) * ECHO_FOLLOW;
      if (run >= chunks && !fired) {
        fired = true;
        return 'barge-in';
      }
      return level >= loud ? 'speech' : '';
    },
    reset() { run = 0; fired = false; echo = 0; learned = 0; },
    get echo() { return echo; },
  };
}
