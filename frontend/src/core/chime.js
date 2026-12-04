/**
 * A kitchen timer's chime: three soft notes when a cook timer goes off.
 *
 * The runtime had no sound of its own, so this is the smallest one that can
 * work: a few sine tones from Web Audio, no file to fetch (a panel that lost
 * the server would have no chime exactly when a timer needed one). It rings
 * on every screen that is told about the finished timer — the house alert the
 * server raises (backend cook/service.py) — and only for an alert it has not
 * rung for, so a re-push of the same list is silent.
 *
 * A browser may refuse sound until somebody has touched the page. A kitchen
 * panel has been touched (the timer was started on it, or the screen is
 * launched to allow autoplay); one that has not stays quiet and still shows
 * the card, which is the part that cannot fail.
 */

const TIMER_KIND = 'timer';
/** The doorbell (backend moments/doorbell.py): a ding-dong where it shows. */
const DOORBELL_KIND = 'doorbell';
/** An alert older than this went off before the screen heard of it: a reload
 * does not ring for a timer that finished ten minutes ago. */
const FRESH_SECONDS = 30;

/** Ring for timer alerts not rung for before. `play` is the sound (swappable for tests). */
export function createTimerChime(play = playChime) {
  return createAlertChime(TIMER_KIND, play);
}

/** Ding-dong for a doorbell alert not rung for before, on the screens it shows on
 *  (the server sends it only to rooms that are awake). */
export function createDoorbellChime(play = playDoorbell) {
  return createAlertChime(DOORBELL_KIND, play);
}

function createAlertChime(kind, play) {
  const rung = new Set();
  return (alerts) => {
    const timers = (alerts ?? []).filter((a) => a?.kind === kind && a.key);
    const fresh = timers.filter((a) => !rung.has(a.key) && (Number(a.seconds) || 0) < FRESH_SECONDS);
    // Forget what has gone, so a set that is long gone cannot grow forever.
    const live = new Set(timers.map((a) => a.key));
    for (const key of [...rung]) if (!live.has(key)) rung.delete(key);
    for (const alert of timers) rung.add(alert.key);
    if (fresh.length) play();
    return fresh.length > 0;
  };
}

let audio = null;

/** A rising third and back: a kitchen timer, not an alarm. */
export function playChime() {
  playNotes([659.25, 830.61, 659.25], 0.28);
}

/** A falling third, held: the doorbell's ding-dong. */
export function playDoorbell() {
  playNotes([659.25, 523.25], 0.45);
}

function playNotes(notes, step) {
  try {
    const Context = window.AudioContext ?? window.webkitAudioContext;
    if (!Context) return;
    audio ??= new Context();
    audio.resume?.();
    const start = audio.currentTime + 0.05;
    notes.forEach((frequency, index) => {
      const at = start + index * step;
      const tone = audio.createOscillator();
      const gain = audio.createGain();
      tone.type = 'sine';
      tone.frequency.value = frequency;
      gain.gain.setValueAtTime(0.0001, at);
      gain.gain.exponentialRampToValueAtTime(0.35, at + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, at + 0.6);
      tone.connect(gain).connect(audio.destination);
      tone.start(at);
      tone.stop(at + 0.65);
    });
  } catch {
    // No sound is a quiet timer, not a broken screen: the card still shows.
  }
}
