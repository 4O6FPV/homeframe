/**
 * Conditional visibility — FR-W-6.
 *
 * "Widget with 'visible when X=on' appears/disappears as X changes."
 *
 * Conditions are AND-combined, matching how the dashboard model stores them.
 * An unresolvable condition (the entity does not exist, or HA has not sent its
 * state yet) resolves to *visible*: a widget silently disappearing because the
 * backend had not finished its first snapshot would look like a bug, and
 * showing a widget you did not expect is far easier to notice and fix than one
 * that never appears.
 */

export function isVisible(conditions, states) {
  if (!Array.isArray(conditions) || conditions.length === 0) return true;

  return conditions.every((condition) => {
    if (!condition || typeof condition.entity_id !== 'string') return true;

    const state = states?.[condition.entity_id];
    if (!state) return true; // unknown → visible, see above

    const actual = condition.attribute
      ? state.attributes?.[condition.attribute]
      : state.state;

    if (condition.state !== null && condition.state !== undefined) {
      return String(actual) === String(condition.state);
    }
    if (condition.state_not !== null && condition.state_not !== undefined) {
      return String(actual) !== String(condition.state_not);
    }
    // Neither given: the condition means "exists and is not unavailable".
    return actual !== undefined && actual !== 'unavailable';
  });
}

/** Entities a visibility rule set depends on, for subscription scoping. */
export function visibilityEntities(conditions) {
  if (!Array.isArray(conditions)) return [];
  return conditions
    .map((condition) => condition?.entity_id)
    .filter((entityId) => typeof entityId === 'string');
}
