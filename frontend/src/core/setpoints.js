/**
 * A thermostat's set point: one number, or a range.
 *
 * In heat/cool ("Auto" on an Ecobee) a climate entity has no `temperature`:
 * it has `target_temp_low` (heat to) and `target_temp_high` (cool to), and
 * Home Assistant's `climate.set_temperature` takes both together. Every
 * control assumed the single number — the tile showed "—" and its −/+ sent a
 * `temperature` the unit refused, the sheet's steps went gray. These helpers
 * are the one place that knows both shapes.
 */

const num = (value) => value !== null && value !== undefined && value !== '' && Number.isFinite(Number(value));

/** True when the unit is holding a range (heat/cool) rather than one set point. */
export function isRange(attributes = {}) {
  return !num(attributes.temperature)
    && num(attributes.target_temp_low) && num(attributes.target_temp_high);
}

/** `{low, high}` from the attributes (numbers), or null when the unit has no range. */
export function rangeOf(attributes = {}) {
  if (!isRange(attributes)) return null;
  return { low: Number(attributes.target_temp_low), high: Number(attributes.target_temp_high) };
}

const round = (value) => Math.round(value * 10) / 10;

/**
 * The range with one side moved by `delta` steps, kept inside the unit's own
 * min/max and at least one step apart (a heat-to above the cool-to is a setting
 * every thermostat refuses).
 */
export function stepRange(range, side, delta, step, attributes = {}) {
  const min = Number(attributes.min_temp);
  const max = Number(attributes.max_temp);
  let { low, high } = range;
  if (side === 'low') {
    low = round(low + delta * step);
    if (Number.isFinite(min)) low = Math.max(low, min);
    low = Math.min(low, round(high - step));
  } else {
    high = round(high + delta * step);
    if (Number.isFinite(max)) high = Math.min(high, max);
    high = Math.max(high, round(low + step));
  }
  return { low, high };
}

/** One side set to `value` (the ring), with the same limits. */
export function setRangeSide(range, side, value, step, attributes = {}) {
  const moved = { ...range, [side]: round(value) };
  return stepRange(moved, side, 0, step, attributes);
}

/** `climate.set_temperature`'s service data for a range. */
export function rangeServiceData({ low, high }) {
  return { target_temp_low: low, target_temp_high: high };
}

/** "68–74°". */
export function rangeText({ low, high }) {
  const r = (value) => Math.round(value * 2) / 2;
  return `${r(low)}–${r(high)}°`;
}
