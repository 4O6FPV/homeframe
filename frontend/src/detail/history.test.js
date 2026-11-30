import { describe, expect, it } from 'vitest';
import { renderHistoryGraph } from './history.js';

const numeric = (values) =>
  values.map((s, index) => ({ s: String(s), lu: 1_800_000_000 + index * 3600 }));

const textual = (values) =>
  values.map((s, index) => ({ s, lu: 1_800_000_000 + index * 3600 }));

const svg = (node) => node.querySelector('svg');

describe('renderHistoryGraph', () => {
  it('plots a numeric series as a line', () => {
    const node = renderHistoryGraph(numeric([68, 69, 71, 70]));
    expect(svg(node)).not.toBeNull();
    expect(svg(node).getAttribute('aria-label')).toBe('History graph');
    expect(node.querySelector('polyline, path')).not.toBeNull();
  });

  it('draws a state timeline for non-numeric history', () => {
    // A light's history is on/off, which is a sequence of bands rather than a
    // line — plotting it as a line would draw a meaningless zigzag.
    const node = renderHistoryGraph(textual(['on', 'off', 'on']), { domain: 'light' });
    expect(svg(node).getAttribute('aria-label')).toBe('State timeline');
    expect(node.querySelectorAll('rect').length).toBeGreaterThan(0);
  });

  it('is announced as an image with a label, not left as bare SVG', () => {
    const node = renderHistoryGraph(numeric([1, 2, 3]));
    expect(svg(node).getAttribute('role')).toBe('img');
  });

  it('renders axis labels', () => {
    const node = renderHistoryGraph(numeric([10, 20, 30]));
    expect(node.textContent.trim()).not.toBe('');
  });
});

describe('degenerate input', () => {
  it('says so rather than drawing a single dot', () => {
    expect(renderHistoryGraph(numeric([68])).textContent).toContain('Not enough history');
  });

  it('handles an empty series', () => {
    expect(renderHistoryGraph([]).textContent).toContain('Not enough history');
  });

  it('handles null', () => {
    expect(renderHistoryGraph(null).textContent).toContain('Not enough history');
  });

  it('drops points with no state rather than plotting undefined', () => {
    const node = renderHistoryGraph([
      { s: '1', lu: 1 }, { lu: 2 }, null, { s: '3', lu: 3 },
    ]);
    expect(svg(node)).not.toBeNull();
  });

  it('survives every point sharing one timestamp', () => {
    // A zero-width time span would divide by zero and emit NaN coordinates,
    // which renders as an empty box with no hint why.
    const flat = [
      { s: '1', lu: 1_800_000_000 },
      { s: '2', lu: 1_800_000_000 },
      { s: '3', lu: 1_800_000_000 },
    ];
    const node = renderHistoryGraph(flat);
    expect(node.innerHTML).not.toContain('NaN');
  });

  it('survives a completely flat numeric series', () => {
    const node = renderHistoryGraph(numeric([70, 70, 70, 70]));
    expect(node.innerHTML).not.toContain('NaN');
  });

  it('treats an empty string as non-numeric rather than zero', () => {
    // Number('') is 0, so an unknown reading would otherwise plot as a drop to
    // zero and look like a real event.
    const node = renderHistoryGraph(textual(['', '68', '69']));
    expect(svg(node).getAttribute('aria-label')).toBe('State timeline');
  });

  it('treats unavailable readings as states, not numbers', () => {
    const node = renderHistoryGraph(textual(['68', 'unavailable', '70']));
    expect(svg(node).getAttribute('aria-label')).toBe('State timeline');
  });

  it('handles a very long series without emitting NaN', () => {
    const long = numeric(Array.from({ length: 2000 }, (_, index) => index % 100));
    expect(renderHistoryGraph(long).innerHTML).not.toContain('NaN');
  });

  it('handles negative values', () => {
    const node = renderHistoryGraph(numeric([-10, 0, 15, -5]));
    expect(node.innerHTML).not.toContain('NaN');
  });
});

describe('the graph is labelled (the sheet audit)', () => {
  it('a timeline names its bands in the entity’s own words, with a legend', () => {
    const node = renderHistoryGraph(textual(['off', 'on', 'off']), {
      domain: 'binary_sensor',
      entityId: 'binary_sensor.front_door',
      deviceClass: 'door',
    });
    const words = [...node.querySelectorAll('.hd-history__label')].map((n) => n.textContent);
    // Two drawn bands, each half the plot (the last point has no width of
    // its own) — both wide enough for a word.
    expect(words).toEqual(['Closed', 'Open']);
    const legend = [...node.querySelectorAll('.hd-history__key')].map((n) => n.textContent);
    expect(legend).toEqual(['Closed', 'Open']);
  });

  it('a sliver of a band carries no word — the legend covers it', () => {
    const points = [
      { s: 'on', lu: 1_800_000_000 },
      { s: 'off', lu: 1_800_000_010 },
      { s: 'on', lu: 1_800_003_600 },
    ];
    const node = renderHistoryGraph(points, { domain: 'light' });
    const words = [...node.querySelectorAll('.hd-history__label')].map((n) => n.textContent);
    expect(words).toEqual(['Off']);
    expect(node.querySelectorAll('.hd-history__key')).toHaveLength(2);
  });

  it('ticks the time axis at the ends and evenly between', () => {
    const node = renderHistoryGraph(numeric([10, 20, 30]));
    expect(node.querySelectorAll('.hd-history__tick')).toHaveLength(5);
  });

  it('a line names its scale: the top and bottom values beside the plot', () => {
    const node = renderHistoryGraph(numeric([10, 20, 30]));
    const scale = [...node.querySelectorAll('.hd-history__scale span')].map((n) => n.textContent);
    expect(scale).toEqual(['30', '10']);
    expect(node.querySelector('.hd-history__legend')).toBeNull();
  });
});
