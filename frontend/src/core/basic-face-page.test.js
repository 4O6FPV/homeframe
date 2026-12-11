import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

/* The basic face (backend homeframe/pages/basic.html and basic.js, issue 77),
 * run as an iPad on iOS 12 runs it: the page's own markup, its script handed a
 * `location` and an XMLHttpRequest of the test's, and none of the newer
 * platform. `fetch`, `Promise`, the observers and their kin are undefined
 * inside the script (it is called with them as empty parameters), and
 * `Array.prototype.at` and `Object.hasOwn` are deleted while it runs, which is
 * also what keeps it from sending itself to the full screens.
 * tools/old-webkit.test.js holds the syntax; this holds the behavior. */
const PAGES = resolve(import.meta.dirname, '../../../backend/homeframe/pages');
const HTML = readFileSync(resolve(PAGES, 'basic.html'), 'utf8');
const SCRIPT = readFileSync(resolve(PAGES, 'basic.js'), 'utf8');

const ABSENT = ['fetch', 'Promise', 'Symbol', 'Map', 'Set', 'WeakMap', 'Proxy', 'Reflect',
  'ResizeObserver', 'IntersectionObserver', 'MutationObserver', 'PointerEvent',
  'requestAnimationFrame', 'requestIdleCallback', 'queueMicrotask', 'AbortController',
  'URL', 'URLSearchParams', 'localStorage', 'sessionStorage', 'customElements', 'globalThis'];

// 5:05 pm UTC on a Monday; the house is eight hours behind it.
const NOW = Date.UTC(2026, 0, 5, 17, 5, 0);

function model(over = {}) {
  return {
    v: 1, build: 'b1', poll_s: 20, lang: 'en-US', dir: 'ltr',
    now_ms: NOW, offset_min: -480, hour12: true, am: 'am', pm: 'pm', digits: null,
    date: 'Monday, January 5', title: 'Kitchen', night: false,
    colors: { ground: '#101418', surface: '#1a2028', ink: '#f0f2f5', dim: '#9099a4', accent: '#e0a040', accent_ink: '#181008' },
    weather: { temperature: '64°', condition: 'Cloudy', high: 'H 70°', low: 'L 52°' },
    events: [{ when: 'Today 6 pm', title: 'Dinner' }],
    tiles: [
      { key: 'lights', label: 'Lights', state: 'On', on: true, can: true },
      { key: 'fan', label: 'Fan', state: 'Off', on: false, can: true },
      { key: 'garage', label: 'Garage', state: 'Closed', on: null, can: false },
    ],
    problem: null,
    words: { title: 'Basic view', reconnecting: 'Reconnecting…', unpaired: 'This screen is no longer paired.', failed: 'That didn’t work. Try again.' },
    ...over,
  };
}

let requests;
let location;

class OldXhr {
  constructor() { this.headers = {}; this.readyState = 0; this.status = 0; this.responseText = ''; requests.push(this); }
  open(method, url) { this.method = method; this.url = url; }
  setRequestHeader(name, value) { this.headers[name] = value; }
  send(body) { this.body = body; }
  answer(status, data) {
    this.status = status;
    this.responseText = data === undefined ? '' : JSON.stringify(data);
    this.readyState = 4;
    old(() => this.onreadystatechange());
  }
  fail() { old(() => this.onerror()); }
}

/** Run `fn` as on a browser from before Array.prototype.at and Object.hasOwn. */
function old(fn) {
  const at = Object.getOwnPropertyDescriptor(Array.prototype, 'at');
  const hasOwn = Object.getOwnPropertyDescriptor(Object, 'hasOwn');
  delete Array.prototype.at;
  delete Object.hasOwn;
  try {
    return fn();
  } finally {
    if (at) Object.defineProperty(Array.prototype, 'at', at);
    if (hasOwn) Object.defineProperty(Object, 'hasOwn', hasOwn);
  }
}

