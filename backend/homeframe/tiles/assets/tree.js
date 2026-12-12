/* Homeframe custom tiles: what a tile may draw (docs/CUSTOM-TILES.md, API 2).
 *
 * A tile never touches a page. It describes its card as a small tree of
 * plain data, and this file decides whether that tree is one: a fixed list
 * of node types, each with a fixed list of fields, every field a number, a
 * true/false, one of a few named tokens, or text that is only ever shown as
 * text. There is no field for markup, an address, a style or a script, and a
 * tree with anything unknown in it is refused whole, not trimmed.
 *
 * Homeframe's code, run in the tile's frame before the renderer (host.js).
 * Pure: no document, no globals but `HomeframeTree`. Written for old
 * browsers: no arrow functions, no let. */
var HomeframeTree = (function () {
  'use strict';

  var LIMITS = { nodes: 64, depth: 6, children: 12, text: 160, label: 60, short: 12, id: 32 };

  var SIZES = ['xs', 's', 'm', 'l', 'xl', 'hero'];
  var TONES = ['text', 'muted', 'accent', 'good', 'warn', 'bad'];
  var GAPS = ['none', 'xs', 's', 'm', 'l'];
  var ICONS = [
    'alert', 'bolt', 'bulb', 'check', 'clock', 'down', 'droplet', 'fan', 'flame', 'home', 'leaf',
    'minus', 'moon', 'music', 'pause', 'play', 'plug', 'plus', 'power', 'snow', 'sun',
    'thermometer', 'up', 'wind'
  ];

  var TEXT = { kind: 'text', max: LIMITS.text };
  var LABEL = { kind: 'text', max: LIMITS.label };
  var SHORT = { kind: 'text', max: LIMITS.short };
  var BOOL = { kind: 'bool' };
  var NUMBER = { kind: 'number' };
  var ID = { kind: 'id' };
  var CHILDREN = { kind: 'children' };
  function oneOf(list) { return { kind: 'token', of: list }; }

  var BOX = {
    children: CHILDREN,
    gap: oneOf(GAPS),
    align: oneOf(['start', 'center', 'end', 'stretch', 'baseline']),
    justify: oneOf(['start', 'center', 'end', 'between']),
    pad: oneOf(['none', 's', 'm']),
    grow: BOOL
  };
  var METER = { value: NUMBER, min: NUMBER, max: NUMBER, tone: oneOf(TONES), label: LABEL };

  /** Every node type and every field it may carry. Nothing else exists. */
  var TYPES = {
    text: {
      fields: {
        text: TEXT, size: oneOf(SIZES), tone: oneOf(TONES), weight: oneOf(['regular', 'bold']),
        align: oneOf(['start', 'center', 'end']), wrap: BOOL, grow: BOOL
      },
      needs: ['text']
    },
    row: { fields: BOX, needs: ['children'] },
    column: { fields: BOX, needs: ['children'] },
    icon: { fields: { name: oneOf(ICONS), size: oneOf(['s', 'm', 'l', 'xl']), tone: oneOf(TONES) }, needs: ['name'] },
    bar: { fields: METER, needs: ['value'] },
    gauge: { fields: { value: NUMBER, min: NUMBER, max: NUMBER, tone: oneOf(TONES), label: LABEL, text: SHORT }, needs: ['value'] },
    button: {
      fields: {
        id: ID, label: LABEL, children: CHILDREN, variant: oneOf(['plain', 'outline', 'filled']),
        tone: oneOf(TONES), pressed: BOOL, disabled: BOOL, grow: BOOL
      },
      needs: ['id'],
      control: true
    },
    toggle: { fields: { id: ID, on: BOOL, label: LABEL, disabled: BOOL }, needs: ['id', 'on'], control: true },
    slider: {
      fields: { id: ID, value: NUMBER, min: NUMBER, max: NUMBER, step: NUMBER, label: LABEL, disabled: BOOL },
      needs: ['id', 'value'],
      control: true
    }
  };

  var has = Object.prototype.hasOwnProperty;
  var ID_RE = /^[a-z][a-z0-9_-]*$/;

  function plain(value) {
    if (value === null || typeof value !== 'object') return false;
    var proto = Object.getPrototypeOf(value);
    return proto === Object.prototype || proto === null;
  }

  function Refused(why) { this.why = why; }

  function field(spec, value, name, state, depth, inControl) {
    if (spec.kind === 'text') {
      if (typeof value !== 'string') throw new Refused(name + ' is not text');
      if (value.length > spec.max) throw new Refused(name + ' is longer than ' + spec.max + ' characters');
      return value;
    }
    if (spec.kind === 'bool') {
      if (value !== true && value !== false) throw new Refused(name + ' is not true or false');
      return value;
    }
    if (spec.kind === 'number') {
      if (typeof value !== 'number' || !isFinite(value) || Math.abs(value) > 1e9) throw new Refused(name + ' is not a number');
      return value;
    }
    if (spec.kind === 'token') {
      if (typeof value !== 'string' || spec.of.indexOf(value) === -1) throw new Refused(name + ' is not one of ' + spec.of.join(', '));
      return value;
    }
    if (spec.kind === 'id') {
      if (typeof value !== 'string' || value.length > LIMITS.id || !ID_RE.test(value)) throw new Refused(name + ' is not an id');
      if (has.call(state.ids, value)) throw new Refused('the id ' + value + ' is used twice');
      state.ids[value] = true;
      return value;
    }
    // children
    if (!Array.isArray(value)) throw new Refused(name + ' is not a list');
    if (value.length > LIMITS.children) throw new Refused('more than ' + LIMITS.children + ' children');
    var out = [];
    for (var i = 0; i < value.length; i += 1) out.push(node(value[i], state, depth + 1, inControl));
    return out;
  }

  function node(raw, state, depth, inControl) {
    if (depth > LIMITS.depth) throw new Refused('deeper than ' + LIMITS.depth + ' levels');
    state.nodes += 1;
    if (state.nodes > LIMITS.nodes) throw new Refused('more than ' + LIMITS.nodes + ' nodes');
    if (!plain(raw)) throw new Refused('a node is not a plain object');
    var type = raw.type;
    if (typeof type !== 'string' || !has.call(TYPES, type)) throw new Refused('unknown node type');
    var spec = TYPES[type];
    if (spec.control && inControl) throw new Refused('a control inside a button');
    var keys = Object.keys(raw);
    if (keys.length > 16) throw new Refused('too many fields');
    var out = { type: type };
    for (var i = 0; i < keys.length; i += 1) {
      var key = keys[i];
      if (key === 'type') continue;
      if (!has.call(spec.fields, key)) throw new Refused(type + ' has no field ' + String(key).slice(0, 24));
      out[key] = field(spec.fields[key], raw[key], type + '.' + key, state, depth, inControl || type === 'button');
    }
    for (var n = 0; n < spec.needs.length; n += 1) {
      if (!has.call(out, spec.needs[n])) throw new Refused(type + ' needs ' + spec.needs[n]);
    }
    if (has.call(out, 'min') || has.call(out, 'max') || type === 'slider' || type === 'bar' || type === 'gauge') {
      var min = has.call(out, 'min') ? out.min : 0;
      var max = has.call(out, 'max') ? out.max : 100;
      if (!(max > min)) throw new Refused(type + '.max is not above its min');
      if (has.call(out, 'step') && !(out.step > 0)) throw new Refused('slider.step is not above zero');
      out.min = min;
      out.max = max;
      out.value = Math.min(max, Math.max(min, out.value));
    }
    return out;
  }

  /**
   * `{ ok: true, tree }` with a copy that holds only known fields, or
   * `{ ok: false, why }`. Never throws, whatever it is handed.
   */
  function check(raw) {
    try {
      return { ok: true, tree: node(raw, { nodes: 0, ids: {} }, 1, false) };
    } catch (error) {
      return { ok: false, why: error instanceof Refused ? error.why : 'not a tree' };
    }
  }

  return { check: check, LIMITS: LIMITS, ICONS: ICONS, TYPES: Object.keys(TYPES) };
})();
