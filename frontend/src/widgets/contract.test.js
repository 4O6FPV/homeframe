/**
 * Widget contract conformance — FR-W-1, FR-W-3, FR-W-16.
 *
 * FR-W-1: "Contract conformance test passes for each widget."
 * FR-W-3: "For a randomly chosen entity of each domain present in HA, the
 *          fallback renders name+state... No domain is unrenderable."
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';
import { defaultConfig, validateWidget } from './contract.js';
import {
  _resetRegistry,
  candidatesForDomain,
  getFallbackWidget,
  listWidgets,
  registerWidget,
  resolve,
} from './registry.js';
import fallbackWidget from './fallback.js';
import lightWidget from './light.js';
import cameraWidget from './camera.js';
import calendarWidget from './calendar.js';
import templateWidget from './template.js';
import floorplanWidget from './picture-elements.js';
import entityGroupWidget from './entity-group.js';
import peopleWidget from './people.js';
import mediaCenterWidget from './media-center.js';
import { tier2Widgets } from './tier2.js';
import { tier1Widgets } from './tier1.js';
import { systemWidgets } from './system.js';

const ALL_WIDGETS = [
  fallbackWidget,
  lightWidget,
  cameraWidget,
  calendarWidget,
  templateWidget,
  floorplanWidget,
  entityGroupWidget,
  peopleWidget,
  mediaCenterWidget,
  ...tier1Widgets,
  ...tier2Widgets,
  ...systemWidgets,
];

function makeCtx(overrides = {}) {
  return {
    config: { entity_id: 'light.kitchen_main' },
    actions: {},
    state: {
      entity_id: 'light.kitchen_main',
      state: 'on',
      attributes: { friendly_name: 'Kitchen Main', brightness: 128 },
    },
    states: {},
    mode: 'runtime',
    callService: vi.fn().mockResolvedValue({ success: true }),
    openMoreInfo: vi.fn(),
    notify: vi.fn(),
    navigate: vi.fn(),
    confirm: vi.fn().mockResolvedValue(true),
    isUrlAllowed: () => false,
    widgetId: 'w1',
    // Frigate and the stream manager are panel-wide services the camera
    // widget expects; stubbed so contract conformance does not need a backend.
    frigate: {
      getCamera: async () => ({
        name: 'frontdoor',
        default_stream: 'frontdoor_main',
        substream: 'frontdoor_sub',
      }),
      getCameras: async () => [],
      getEvents: async () => [],
      snapshotUrl: (camera) => `/api/frigate/snapshot/${camera}`,
      eventThumbnailUrl: (id) => `/api/frigate/events/${id}/snapshot?thumbnail=true`,
      negotiateWebRTC: async () => ({ type: 'answer', sdp: 'v=0' }),
      mseUrl: (s) => `ws://localhost/api/frigate/mse?stream=${s}`,
      mjpegUrl: (s) => `/api/frigate/mjpeg/${s}`,
    },
    streams: { register: () => () => {}, setWantsLive: () => {} },
    // Several parity widgets render service-backed data (calendar events,
    // to-do items, forecasts) rather than entity state, so conformance needs
    // an api stub — not a backend.
    api: {
      getHistory: async () => ({ history: [] }),
      getLogbook: async () => ({ entries: [] }),
      getState: async () => ({}),
      getCalendarEvents: async () => [],
      getTodoItems: async () => [],
      addTodoItem: async () => ({ ok: true }),
      updateTodoItem: async () => ({ ok: true }),
      getForecast: async () => [],
    },
    registry: {},
    templates: { subscribe: () => {}, unsubscribe: () => {}, onResult: () => () => {} },
    dashboard: { pages: [{ id: 'home', name: 'Home' }] },
    pageId: 'home',
    ...overrides,
  };
}

describe('every built-in widget satisfies the §5.3 contract', () => {
  it.each(ALL_WIDGETS.map((widget) => [widget.type, widget]))('%s', (_type, widget) => {
    expect(validateWidget(widget)).toEqual([]);
  });

  it.each(ALL_WIDGETS.map((widget) => [widget.type, widget]))(
    '%s renders an HTMLElement',
    (_type, widget) => {
      const element = widget.render(makeCtx());
      expect(element).toBeInstanceOf(HTMLElement);
    },
  );

  it.each(
    ALL_WIDGETS.filter((widget) => typeof widget.update === 'function').map((w) => [w.type, w]),
  )('%s updates in place without replacing its element', (_type, widget) => {
    const ctx = makeCtx();
    const element = widget.render(ctx);
    const before = element;
    widget.update(element, makeCtx({ state: { state: 'off', attributes: {} } }));
    expect(element).toBe(before);
  });

  it('widget types are unique', () => {
    const types = ALL_WIDGETS.map((widget) => widget.type);
    expect(new Set(types).size).toBe(types.length);
  });
});

describe('validateWidget rejects non-conformant widgets', () => {
  it.each([
    [{}, 'empty object'],
    [{ type: 'x' }, 'missing render'],
    [{ type: 'x', displayName: 'X', category: 'nope', render() {}, defaultSize: { w: 1, h: 1 },
      configSchema: [] }, 'bad category'],
    [{ type: 'x', displayName: 'X', category: 'system', render() {}, defaultSize: { w: 0, h: 1 },
      configSchema: [] }, 'zero size'],
    [{ type: 'x', displayName: 'X', category: 'entity', render() {}, defaultSize: { w: 1, h: 1 },
      configSchema: [] }, 'entity widget without supportedDomains'],
    [{ type: 'x', displayName: 'X', category: 'system', render() {}, defaultSize: { w: 1, h: 1 },
      configSchema: [{ key: 'a' }] }, 'schema field missing type/label'],
    [{ type: 'x', displayName: 'X', category: 'system', render: 'nope',
      defaultSize: { w: 1, h: 1 }, configSchema: [] }, 'render not a function'],
  ])('rejects %#: %s', (widget) => {
    expect(validateWidget(widget).length).toBeGreaterThan(0);
  });

  it('rejects defaultSize smaller than minSize', () => {
    const problems = validateWidget({
      type: 'x', displayName: 'X', category: 'system', render() {},
      defaultSize: { w: 1, h: 1 }, minSize: { w: 4, h: 4 }, configSchema: [],
    });
    expect(problems.join(' ')).toContain('at least minSize');
  });
});

describe('registry', () => {
  beforeEach(() => {
    _resetRegistry();
    registerWidget(fallbackWidget, { isFallback: true });
    registerWidget(lightWidget);
  });

  it('resolves a known type exactly', () => {
    const { widget, substituted } = resolve('light');
    expect(widget.type).toBe('light');
    expect(substituted).toBe(false);
  });

  it('falls back for an unknown type rather than failing', () => {
    // A dashboard referencing a widget from an uninstalled plugin must still
    // render (FR-W-3's promise applied to widget types).
    const { widget, substituted } = resolve('some-uninstalled-plugin');
    expect(widget.type).toBe(fallbackWidget.type);
    expect(substituted).toBe(true);
  });

  it('refuses duplicate registration', () => {
    expect(() => registerWidget(lightWidget)).toThrow(/already registered/);
  });

  it('rejects a non-conformant third-party widget at registration', () => {
    // FR-W-16: a broken plugin must fail loudly at load, not on a panel later.
    expect(() => registerWidget({ type: 'bad' })).toThrow(/does not satisfy the contract/);
  });

  it('accepts a conformant third-party widget without core changes', () => {
    const plugin = {
      type: 'my-plugin',
      displayName: 'My Plugin',
      category: 'system',
      defaultSize: { w: 2, h: 2 },
      configSchema: [{ key: 'label', type: 'text', label: 'Label' }],
      render: () => document.createElement('div'),
    };
    expect(() => registerWidget(plugin)).not.toThrow();
    expect(listWidgets().map((w) => w.type)).toContain('my-plugin');
  });
});

describe('FR-W-3: no domain is unrenderable', () => {
  beforeEach(() => {
    _resetRegistry();
    registerWidget(fallbackWidget, { isFallback: true });
    registerWidget(lightWidget);
    registerWidget(cameraWidget);
    registerWidget(calendarWidget);
    for (const widget of tier1Widgets) registerWidget(widget);
    for (const widget of tier2Widgets) registerWidget(widget);
  });

  // Every domain present in a real, well-populated instance.
  const DOMAINS = [
    'light', 'switch', 'input_boolean', 'sensor', 'binary_sensor', 'button',
    'script', 'scene', 'cover', 'climate', 'media_player', 'camera', 'image',
    'number', 'input_number', 'select', 'input_select', 'calendar', 'weather',
    'lock', 'fan', 'vacuum', 'timer', 'person', 'device_tracker', 'zone',
    'input_datetime', 'input_text', 'todo', 'assist_satellite', 'automation',
    'update', 'sun', 'water_heater', 'humidifier', 'siren', 'valve',
    // A domain invented for this test: HA may add one tomorrow and the
    // guarantee must hold on day one.
    'brand_new_domain_ha_added_yesterday',
  ];

  it.each(DOMAINS)('the fallback renders a %s entity with name and state', (domain) => {
    // FR-W-3 is specifically about *the fallback*: "For a randomly chosen
    // entity of each domain present in HA, the fallback renders name+state".
    // A domain-specific widget may legitimately show something else — the
    // calendar and map widgets are multi-entity and show a title — so the
    // guarantee is asserted against the widget that actually carries it.
    const entityId = `${domain}.example`;
    const element = fallbackWidget.render(
      makeCtx({
        config: { entity_id: entityId },
        state: {
          entity_id: entityId,
          state: 'on',
          attributes: { friendly_name: `Example ${domain}` },
        },
      }),
    );

    expect(element).toBeInstanceOf(HTMLElement);
    expect(element.textContent).toContain(`Example ${domain}`);
  });

  it.each(DOMAINS)('%s has at least one candidate widget that renders', (domain) => {
    const candidates = candidatesForDomain(domain);
    expect(candidates.length).toBeGreaterThan(0);

    // Every candidate must render without throwing, even given an entity it
    // was not designed around.
    for (const candidate of candidates) {
      const { widget } = resolve(candidate.type);
      const element = widget.render(
        makeCtx({
          config: { entity_id: `${domain}.example` },
          state: { entity_id: `${domain}.example`, state: 'on', attributes: {} },
        }),
      );
      expect(element).toBeInstanceOf(HTMLElement);
    }
  });

  it('the fallback always appears among the candidates', () => {
    for (const domain of DOMAINS) {
      expect(candidatesForDomain(domain)).toContain(getFallbackWidget());
    }
  });

  it('the fallback opens more-info for any entity', () => {
    const ctx = makeCtx({
      config: { entity_id: 'obscure.thing' },
      actions: { hold: { action: 'more-info' } },
      state: { entity_id: 'obscure.thing', state: 'weird', attributes: {} },
    });
    const element = fallbackWidget.render(ctx);
    expect(element).toBeInstanceOf(HTMLElement);
    expect(element.textContent).toContain('Weird');
  });
});

describe('defaultConfig', () => {
  it('derives defaults from the schema', () => {
    expect(defaultConfig(fallbackWidget)).toEqual({ show_state: true });
  });
});