/** Load the page with `inline` as its model and run its script. */
function open(inline, { search = '', base = '', modern = false, win = {} } = {}) {
  const page = HTML
    .replace(/__LANG__/g, 'en-US').replace(/__DIR__/g, 'ltr').replace(/__PREFIX__/g, base)
    .replace(/__CSRF_COOKIE__/g, 'hadash_csrf').replace(/__CSRF_HEADER__/g, 'X-CSRF-Token')
    .replace(/__BUILD__/g, 'b1').replace(/__TITLE__/g, 'Basic view')
    .replace('__MODEL__', JSON.stringify(inline === undefined ? null : inline));
  const parsed = new DOMParser().parseFromString(page, 'text/html');
  for (const attr of parsed.documentElement.attributes) document.documentElement.setAttribute(attr.name, attr.value);
  document.body.innerHTML = parsed.body.innerHTML;
  document.body.className = '';
  location = { search, replace: vi.fn(), reload: vi.fn() };
  const fakeWindow = { JSON, XMLHttpRequest: OldXhr, addEventListener: vi.fn(), ...win };
  const run = () => new Function('window', 'location', 'XMLHttpRequest', ...ABSENT, SCRIPT)(fakeWindow, location, OldXhr);
  if (modern) run(); else old(run);
}

const text = (id) => document.getElementById(id).textContent;
const tiles = () => [...document.querySelectorAll('#tiles .tile')];
const tick = (ms) => old(() => vi.advanceTimersByTime(ms));
const click = (node) => old(() => node.dispatchEvent(new MouseEvent('click', { bubbles: true })));

beforeEach(() => {
  requests = [];
  vi.useFakeTimers();
  vi.setSystemTime(NOW);
  document.cookie = 'hadash_csrf=tok-1';
});

afterEach(() => {
  vi.useRealTimers();
  document.body.innerHTML = '';
});

describe('the basic face: what it draws', () => {
  it('draws the model it arrived with, before any request', () => {
    open(model());
    expect(location.replace).not.toHaveBeenCalled();
    expect(requests).toEqual([]);
    expect(text('title')).toBe('Kitchen');
    expect(text('date')).toBe('Monday, January 5');
    expect(text('temp')).toBe('64°');
    expect(text('cond')).toBe('Cloudy');
    expect(text('hilo')).toBe('H 70° · L 52°');
    expect(document.getElementById('weather').hasAttribute('hidden')).toBe(false);
    expect([...document.querySelectorAll('#events li')].map((li) => li.textContent)).toEqual(['Today 6 pmDinner']);
    expect(tiles().map((t) => [t.tagName, t.className, t.textContent])).toEqual([
      ['BUTTON', 'tile on', 'LightsOn'],
      ['BUTTON', 'tile', 'FanOff'],
      ['DIV', 'tile', 'GarageClosed'],
    ]);
    expect(tiles()[0].getAttribute('aria-pressed')).toBe('true');
    expect(document.getElementById('note').hasAttribute('hidden')).toBe(true);
  });

  it('keeps the house’s time, whatever the device’s clock and zone say', () => {
    // The iPad's own clock is three years and some hours out.
    vi.setSystemTime(Date.UTC(2023, 5, 1, 3, 40, 0));
    open(model());
    expect(text('time')).toBe('9:05');
    expect(text('ampm')).toBe('am');
    tick(60_000);
    expect(text('time')).toBe('9:06');
  });

  it('writes a 24-hour clock, and another language’s digits', () => {
    open(model({ hour12: false }));
    expect(text('time')).toBe('09:05');
    expect(text('ampm')).toBe('');
    open(model({ digits: '٠١٢٣٤٥٦٧٨٩', am: 'ص', dir: 'rtl', lang: 'ar-EG' }));
    expect(text('time')).toBe('٩:٠٥');
    expect(text('ampm')).toBe('ص');
    expect(document.documentElement.getAttribute('dir')).toBe('rtl');
    expect(document.documentElement.getAttribute('lang')).toBe('ar-EG');
  });

  it('wears the theme’s colors, and only colors', () => {
    open(model({ colors: { ground: '#101418', ink: 'url(x)', accent: '#e0a040' } }));
    const style = document.documentElement.style;
    expect(style.getPropertyValue('--ground')).toBe('#101418');
    expect(style.getPropertyValue('--accent')).toBe('#e0a040');
    expect(style.getPropertyValue('--ink')).not.toBe('url(x)');
  });

  it('goes quiet at night, and gives the screen to the clock when no tile can be shown', () => {
    open(model({ night: true }));
    expect(document.body.className.trim()).toBe('night');
    open(model({ tiles: [], weather: null, events: [] }));
    expect(document.body.className.trim()).toBe('no-tiles');
    expect(document.getElementById('weather').hasAttribute('hidden')).toBe(true);
    expect(document.getElementById('events').hasAttribute('hidden')).toBe(true);
  });

  it('says the model’s problem, as text', () => {
    open(model({ tiles: [], problem: 'This screen doesn’t have a board yet. <b>Pick one</b>' }));
    expect(text('note')).toBe('This screen doesn’t have a board yet. <b>Pick one</b>');
    expect(document.querySelector('#note b')).toBeNull();
  });

  it('never reads a label as markup', () => {
    open(model({ tiles: [{ key: 'k', label: '<img src=x onerror=alert(1)>', state: '<i>On</i>', on: true, can: true }] }));
    expect(document.querySelector('#tiles img, #tiles i')).toBeNull();
    expect(tiles()[0].textContent).toBe('<img src=x onerror=alert(1)><i>On</i>');
  });

  it('drifts a few pixels every five minutes', () => {
    open(model());
    const face = document.getElementById('face');
    expect(face.style.transform).toBe('');
    tick(300_000);
    expect(face.style.transform).toBe('translate(3px, 2px)');
  });
});

