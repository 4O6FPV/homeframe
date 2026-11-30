import { beforeEach, describe, expect, it, vi } from 'vitest';
import widget, { clampPercent, normaliseElements } from './picture-elements.js';

const state = (entityId, value, attributes = {}) => ({
  entity_id: entityId,
  state: value,
  attributes,
});

function ctx(config, states = {}) {
  return {
    config,
    state: null,
    states,
    actions: {},
    callService: vi.fn().mockResolvedValue({}),
  };
}

describe('normaliseElements', () => {
  it('accepts the rich shape the pin editor writes', () => {
    const elements = normaliseElements({
      elements: [{ entity_id: 'light.a', kind: 'state-badge', x: 25, y: 75, label: 'Lamp' }],
    });
    expect(elements).toEqual([
      { entity_id: 'light.a', kind: 'state-badge', x: 25, y: 75, label: 'Lamp', actions: null },
    ]);
  });

  it('accepts a plain entity id list so the generic form still works', () => {
    const elements = normaliseElements({ elements: ['light.a', 'light.b'] });
    expect(elements).toHaveLength(2);
    expect(elements[0].kind).toBe('state-icon');
    // Laid out in a column, not stacked at one point where only the top pin is
    // reachable.
    expect(elements[0].y).not.toBe(elements[1].y);
  });

  it('drops entries with no entity rather than rendering a dead pin', () => {
    expect(normaliseElements({ elements: [{ kind: 'button', x: 5, y: 5 }, null, 42] })).toEqual([]);
  });

  it('falls back to state-icon for an unknown kind', () => {
    const [element] = normaliseElements({ elements: [{ entity_id: 'light.a', kind: 'wat' }] });
    expect(element.kind).toBe('state-icon');
  });

  it('returns nothing when elements is not a list', () => {
    expect(normaliseElements({ elements: 'light.a' })).toEqual([]);
    expect(normaliseElements({})).toEqual([]);
    expect(normaliseElements(null)).toEqual([]);
  });
});

describe('clampPercent', () => {
  it('keeps a pin on the image where it can be tapped', () => {
    expect(clampPercent(-30)).toBe(2);
    expect(clampPercent(400)).toBe(98);
    expect(clampPercent(50)).toBe(50);
  });

  it('centres a nonsense coordinate rather than throwing', () => {
    expect(clampPercent('abc')).toBe(50);
    expect(clampPercent(undefined)).toBe(50);
    expect(clampPercent(Infinity)).toBe(50);
  });
});

describe('picture-elements widget', () => {
  let root;

  beforeEach(() => {
    root = null;
  });

  it('positions overlays as percentages, not pixels', () => {
    root = widget.render(
      ctx({ image: 'https://example.test/plan.png', elements: [{ entity_id: 'light.a', x: 30, y: 60 }] }),
    );
    const pin = root.querySelector('.hd-floorplan__element');
    expect(pin.style.left).toBe('30%');
    expect(pin.style.top).toBe('60%');
  });

  it('reflects entity state in the overlay class and label', () => {
    const states = { 'light.a': state('light.a', 'on', { friendly_name: 'Lamp' }) };
    root = widget.render(ctx({ image: 'https://x.test/a.png', elements: [{ entity_id: 'light.a' }] }, states));
    const pin = root.querySelector('.hd-floorplan__element');
    expect(pin.classList.contains('is-on')).toBe(true);
    expect(pin.getAttribute('aria-label')).toContain('Lamp');
  });

  it('calls the service for the overlay entity, not the tile', () => {
    const context = ctx(
      { image: 'https://x.test/a.png', elements: [{ entity_id: 'switch.b' }] },
      { 'switch.b': state('switch.b', 'off') },
    );
    root = widget.render(context);
    root.querySelector('.hd-floorplan__element').click();
    expect(context.callService).toHaveBeenCalled();
    const [domain, , payload] = context.callService.mock.calls[0];
    expect(domain).toBe('switch');
    expect(payload.target.entity_id).toBe('switch.b');
  });

  it('a pin tap never wears the optimistic flip on the whole card', async () => {
    // The pin's ctx rebinds `config` to the pin's entity, which made the pin
    // read as "the tile's own entity" to toggleEntity's optimistic guard —
    // and the spread carried ctx.element, the floorplan root. The card lit
    // `is-on` for one pin's lamp and nothing ever reconciled it, because this
    // widget's update manages overlays, not the root's on-state.
    const context = ctx(
      { image: 'https://x.test/a.png', elements: [{ entity_id: 'light.a' }] },
      { 'light.a': state('light.a', 'off') },
    );
    root = widget.render(context);
    // What the renderer stamps after render (renderer.js `ctx.element = element`).
    context.element = root;
    root.querySelector('.hd-floorplan__element').click();
    await Promise.resolve();
    expect(root.classList.contains('is-on')).toBe(false);
    expect(root.classList.contains('is-optimistic')).toBe(false);
    // The service still goes out for the pin's entity.
    const [domain, , payload] = context.callService.mock.calls[0];
    expect(domain).toBe('light');
    expect(payload.target.entity_id).toBe('light.a');
  });

  it('rejects a javascript: image rather than setting it', () => {
    root = widget.render(ctx({ image: 'javascript:alert(1)', elements: [] }));
    const image = root.querySelector('.hd-floorplan__image');
    expect(image.hasAttribute('src')).toBe(false);
    expect(image.hidden).toBe(true);
  });

  it('replaces overlays in place on update rather than duplicating them', () => {
    const first = ctx({ image: 'https://x.test/a.png', elements: [{ entity_id: 'light.a' }] });
    root = widget.render(first);
    widget.update(root, ctx({ image: 'https://x.test/a.png', elements: [{ entity_id: 'light.a' }, { entity_id: 'light.b' }] }));
    expect(root.querySelectorAll('.hd-floorplan__element')).toHaveLength(2);
    widget.update(root, ctx({ image: 'https://x.test/a.png', elements: [] }));
    expect(root.querySelectorAll('.hd-floorplan__element')).toHaveLength(0);
  });

  it('never marks the tile itself unavailable — it has no backing entity', () => {
    root = widget.render(ctx({ image: 'https://x.test/a.png', elements: [] }));
    expect(root.classList.contains('is-unavailable')).toBe(false);
  });
});

