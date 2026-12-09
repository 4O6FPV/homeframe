/**
 * Camera — the pure question live video asks: which Frigate stream to play.
 * (When a <video> has a picture worth uncovering is `whenFirstFrame`, in
 * core/player.js: only a tile with a player asks.)
 */

import { can } from '../../core/capabilities.js';

/**
 * Which Frigate stream a tile should ask for.
 *
 * MEASURED on the kitchen wall: expanding the front door played
 * `default_stream` at 3840x2160 and managed 82 frames in 45 seconds — about
 * 1.8fps — with only 2 of them dropped. The decoder was not discarding work it
 * could not keep up with; it could not produce frames faster than that. This is
 * the "camera fps is not even low, it's like stuttering" report.
 *
 * The Pi 5 kept HEVC and dropped H.264, so every Frigate stream is decoded in
 * software here, and the panel is 1920x1080 — it could not show 4K even if it
 * decoded it. So expanded takes the substream too.
 *
 * `full_stream_on_expand` is the opt-in for a board that genuinely has the
 * decoder, and defaults off because none in this house do. NFR-3 asks for
 * full-res on expand; this honors the intent — the best stream the panel can
 * actually play — rather than the letter, which was a stream at 1.8fps.
 *
 * A screen whose GPU decodes video (the server's `camera_full_stream`
 * capability, the top tier) takes the full stream on expand without being asked.
 *
 * Exported so the choice can be tested without negotiating anything.
 */
export function streamFor(camera, expanded, config = {}) {
  if (!camera) return null;
  const full = expanded && (config?.full_stream_on_expand === true || can('camera_full_stream'));
  return (full ? camera.default_stream : camera.substream) ?? camera.default_stream ?? null;
}