describe('the basic face: asking the server', () => {
  it('asks again every poll_s seconds and draws what changed', () => {
    open(model());
    tick(19_999);
    expect(requests).toHaveLength(0);
    tick(1);
    expect(requests).toHaveLength(1);
    expect([requests[0].method, requests[0].url]).toEqual(['GET', '/api/basic/face']);
    requests[0].answer(200, model({ now_ms: NOW + 20_000, tiles: [{ key: 'lights', label: 'Lights', state: 'Off', on: false, can: true }] }));
    expect(tiles().map((t) => t.textContent)).toEqual(['LightsOff']);
    tick(20_000);
    expect(requests).toHaveLength(2);
  });

  it('asks at once when it arrived without a model', () => {
    open(null);
    expect(requests).toHaveLength(1);
    requests[0].answer(200, model());
    expect(text('title')).toBe('Kitchen');
  });

  it('uses the address it was served under (Home Assistant’s ingress)', () => {
    open(null, { base: '/api/hassio_ingress/abc' });
    expect(requests[0].url).toBe('/api/hassio_ingress/abc/api/basic/face');
  });

  it('backs off while the server is away, says so, and recovers', () => {
    open(model());
    const gaps = [];
    let last = 0;
    let waited = 0;
    for (let n = 1; n <= 7; n += 1) {
      while (requests.length < n) { tick(1000); waited += 1000; }
      gaps.push(waited - last);
      last = waited;
      requests[n - 1].fail();
      // One miss is not worth a line on the wall; two is.
      expect(text('note')).toBe(n >= 2 ? 'Reconnecting…' : '');
    }
    expect(gaps).toEqual([20_000, 40_000, 80_000, 160_000, 300_000, 300_000, 300_000]);
    // The tiles it last knew stay up.
    expect(tiles()).toHaveLength(3);
    tick(300_000);
    requests[7].answer(200, model({ now_ms: NOW + waited }));
    expect(document.getElementById('note').hasAttribute('hidden')).toBe(true);
    tick(20_000);
    expect(requests).toHaveLength(9);
  });

  it('treats a server error and an unreadable answer as away', () => {
    open(model());
    tick(20_000);
    requests[0].answer(502);
    tick(40_000);
    requests[1].answer(200, { nothing: true });
    expect(text('note')).toBe('Reconnecting…');
    expect(tiles()).toHaveLength(3);
  });

  it('shows a pairing code again when the screen was unpaired', () => {
    open(model(), { base: '/in' });
    tick(20_000);
    requests[0].answer(401, { detail: 'A valid device token is required' });
    expect(text('note')).toBe('This screen is no longer paired.');
    expect(location.replace).not.toHaveBeenCalled();
    tick(8000);
    expect(location.replace).toHaveBeenCalledWith('/in/pair');
    expect(requests).toHaveLength(1);
  });

  it('loads the new page after a deploy changed it', () => {
    open(model());
    tick(20_000);
    requests[0].answer(200, model({ build: 'b2' }));
    expect(location.reload).toHaveBeenCalledTimes(1);
  });
});

