/**
 * The demo house's Home Assistant, in the visitor's browser: the states the
 * real server sent the screens (the capture), and how the house answers a
 * service call (demo/house.py `next_state`, the same rules): a light turned on
 * reports `on`, a blind closed reports `closed`. Kept for the browser tab
 * (sessionStorage), so switching from the wall to the phone keeps the lights
 * you turned off.
 */

const STORE = 'homeframe-demo-house';
const SHOPPING = ['Oat milk', 'Bananas', 'Coffee beans', 'Birthday candles'];

function load(key, fallback) {
  try {
    const saved = JSON.parse(sessionStorage.getItem(key) ?? 'null');
    return saved ?? fallback;
  } catch {
    return fallback;
  }
}

function save(key, value) {
  try {
    sessionStorage.setItem(key, JSON.stringify(value));
  } catch {
    // A private window: the house lasts as long as the page.
  }
}

/** What an entity reports after a call, or null for no change (demo/house.py). */
export function nextState(domain, service, data, current) {
  let state = current.state;
  const attrs = { ...current.attributes };
  const kind = current.entity_id.split('.')[0];
  let call = service;
  if (call === 'toggle' && kind !== 'cover') call = state === 'on' ? 'turn_off' : 'turn_on';
  if (['light', 'switch', 'fan', 'input_boolean'].includes(kind) && ['turn_on', 'turn_off'].includes(call)) {
    if (kind === 'light') {
      if (call === 'turn_on') {
        attrs.brightness = Number(data.brightness ?? attrs.brightness ?? 200);
        if (data.brightness_pct !== undefined) attrs.brightness = Math.round((Number(data.brightness_pct) * 255) / 100);
        if (data.color_temp_kelvin !== undefined) attrs.color_temp_kelvin = Number(data.color_temp_kelvin);
      } else {
        delete attrs.brightness;
      }
    }
    if (kind === 'fan') attrs.percentage = call === 'turn_on' ? Number(data.percentage ?? 50) : 0;
    return { state: call === 'turn_on' ? 'on' : 'off', attributes: attrs };
  }
  if (kind === 'fan' && service === 'set_percentage') {
    attrs.percentage = Number(data.percentage ?? 0);
    return { state: attrs.percentage ? 'on' : 'off', attributes: attrs };
  }
  if (kind === 'cover') {
    const to = (position) => {
      attrs.current_position = position;
      return { state: position ? 'open' : 'closed', attributes: attrs };
    };
    if (service === 'open_cover') return to(100);
    if (service === 'close_cover') return to(0);
    if (service === 'toggle') return to(state === 'closed' ? 100 : 0);
    if (service === 'set_cover_position') return to(Math.max(0, Math.min(100, Number(data.position ?? 0))));
    return null;
  }
  if (kind === 'lock' && (service === 'lock' || service === 'unlock')) {
    return { state: service === 'lock' ? 'locked' : 'unlocked', attributes: attrs };
  }
  if (kind === 'media_player') {
    if (['media_play', 'media_pause', 'media_play_pause'].includes(service)) {
      const playing = service === 'media_play' || (service === 'media_play_pause' && state !== 'playing');
      if (playing) {
        attrs.media_position_updated_at = new Date().toISOString();
      } else if (attrs.media_position_updated_at && state === 'playing') {
        const ran = (Date.now() - Date.parse(attrs.media_position_updated_at)) / 1000;
        attrs.media_position = Math.min(attrs.media_duration ?? 0, (attrs.media_position ?? 0) + ran);
        attrs.media_position_updated_at = new Date().toISOString();
      }
      return { state: playing ? 'playing' : 'paused', attributes: attrs };
    }
    if (service === 'volume_set') {
      attrs.volume_level = Number(data.volume_level ?? attrs.volume_level ?? 0.3);
      return { state, attributes: attrs };
    }
    if (service === 'volume_mute') {
      attrs.is_volume_muted = Boolean(data.is_volume_muted);
      return { state, attributes: attrs };
    }
    if (service === 'turn_on' || service === 'turn_off') {
      return { state: service === 'turn_on' ? 'on' : 'off', attributes: attrs };
    }
    return null;
  }
  if (kind === 'climate') {
    if (service === 'set_temperature' && data.temperature !== undefined) {
      attrs.temperature = Number(data.temperature);
      return { state, attributes: attrs };
    }
    if (service === 'set_hvac_mode' && data.hvac_mode) return { state: data.hvac_mode, attributes: attrs };
    return null;
  }
  if (kind === 'timer') {
    if (service === 'start') {
      const seconds = parseDuration(data.duration ?? attrs.duration ?? '0:05:00');
      attrs.finishes_at = new Date(Date.now() + seconds * 1000).toISOString();
      attrs.remaining = attrs.duration;
      return { state: 'active', attributes: attrs };
    }
    if (service === 'cancel' || service === 'finish') return { state: 'idle', attributes: attrs };
    if (service === 'pause') return { state: 'paused', attributes: attrs };
    return null;
  }
  if (kind === 'scene' || kind === 'script') {
    return { state: kind === 'scene' ? new Date().toISOString() : 'off', attributes: attrs };
  }
  return null;
}