// --- adversarial: floorplan overlay abuse -----------------------------

describe('floorplan overlay abuse', () => {
  it('cannot place a pin off the image where nobody can reach it', () => {
    const root = widget.render(
      ctx({
        image: 'https://x.test/a.png',
        elements: [
          { entity_id: 'light.a', x: -9999, y: -9999 },
          { entity_id: 'light.b', x: 1e9, y: 1e9 },
        ],
      }),
    );
    for (const pin of root.querySelectorAll('.hd-floorplan__element')) {
      const left = Number.parseFloat(pin.style.left);
      const top = Number.parseFloat(pin.style.top);
      expect(left).toBeGreaterThanOrEqual(2);
      expect(left).toBeLessThanOrEqual(98);
      expect(top).toBeGreaterThanOrEqual(2);
      expect(top).toBeLessThanOrEqual(98);
    }
  });

  it('renders a label containing markup as text, never as markup (FR-SEC-6)', () => {
    const root = widget.render(
      ctx({
        image: 'https://x.test/a.png',
        elements: [
          { entity_id: 'light.a', kind: 'button', label: '<img src=x onerror=alert(1)>' },
        ],
      }),
    );
    const pin = root.querySelector('.hd-floorplan__element');
    expect(pin.querySelector('img')).toBeNull();
    expect(pin.textContent).toContain('<img');
  });

  it('renders an XSS attempt in a *friendly name* as text too', () => {
    const root = widget.render(
      ctx(
        { image: 'https://x.test/a.png', elements: [{ entity_id: 'light.a', kind: 'state-badge' }] },
        { 'light.a': state('light.a', 'on', { friendly_name: '<script>alert(1)</script>' }) },
      ),
    );
    expect(root.querySelector('script')).toBeNull();
    expect(root.querySelector('.hd-floorplan__badge-name').textContent).toContain('<script>');
  });

  it('shows an overlay for a missing entity instead of dropping it silently', () => {
    // Dropping it would leave the author staring at a floorplan wondering
    // where their pin went; an unknown state is the honest answer.
    const root = widget.render(
      ctx({ image: 'https://x.test/a.png', elements: [{ entity_id: 'light.gone' }] }),
    );
    const pin = root.querySelector('.hd-floorplan__element');
    expect(pin).not.toBeNull();
    expect(pin.classList.contains('is-on')).toBe(false);
  });

  it('survives a pathological overlay count without throwing', () => {
    const elements = Array.from({ length: 500 }, (_, index) => ({
      entity_id: `light.a${index}`,
      x: index % 100,
      y: (index * 7) % 100,
    }));
    const root = widget.render(ctx({ image: 'https://x.test/a.png', elements }));
    expect(root.querySelectorAll('.hd-floorplan__element')).toHaveLength(500);
  });

  it('rejects a data: URL that is not an image', () => {
    const root = widget.render(
      ctx({ image: 'data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg==', elements: [] }),
    );
    const image = root.querySelector('.hd-floorplan__image');
    expect(image.getAttribute('src')).toBeNull();
    expect(image.hidden).toBe(true);
  });

  it('still allows a data: image, which is how an offline floorplan ships', () => {
    const svg = 'data:image/svg+xml;utf8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%2F%3E';
    const root = widget.render(ctx({ image: svg, elements: [] }));
    expect(root.querySelector('.hd-floorplan__image').getAttribute('src')).toBe(svg);
  });
});