describe('the basic face: a tap', () => {
  it('switches a tile: at once on the glass, then by the server, then as the house says', () => {
    open(model());
    click(tiles()[0].querySelector('.tile-label'));
    // At once, before any answer.
    expect(tiles()[0].className).toBe('tile busy');
    expect(requests).toHaveLength(1);
    const sent = requests[0];
    expect([sent.method, sent.url, JSON.parse(sent.body)]).toEqual(['POST', '/api/basic/tile', { key: 'lights', on: false }]);
    expect(sent.headers['X-CSRF-Token']).toBe('tok-1');
    expect(sent.headers['Content-Type']).toBe('application/json');
    // A second tap while the first is on its way does nothing.
    click(tiles()[0]);
    expect(requests).toHaveLength(1);
    sent.answer(200, { ok: true });
    // It looks again soon instead of waiting out the 20 seconds.
    tick(1200);
    expect(requests).toHaveLength(2);
    // The house has not caught up yet: the tap still stands.
    requests[1].answer(200, model({ now_ms: NOW + 1200 }));
    expect(tiles()[0].className).toBe('tile busy');
    tick(1500);
    requests[2].answer(200, model({ now_ms: NOW + 2700, tiles: model().tiles.map((t) => (t.key === 'lights' ? { ...t, on: false, state: 'Off' } : t)) }));
    expect(tiles()[0].className).toBe('tile');
    expect(tiles()[0].textContent).toBe('LightsOff');
  });

  it('turns a tile on when it is off', () => {
    open(model());
    click(tiles()[1]);
    expect(JSON.parse(requests[0].body)).toEqual({ key: 'fan', on: true });
    expect(tiles()[1].className).toBe('tile on busy');
  });

  it('puts the tile back and says why when the server refuses', () => {
    open(model());
    click(tiles()[0]);
    requests[0].answer(200, { ok: false, error: 'Not allowed on this screen', code: 'not_allowed' });
    expect(tiles()[0].className).toBe('tile on');
    expect(text('note')).toBe('Not allowed on this screen');
    tick(5000);
    expect(document.getElementById('note').hasAttribute('hidden')).toBe(true);
  });

  it('puts the tile back when the tap never reached the server', () => {
    open(model());
    click(tiles()[0]);
    requests[0].fail();
    expect(tiles()[0].className).toBe('tile on');
    expect(text('note')).toBe('That didn’t work. Try again.');
  });

  it('gives up waiting for a house that never answers the tap', () => {
    open(model());
    click(tiles()[0]);
    requests[0].answer(200, { ok: true });
    for (let n = 1; n <= 4; n += 1) {
      tick(1500);
      if (requests[n]) requests[n].answer(200, model({ now_ms: NOW + n * 1500 }));
    }
    expect(tiles()[0].className).toBe('tile on');
  });

  it('does nothing for a tile that is only a reading', () => {
    open(model());
    click(tiles()[2]);
    expect(requests).toEqual([]);
  });
});

describe('the basic face: which browser stays', () => {
  it('sends a browser that can run the boards to its board', () => {
    open(model(), { modern: true, base: '/in' });
    expect(location.replace).toHaveBeenCalledWith('/in/panel');
    expect(text('title')).toBe('');
  });

  it('stays in a current browser when asked to (keep=1), for looking at it', () => {
    open(model(), { modern: true, search: '?keep=1' });
    expect(location.replace).not.toHaveBeenCalled();
    expect(text('title')).toBe('Kitchen');
  });

  it('sends a browser too old even for this to the page that says so', () => {
    open(model(), { win: { XMLHttpRequest: undefined } });
    expect(location.replace).toHaveBeenCalledWith('/pages/unsupported.html');
    expect(text('title')).toBe('');
    expect(requests).toEqual([]);
  });
});
