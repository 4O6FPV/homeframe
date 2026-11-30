/**
 * Who shows a popup: the window face, when one is on the glass, else the
 * classic overlay host (runtime/overlays.js).
 *
 * The window board has no strip and no overlay chrome of its own design; a
 * camera Home Assistant asked for (display_request) belongs on its attention
 * card, the same card its own alerts use. One claimant at a time — the face
 * that mounted last — and a face that unmounts gives the claim back, so a
 * panel that leaves the window page is never left without a way to show one.
 */

let claimant = null;

/** `handler(directive) -> boolean` (true = shown); returns the release. */
export function claimAttention(handler) {
  claimant = handler;
  return () => {
    if (claimant === handler) claimant = null;
  };
}

/** True when a window face took it; the caller falls back otherwise. */
export function offerAttention(directive) {
  try {
    return Boolean(claimant?.(directive));
  } catch (error) {
    console.error('homeframe: attention claimant failed', error);
    return false;
  }
}
