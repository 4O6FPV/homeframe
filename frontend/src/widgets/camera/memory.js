/**
 * Camera — what outlives a tile: the last frame and the last event strip per
 * camera, so a remount paints what the house already knew instead of a
 * shimmer and an empty strip.
 */

/**
 * The last decoded frame per camera, outliving the tile that decoded it.
 *
 * A tab change rebuilds the page's widgets, so every switch used to replay
 * this tile's cold boot: shimmer, "Connecting…", then the first snapshot
 * landing seconds later — the per-tap camera flash in the kitchen's
 * "flashing" report. A remounted tile now paints its camera's previous frame
 * immediately and lets the first fresh snapshot or stream frame replace it —
 * the same doctrine as the failed-refresh path above: a stale picture beats
 * a black rectangle, and it beats a shimmer too.
 *
 * Object URLs, revoked a beat after replacement rather than at it, because
 * the same camera can be on screen twice (a room page and the Cameras page)
 * and yanking the URL out from under the other tile would blank it.
 *
 * Keyed by the session's frigate client first, exactly like `lastEvents`
 * below and for the same reason 4b8b3ac gave it: object URLs are
 * document-scoped, so a bucket keyed by camera name alone hands a second
 * session another session's dead or foreign URL as its warm poster — a
 * broken image where the shimmer would have been honest.
 */
const lastFrames = new WeakMap();
export const framesBucket = (frigate) => {
  if (!frigate || typeof frigate !== 'object') return null;
  let bucket = lastFrames.get(frigate);
  if (!bucket) {
    bucket = new Map();
    lastFrames.set(frigate, bucket);
  }
  return bucket;
};

/** The last event strip per camera, same lifetime and reason as the frames:
 *  a tab change remounts the tile, and the strip used to arrive empty and
 *  pop in when its fetch landed — one more voice in the per-tap flashing.
 *  A remount paints the previous strip at once; the poller replaces it.
 *
 *  Keyed by the session's frigate client first — one bucket per panel, and a
 *  test's minimal frigate mock can never be handed another test's events
 *  (which is not hypothetical: a strip seeded across tests met a mock with
 *  no eventThumbnailUrl and threw from inside renderEvents). */
const lastEvents = new WeakMap();
export const eventsBucket = (frigate) => {
  if (!frigate || typeof frigate !== 'object') return null;
  let bucket = lastEvents.get(frigate);
  if (!bucket) {
    bucket = new Map();
    lastEvents.set(frigate, bucket);
  }
  return bucket;
};
const LAST_FRAMES_MAX = 16;
const FRAME_REVOKE_DELAY_MS = 30000;
export function rememberFrame(frigate, name, blob) {
  const bucket = framesBucket(frigate);
  if (!bucket) return;
  const url = URL.createObjectURL(blob);
  const previous = bucket.get(name);
  bucket.delete(name);
  bucket.set(name, url);
  if (previous) setTimeout(() => URL.revokeObjectURL(previous), FRAME_REVOKE_DELAY_MS);
  if (bucket.size > LAST_FRAMES_MAX) {
    const [evictedName, evictedUrl] = bucket.entries().next().value;
    bucket.delete(evictedName);
    setTimeout(() => URL.revokeObjectURL(evictedUrl), FRAME_REVOKE_DELAY_MS);
  }
}
