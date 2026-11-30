/**
 * How far a cover is allowed to go, and what to send instead.
 *
 * Your Big Main Window sits at 83% and calls itself open. Drive it to 100 and it
 * is not more open, it is wrong.
 *
 * The part that makes this a module rather than a `Math.min` is that
 * `cover.open_cover` takes no argument and means *fully*. A limit cannot be
 * honoured by a service that has nowhere to put it, so where a limit exists the
 * panel stops using it and sends `set_cover_position` at the maximum instead.
 * Clamping only the sliders would leave the buttons — which is how most people
 * open a blind — driving straight past the limit.
 *
 * The range is also the scale. A blind limited to 20–83 is not one showing
 * 20–83% of a full track: dragging its card to the top should mean *its* top.
 * So the visible 0–100 maps onto the allowed range, the number on the card is
 * the number you set, and a card reading 100% is a blind at 83.
 *
 * Fetched once per boot and cached, like the household's photographs. Failure is
 * silent and means "no limits", which is both the safe default and what an
 * install that has never configured any would say anyway.
 */

import { withBase } from '../core/base.js';

const FULL = { min: 0, max: 100 };

let cache = null;
let inFlight = null;

export function _resetCoverLimits() {
  cache = null;
  inFlight = null;
}

export function loadCoverLimits(fetcher = fetch) {
  if (cache) return Promise.resolve(cache);
  if (inFlight) return inFlight;

  inFlight = fetcher(withBase('/api/cover-limits'), { credentials: 'same-origin' })
    .then((response) => (response.ok ? response.json() : null))
    .then((body) => {
      cache = {
        default: body?.default ?? FULL,
        perEntity: body?.per_entity ?? {},
      };
      return cache;
    })
    .catch(() => {
      // Cached as "no limits" rather than left null: retrying every render
      // turns one unreachable endpoint into a request per frame, and a blind
      // that moves its full travel is the behaviour without this feature.
      cache = { default: FULL, perEntity: {} };
      return cache;
    })
    .finally(() => {
      inFlight = null;
    });

  return inFlight;
}

/** The range for one cover — its own, or the house default. */
export function rangeFor(entityId) {
  if (!cache) return FULL;
  return cache.perEntity?.[entityId] ?? cache.default ?? FULL;
}

export function isLimited(entityId) {
  const range = rangeFor(entityId);
  return range.min > 0 || range.max < 100;
}

/** What the card should show, given where the blind actually is. */
export function toVisible(entityId, position) {
  if (position === null || position === undefined) return null;
  const { min, max } = rangeFor(entityId);
  const span = max - min;
  if (span <= 0) return position >= max ? 100 : 0;
  const clamped = Math.min(max, Math.max(min, position));
  return Math.round(((clamped - min) / span) * 100);
}

/** What to send, given what the card was dragged to. */
export function fromVisible(entityId, percent) {
  const { min, max } = rangeFor(entityId);
  const fraction = Math.min(100, Math.max(0, percent)) / 100;
  return Math.round(min + fraction * (max - min));
}

/**
 * The service call for "open this", honouring the limit.
 *
 * Returns `open_cover` when there is no limit — it is the right service, it is
 * what an integration optimises for, and some covers move faster for it.
 */
export function openCall(entityId) {
  const { max } = rangeFor(entityId);
  return max >= 100
    ? ['open_cover', {}]
    : ['set_cover_position', { position: max }];
}

export function closeCall(entityId) {
  const { min } = rangeFor(entityId);
  return min <= 0 ? ['close_cover', {}] : ['set_cover_position', { position: min }];
}

/**
 * The call for a whole group, which may hold covers with different limits.
 *
 * When they agree it is one call, which is what keeps six blinds from moving
 * like a wave. When they disagree it has to be one call per distinct limit —
 * still far fewer than one per blind, and the alternative is honouring the
 * strictest limit on every cover, which would leave a blind that could open
 * fully sitting at somebody else's maximum.
 */
export function groupOpenCalls(entityIds) {
  return groupCallsBy(entityIds, openCall);
}

export function groupCloseCalls(entityIds) {
  return groupCallsBy(entityIds, closeCall);
}

export function groupPositionCalls(entityIds, percent) {
  const byPosition = new Map();
  for (const entityId of entityIds) {
    const position = fromVisible(entityId, percent);
    if (!byPosition.has(position)) byPosition.set(position, []);
    byPosition.get(position).push(entityId);
  }
  return [...byPosition].map(([position, ids]) => [
    'set_cover_position',
    { position },
    ids,
  ]);
}

function groupCallsBy(entityIds, build) {
  const byCall = new Map();
  for (const entityId of entityIds) {
    const [service, data] = build(entityId);
    const key = `${service}:${JSON.stringify(data)}`;
    if (!byCall.has(key)) byCall.set(key, { service, data, ids: [] });
    byCall.get(key).ids.push(entityId);
  }
  return [...byCall.values()].map(({ service, data, ids }) => [service, data, ids]);
}

/**
 * What a cover's percentage means, in words.
 *
 * Asked directly: "we prob want to humanize it so like 80% but what does that
 * mean 80% open or 80% closed". A bare number on a blind is genuinely ambiguous.
 * Home Assistant's convention is that 100 is fully open — but that is a fact
 * about Home Assistant, and nobody reading a wall panel knows it, so the panel
 * has to say which end it means.
 *
 * The two extremes get words instead of numbers, because "Open" and "Closed" are
 * what a person says and "100% open" reads like a measurement of something that
 * is simply open. Everything between carries the direction: "80% open".
 *
 * `style: 'short'` is for a tile's state line, where the name is right beside it
 * and the space is tight. It keeps the direction — that is the whole point — and
 * drops nothing else, because there is nothing else to drop.
 */
export function describePosition(percent, { style = 'long' } = {}) {
  // `Number('')` is 0 and `Number(null)` is 0, neither of which is a position. The
  // finite check alone lets both through and reports a blind as "Closed" on the
  // strength of an absent value — the same shape as the bug that once set sliders
  // to zero whenever Home Assistant returned a null attribute.
  if (typeof percent !== 'number' && !(typeof percent === 'string' && percent.trim())) {
    return null;
  }
  if (!Number.isFinite(Number(percent))) return null;
  const value = Math.round(Math.min(100, Math.max(0, Number(percent))));
  if (value === 0) return 'Closed';
  if (value === 100) return 'Open';
  // Named rather than numbered at the ends of the range: a blind at 3% is "almost
  // closed", and reporting "3% open" invites somebody to wonder what happened to
  // the other 97 — the number is precision nobody asked for about a position
  // nobody chose.
  if (style === 'long') {
    if (value <= 5) return 'Almost closed';
    if (value >= 95) return 'Almost open';
  }
  return `${value}% open`;
}

/**
 * Position calls for a *relative* group move: each cover has its own visible
 * target, mapped through its travel limit, then batched by the raw position it
 * lands on — covers that agree still move on one call.
 *
 * @param {Array<[string, number]>} targets pairs of [entityId, visible 0–100]
 * @returns {Array<[string, object, string[]]>} [service, serviceData, entityIds]
 */
export function memberPositionCalls(targets) {
  const byPosition = new Map();
  for (const [entityId, visible] of targets ?? []) {
    const position = fromVisible(entityId, visible);
    if (!byPosition.has(position)) byPosition.set(position, []);
    byPosition.get(position).push(entityId);
  }
  return [...byPosition].map(([position, ids]) => [
    'set_cover_position',
    { position },
    ids,
  ]);
}

