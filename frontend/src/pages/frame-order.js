/**
 * Which photo a Frame shows next (pages/frame.js), and which two portraits
 * share the glass (#55: "shuffle or order", "two portraits side by side").
 *
 * A round is every photo once. In `shuffle` order each round is a fresh
 * random order (never starting with the photo just shown), so a long album
 * does not come back in the same sequence every time round; in `album` order
 * it is the server's order (pictures picked for the day first, api/photos.py),
 * and in `newest` or `oldest` the server's order by date (#83). When the
 * manifest says its order is the server's to keep (`ordered`: no repeats,
 * recent photos or today's memories first, #122) a `shuffle` Frame walks
 * that order too.
 * A photo shown as the second of a pair counts as shown.
 */

/** A copy of `list` in random order, `avoid` (an id) not first when it can be helped. */
export function shuffled(list, random = Math.random, avoid = null) {
  const out = [...list];
  for (let i = out.length - 1; i > 0; i -= 1) {
    const j = Math.floor(random() * (i + 1));
    [out[i], out[j]] = [out[j], out[i]];
  }
  if (avoid !== null && out.length > 1 && out[0]?.id === avoid) out.push(out.shift());
  return out;
}

export class Round {
  constructor({ order = 'shuffle', random = Math.random } = {}) {
    this.shuffle = order === 'shuffle';
    this.random = random;
    this.photos = [];
    this.used = new Set();
    this.last = null;
  }

  /** A new photo list (the first, or the manifest changed). What was shown stays shown. */
  load(photos) {
    const ids = new Set(photos.map((photo) => photo.id));
    for (const id of [...this.used]) if (!ids.has(id)) this.used.delete(id);
    this.photos = this.shuffle ? shuffled(photos, this.random, this.last) : [...photos];
  }

  /** Whether this round shuffles: not when the order is the server's to
   *  keep (no repeats, recent photos or memories first: #122). */
  setShuffle(shuffle) {
    this.shuffle = Boolean(shuffle);
  }

  /** Every photo has been shown this round (the next `upcoming` starts another). */
  done() {
    return this.photos.length > 0 && this.photos.every((photo) => this.used.has(photo.id));
  }

  /** Start again: every photo unshown, and a new order when shuffling. */
  restart() {
    this.used.clear();
    if (this.shuffle) this.photos = shuffled(this.photos, this.random, this.last);
  }

  /** The photos still to show this round, in order; a new round when none are left. */
  upcoming() {
    let left = this.photos.filter((photo) => !this.used.has(photo.id));
    if (!left.length && this.photos.length) {
      this.restart();
      left = this.photos.filter((photo) => !this.used.has(photo.id));
    }
    return left;
  }

  mark(...entries) {
    for (const entry of entries) {
      if (!entry) continue;
      this.used.add(entry.id);
      this.last = entry.id;
    }
  }
}

/** Below this a photo is a portrait worth pairing (4:5 and narrower, with room). */
export const PORTRAIT = 0.9;
/** At or above this the screen is wide enough for two portraits side by side. */
export const WIDE = 1.2;
/** How far ahead to look for a second portrait. */
export const LOOKAHEAD = 6;

/**
 * The portrait to show beside `entry`, or null: only on a wide screen, only
 * when `entry` is a portrait, and only from the next few photos.
 *
 * @param {(entry) => Promise<number>} aspectOf width / height of a photo
 */
export async function partnerFor(entry, rest, screenAspect, aspectOf) {
  if (!(screenAspect >= WIDE)) return null;
  // A video clip plays alone (#83): never one of a pair.
  // So does a child's drawing (#240): shown whole, never cropped to a half.
  if (entry?.video || entry?.drawing) return null;
  if (!((await aspectOf(entry)) < PORTRAIT)) return null;
  for (const other of rest.slice(0, LOOKAHEAD)) {
    if (!other?.video && !other?.drawing && (await aspectOf(other)) < PORTRAIT) return other;
  }
  return null;
}