function parseDuration(text) {
  const parts = String(text).split(':').map(Number);
  return parts.reduce((total, n) => total * 60 + (Number.isFinite(n) ? n : 0), 0);
}

/** What a scene does in the demo house (Home Assistant would know). */
const SCENES = {
  'scene.movie_night': [
    ['light', 'turn_on', { entity_id: 'light.living_room_floor_lamp', brightness: 60 }],
    ['light', 'turn_off', { entity_id: 'light.living_room_ceiling' }],
    ['cover', 'close_cover', { entity_id: 'cover.living_room_blinds' }],
  ],
};

export function createHouse({ states: initial, sunUp }) {
  const stamp = new Date().toISOString();
  const fresh = {};
  for (const [id, state] of Object.entries(initial)) {
    fresh[id] = { ...state, last_changed: state.last_changed ?? stamp, last_updated: state.last_updated ?? stamp };
  }
  const states = load(STORE, null) ?? fresh;
  // Entities a newer capture added, kept beside the saved ones.
  for (const [id, state] of Object.entries(fresh)) if (!states[id]) states[id] = state;
  const todo = load(`${STORE}-todo`, SHOPPING.map((summary, i) => ({ uid: `t${i}`, summary, status: 'needs_action' })));
  const listeners = new Set();

  // The sun as it is where the visitor is: the board's `auto` night follows it.
  const sun = () => {
    const up = sunUp();
    return { entity_id: 'sun.sun', state: up ? 'above_horizon' : 'below_horizon',
      attributes: { friendly_name: 'Sun', elevation: up ? 21 : -12 }, last_changed: stamp, last_updated: stamp };
  };
  states['sun.sun'] = sun();

  const publish = (changed) => {
    save(STORE, states);
    for (const fn of listeners) fn(changed);
  };

  const set = (id, next) => {
    const now = new Date().toISOString();
    const before = states[id];
    states[id] = {
      ...before, ...next, entity_id: id,
      last_changed: before?.state === next.state ? before?.last_changed ?? now : now,
      last_updated: now,
    };
    return states[id];
  };

  const targets = (target = {}, data = {}) => {
    const ids = target.entity_id ?? data.entity_id ?? [];
    return Array.isArray(ids) ? ids : [ids];
  };

  const todoCount = () => {
    const open = todo.filter((item) => item.status === 'needs_action').length;
    const changed = { 'todo.shopping_list': set('todo.shopping_list', { state: String(open), attributes: states['todo.shopping_list']?.attributes ?? {} }) };
    save(`${STORE}-todo`, todo);
    publish(changed);
  };

  return {
    states,
    onChange(fn) {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
    /** Official weather alerts on every weather entity, as the server puts them (events.js `weather`). */
    weatherAlerts(alerts) {
      const changed = {};
      for (const id of Object.keys(states).filter((key) => key.startsWith('weather.'))) {
        changed[id] = set(id, { state: states[id].state, attributes: { ...states[id].attributes, alerts } });
      }
      publish(changed);
    },
    /** A service call from a screen: the house answers it, the screens hear. */
    call(domain, service, target, data = {}) {
      if (domain === 'scene' && service === 'turn_on') {
        const changed = {};
        for (const id of targets(target, data)) {
          for (const [d, s, args] of SCENES[id] ?? []) {
            const current = states[args.entity_id];
            const next = current && nextState(d, s, args, current);
            if (next) changed[args.entity_id] = set(args.entity_id, next);
          }
          if (states[id]) changed[id] = set(id, { state: new Date().toISOString(), attributes: states[id].attributes });
        }
        publish(changed);
        return;
      }
      if (domain === 'todo') {
        this.todo(service, data);
        return;
      }
      const changed = {};
      for (const id of targets(target, data)) {
        const current = states[id];
        if (!current) continue;
        const next = nextState(domain, service, data, current);
        if (next) changed[id] = set(id, next);
      }
      if (Object.keys(changed).length) publish(changed);
    },
    todoItems: () => todo.map((item) => ({ ...item })),
    todo(service, data = {}) {
      if (service === 'add_item' && data.item) {
        todo.push({ uid: `t${Date.now()}-${todo.length}`, summary: String(data.item), status: 'needs_action' });
      } else if (service === 'update_item') {
        for (const item of todo) {
          if (data.item === item.uid || data.item === item.summary) {
            if (data.status) item.status = data.status;
            if (data.rename) item.summary = data.rename;
          }
        }
      } else if (service === 'remove_item') {
        const gone = Array.isArray(data.item) ? data.item : [data.item];
        for (let i = todo.length - 1; i >= 0; i -= 1) if (gone.includes(todo[i].uid) || gone.includes(todo[i].summary)) todo.splice(i, 1);
      } else {
        return;
      }
      todoCount();
    },
    /** Back to the house as it was captured. */
    reset() {
      try {
        sessionStorage.removeItem(STORE);
        sessionStorage.removeItem(`${STORE}-todo`);
      } catch {
        // Nothing saved.
      }
    },
    /** The sun moved (the visitor's clock crossed dusk or dawn). */
    tick() {
      const now = sun();
      if (states['sun.sun']?.state !== now.state) {
        states['sun.sun'] = now;
        publish({ 'sun.sun': now });
      }
    },
  };
}
