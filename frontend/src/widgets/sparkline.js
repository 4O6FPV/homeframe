/**
 * Tile sparkline — history under the value; see DESIGN-LANGUAGE.
 *
 * The design language's brief for these is exact: the same care as type —
 * area fill, faint grid, emphasized endpoint. The endpoint matters most: a
 * sparkline's job is "where is it *now*, against where it has been", and
 * without the dot the now is just wherever the line happens to stop.
 *
 * Hand-rolled SVG like the graph widget and for the same reason (NFR-2's
 * bundle budget); shares the graph's series/bounds arithmetic rather than
 * reinventing either.
 */

import { currentTier } from '../core/motion.js';
import { boundsOf } from './graph.js';

export const SPARK_VIEW = { width: 120, height: 32 };
const PAD = { top: 3, right: 4, bottom: 2, left: 1 };
/** Points to ask the server for: one per ~2.5 CSS px is already past the eye. */
export const SPARK_POINTS = 48;

/**
 * How often a sparkline re-fetches history.
 *
 * History moves slowly and the fetch is the expensive part on a Pi — this is
 * a background refresh, not a live control. The low tier halves the work
 * again: NFR-1's rung is "still, solid", and a 1GB board has better uses for
 * its cycles than re-plotting a line whose newest point is minutes old.
 */
export function sparklineRefreshMs(tier = currentTier()) {
  return tier === 'low' ? 5 * 60 * 1000 : 2 * 60 * 1000;
}

function svgNode(tag, attrs = {}) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value !== null && value !== undefined) node.setAttribute(key, String(value));
  }
  return node;
}

/** The geometry, exported bare so the arithmetic is testable without a DOM. */
export function sparkGeometry(series) {
  if (!Array.isArray(series) || series.length < 2) return null;
  const bounds = boundsOf(series);
  const width = SPARK_VIEW.width - PAD.left - PAD.right;
  const height = SPARK_VIEW.height - PAD.top - PAD.bottom;
  const first = series[0].at;
  const span = Math.max(1, series.at(-1).at - first);
  const range = bounds.high - bounds.low;

  const points = series.map((point) => ({
    x: PAD.left + ((point.at - first) / span) * width,
    y: PAD.top + (1 - (point.value - bounds.low) / range) * height,
  }));
  const line = points
    .map((point, index) => `${index === 0 ? 'M' : 'L'}${point.x.toFixed(1)},${point.y.toFixed(1)}`)
    .join(' ');
  const floor = (SPARK_VIEW.height - PAD.bottom).toFixed(1);
  const area = `${line} L${points.at(-1).x.toFixed(1)},${floor} L${points[0].x.toFixed(1)},${floor} Z`;

  return {
    line,
    area,
    end: points.at(-1),
    // The faint grid: thirds of the plot height, never the frame edges.
    grid: [1 / 3, 2 / 3].map((fraction) => PAD.top + fraction * height),
  };
}

/**
 * @param {Array<{at: number, value: number}>} series
 * @returns {SVGElement|null} null when there is nothing honest to draw
 */
export function buildSparkline(series) {
  const geometry = sparkGeometry(series);
  if (!geometry) return null;

  const svg = svgNode('svg', {
    viewBox: `0 0 ${SPARK_VIEW.width} ${SPARK_VIEW.height}`,
    class: 'hd-spark',
    // Decorative to a screen reader: the tile's value line already carries the
    // number, and "sparkline" read aloud is noise beside it.
    'aria-hidden': 'true',
    preserveAspectRatio: 'none',
  });
  svg.append(
    ...geometry.grid.map((y) =>
      svgNode('line', {
        x1: PAD.left, x2: SPARK_VIEW.width - PAD.right, y1: y.toFixed(1), y2: y.toFixed(1),
        class: 'hd-spark__grid',
      }),
    ),
    svgNode('path', { d: geometry.area, class: 'hd-spark__area' }),
    svgNode('path', { d: geometry.line, class: 'hd-spark__line', fill: 'none' }),
    // A zero-length round-capped stroke, not a <circle>: the svg is stretched
    // to the tile (`preserveAspectRatio: none`), which would draw a circle as
    // an ellipse. A non-scaling stroke cap stays a dot at any stretch.
    svgNode('path', {
      d: `M${geometry.end.x.toFixed(1)},${geometry.end.y.toFixed(1)} h0.01`,
      class: 'hd-spark__dot',
      fill: 'none',
    }),
  );
  return svg;
}
