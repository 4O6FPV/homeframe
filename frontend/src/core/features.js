/**
 * Which features are off in this house (ADMIN-UX-PLAN §16.2): a feature the
 * household switched off vanishes from the screens, not only from the admin.
 * The server says which in the page's config (`features_off`, api/runtime.py,
 * from homeframe/features/gates.py). Boards keep their tiles; a tile whose
 * feature is off is simply not drawn, so switching it back on restores it.
 */

/** A tile kind and the feature it belongs to (registry.yaml ids). */
// A media tile can be a TV as well as a speaker, so it is not gated by music.
const KIND_FEATURE = {
  camera: 'cameras',
  climate: 'thermostat',
  cover: 'blinds',
  pets: 'pets_fed',
  custom: 'custom_tiles',
};

let off = null;

function readOff() {
  try {
    const element = typeof document === 'undefined' ? null : document.getElementById('hd-config');
    const config = element ? JSON.parse(element.textContent ?? '{}') : {};
    return new Set(Array.isArray(config.features_off) ? config.features_off : []);
  } catch {
    return new Set();
  }
}

export function featureOn(id) {
  off ??= readOff();
  return !off.has(id);
}

/** Whether a board tile is drawn: only when the feature it belongs to is on. */
export function tileAllowed(tile) {
  const feature = KIND_FEATURE[tile?.kind];
  return !feature || featureOn(feature);
}

/** Test seam, and for a config that arrives after boot; no list reads the page again. */
export function setFeaturesOff(list) {
  off = list ? new Set(list) : null;
}
