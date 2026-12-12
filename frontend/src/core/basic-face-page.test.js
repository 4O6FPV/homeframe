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
    scenes: [{ key: 'scene:scene.movie', label: 'Movie' }, { key: 'scene:scene.relax', label: 'Relax' }],
    problem: null,
    words: { pin_title: 'Enter the PIN', pin_ok: 'OK', pin_cancel: 'Cancel', pin_delete: 'Delete', title: 'Basic view', reconnecting: 'Reconnecting…', unpaired: 'This screen is no longer paired.', failed: 'That didn’t work. Try again.' },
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
function open(inline, { search = '', base = '', modern = false, win = {}, home = '' } = {}) {
  const page = HTML
    .replace(/__LANG__/g, 'en-US').replace(/__DIR__/g, 'ltr').replace(/__PREFIX__/g, base)
    .replace(/__CSRF_COOKIE__/g, 'hadash_csrf').replace(/__CSRF_HEADER__/g, 'X-CSRF-Token')
    .replace(/__BUILD__/g, 'b1').replace(/__TITLE__/g, 'Basic view').replace(/__HOME__/g, home)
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
const scenes = () => [...document.querySelectorAll('#scenes .scene')];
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
    open(model({ tiles: [], scenes: [], weather: null, events: [] }));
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
    expect(location.replace).toHaveBeenCalledWith('pair');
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

describe('the basic face: a scene', () => {
  it('draws the board’s scenes as buttons, and none when there are none', () => {
    open(model());
    expect(scenes().map((node) => [node.tagName, node.textContent, node.className])).toEqual([
      ['BUTTON', 'Movie', 'scene'], ['BUTTON', 'Relax', 'scene']]);
    expect(document.getElementById('scenes').hasAttribute('hidden')).toBe(false);
    open(model({ scenes: [] }));
    expect(scenes()).toEqual([]);
    expect(document.getElementById('scenes').hasAttribute('hidden')).toBe(true);
    // A model from before scenes draws as it did.
    open(model({ scenes: undefined }));
    expect(scenes()).toEqual([]);
  });

  it('keeps the side for a board with scenes and no tiles', () => {
    open(model({ tiles: [] }));
    expect(document.body.className).not.toContain('no-tiles');
    open(model({ tiles: [], scenes: [] }));
    expect(document.body.className).toContain('no-tiles');
  });

  it('runs a scene once, says it ran, and looks at the house soon', () => {
    open(model());
    click(scenes()[0]);
    expect(scenes()[0].className).toBe('scene busy');
    const sent = requests[0];
    expect([sent.method, sent.url, JSON.parse(sent.body)]).toEqual(['POST', '/api/basic/scene', { key: 'scene:scene.movie' }]);
    expect(sent.headers['X-CSRF-Token']).toBe('tok-1');
    click(scenes()[0]);
    expect(requests).toHaveLength(1);
    sent.answer(200, { ok: true });
    expect(scenes()[0].className).toBe('scene ran');
    expect(scenes()[1].className).toBe('scene');
    tick(1200);
    expect(requests).toHaveLength(2);
    expect(requests[1].url).toBe('/api/basic/face');
    requests[1].answer(200, model({ now_ms: NOW + 1200 }));
    tick(800);
    expect(scenes()[0].className).toBe('scene');
  });

  it('says why when the server refuses, and the button is a button again', () => {
    open(model());
    click(scenes()[1]);
    requests[0].answer(200, { ok: false, error: 'Not allowed on this screen', code: 'not_allowed' });
    expect(scenes()[1].className).toBe('scene');
    expect(text('note')).toBe('Not allowed on this screen');
    click(scenes()[1]);
    requests[1].fail();
    expect(text('note')).toBe('That didn’t work. Try again.');
  });

  it('never reads a scene’s label as markup', () => {
    open(model({ scenes: [{ key: 'scene:scene.x', label: '<img src=x onerror=1>' }] }));
    expect(document.querySelector('#scenes img')).toBeNull();
    expect(scenes()[0].textContent).toBe('<img src=x onerror=1>');
  });
});

describe('the basic face: the PIN pad', () => {
  const guarded = () => model({
    tiles: [{ key: 'lock-light', label: 'Porch', state: 'On', on: true, can: true, pin: true }, model().tiles[1]],
    scenes: [{ key: 'scene:scene.away', label: 'Away', pin: true }],
  });
  const pad = () => document.getElementById('pin');
  const up = () => !pad().hasAttribute('hidden');
  const press = (what) => click(pad().querySelector(`[data-pin="${what}"]`));
  const type = (digits) => [...digits].forEach(press);

  it('is not up until a guarded tile is tapped, and a plain tile never raises it', () => {
    open(guarded());
    expect(up()).toBe(false);
    click(tiles()[1]);
    expect(up()).toBe(false);
    expect(requests).toHaveLength(1);
  });

  it('asks before it sends, shows dots, and sends the PIN with the tap', () => {
    open(guarded());
    click(tiles()[0]);
    expect(up()).toBe(true);
    expect(requests).toEqual([]);
    expect(text('pin-title')).toBe('Enter the PIN');
    expect([text('pin-ok'), text('pin-cancel'), text('pin-back')]).toEqual(['OK', 'Cancel', 'Delete']);
    type('246');
    expect(text('pin-dots')).toBe('•••');
    expect(document.getElementById('pin-ok').disabled).toBe(true);
    press('ok');
    expect(requests).toEqual([]);
    type('9');
    press('back');
    type('8');
    expect(text('pin-dots')).toBe('••••');
    press('ok');
    expect(up()).toBe(false);
    expect(JSON.parse(requests[0].body)).toEqual({ key: 'lock-light', on: false, pin: '2468' });
    expect(tiles()[0].className).toBe('tile busy');
    requests[0].answer(200, { ok: true });
    expect(up()).toBe(false);
  });

  it('never writes the digits to the page, a cookie or storage', () => {
    const cookieBefore = document.cookie;
    open(guarded());
    click(tiles()[0]);
    type('2468');
    expect(document.documentElement.outerHTML).not.toContain('2468');
    expect(document.querySelector('input')).toBeNull();
    press('ok');
    requests[0].answer(200, { ok: true });
    expect(document.documentElement.outerHTML).not.toContain('2468');
    expect(document.cookie).toBe(cookieBefore);
    // Up again for another tap, it starts empty.
    tick(5000);
    click(scenes()[0]);
    expect(text('pin-dots')).toBe('\u00a0');
  });

  it('comes back saying so when the PIN was wrong, and puts the tile back', () => {
    open(guarded());
    click(tiles()[0]);
    type('1111');
    press('ok');
    requests[0].answer(200, { ok: false, error: 'Wrong PIN. Try again.', code: 'pin_required' });
    expect(tiles()[0].className).toBe('tile on');
    expect(up()).toBe(true);
    expect(text('pin-error')).toBe('Wrong PIN. Try again.');
    expect(text('pin-dots')).toBe('\u00a0');
    type('2');
    expect(text('pin-error')).toBe('');
  });

  it('says it when the screen is locked out, without the pad', () => {
    open(guarded());
    click(tiles()[0]);
    type('1111');
    press('ok');
    requests[0].answer(200, { ok: false, error: 'Too many wrong PINs. Try again later.', code: 'pin_locked' });
    expect(up()).toBe(false);
    expect(text('note')).toBe('Too many wrong PINs. Try again later.');
  });

  it('asks when the server does, for a tile the model did not mark', () => {
    open(model());
    click(tiles()[0]);
    requests[0].answer(200, { ok: false, error: 'Enter the PIN', code: 'pin_required' });
    expect(up()).toBe(true);
    expect(text('pin-error')).toBe('');
    type('2468');
    press('ok');
    expect(JSON.parse(requests[1].body)).toEqual({ key: 'lights', on: false, pin: '2468' });
  });

  it('runs a guarded scene with the PIN', () => {
    open(guarded());
    click(scenes()[0]);
    expect(up()).toBe(true);
    type('2468');
    press('ok');
    expect([requests[0].url, JSON.parse(requests[0].body)]).toEqual(['/api/basic/scene', { key: 'scene:scene.away', pin: '2468' }]);
    requests[0].answer(200, { ok: true });
    expect(scenes()[0].className).toBe('scene ran');
  });

  it('is put away by Cancel, and by itself when nobody touches it', () => {
    open(guarded());
    click(tiles()[0]);
    type('24');
    press('cancel');
    expect(up()).toBe(false);
    click(tiles()[0]);
    expect(text('pin-dots')).toBe('\u00a0');
    type('24');
    tick(29000);
    expect(up()).toBe(true);
    type('6');
    tick(29000);
    expect(up()).toBe(true);
    tick(1500);
    expect(up()).toBe(false);
    expect(requests.filter((r) => r.method === 'POST')).toEqual([]);
    // Too late: a press on a pad that is away does nothing.
    press('1');
    click(tiles()[0]);
    expect(text('pin-dots')).toBe('\u00a0');
  });

  it('takes no more than twelve digits, and writes them in the screen’s own', () => {
    open({ ...guarded(), digits: '٠١٢٣٤٥٦٧٨٩' });
    click(tiles()[0]);
    expect(pad().querySelector('[data-pin="7"]').textContent).toBe('٧');
    type('1234567890123');
    expect(text('pin-dots')).toHaveLength(12);
    press('ok');
    expect(JSON.parse(requests[0].body).pin).toBe('123456789012');
  });
});

describe('the basic face: the Home Screen icon', () => {
  // "Add to Home Screen" makes an icon for the address as it is: the page
  // keeps its Home Screen pass there (backend panels/home_link.py), and the
  // icon's first opening spends it.
  const history = () => ({ replaceState: vi.fn() });

  it('puts its pass in its own address', () => {
    const hist = history();
    open(model(), { home: 'WyJraXRjaGVuIl0.abc-DEF_123', win: { history: hist } });
    expect(hist.replaceState).toHaveBeenCalledTimes(1);
    expect(hist.replaceState).toHaveBeenCalledWith(null, '', 'basic?home=WyJraXRjaGVuIl0.abc-DEF_123');
    expect(text('title')).toBe('Kitchen');
  });

  it('leaves an address that already has it alone, as the icon opens it', () => {
    const hist = history();
    open(model(), { home: 'pass.1', search: '?home=pass.1', win: { history: hist } });
    expect(hist.replaceState).not.toHaveBeenCalled();
  });

  it('keeps keep=1 beside it', () => {
    const hist = history();
    open(model(), { home: 'pass.1', search: '?keep=1', modern: true, win: { history: hist } });
    expect(hist.replaceState).toHaveBeenCalledWith(null, '', 'basic?keep=1&home=pass.1');
  });

  it('writes nothing the server did not make: no pass, or one with other characters', () => {
    const hist = history();
    open(model(), { home: '', win: { history: hist } });
    open(model(), { home: 'a&b=c', win: { history: hist } });
    expect(hist.replaceState).not.toHaveBeenCalled();
  });

  it('follows the pass the poll carries: the one it showed was spent by an icon', () => {
    const hist = history();
    open(model(), { home: 'pass.1', search: '?home=pass.1', win: { history: hist } });
    tick(20_000);
    requests[0].answer(200, model({ home: 'pass.2' }));
    expect(hist.replaceState).toHaveBeenCalledWith(null, '', 'basic?home=pass.2');
    // An icon's own page is told no pass (it has its key): its address stays.
    tick(20_000);
    requests[1].answer(200, model());
    expect(hist.replaceState).toHaveBeenCalledTimes(1);
  });

  it('draws the page on a browser with no history to write, or one that refuses', () => {
    open(model(), { home: 'pass.1' });
    expect(text('title')).toBe('Kitchen');
    open(model(), { home: 'pass.1', win: { history: { replaceState: () => { throw new Error('no'); } } } });
    expect(text('title')).toBe('Kitchen');
  });
});

describe('the basic face: which browser stays', () => {
  it('sends a browser that can run the boards to its board', () => {
    open(model(), { modern: true, base: '/in' });
    expect(location.replace).toHaveBeenCalledWith('panel');
    expect(text('title')).toBe('');
  });

  it('stays in a current browser when asked to (keep=1), for looking at it', () => {
    open(model(), { modern: true, search: '?keep=1' });
    expect(location.replace).not.toHaveBeenCalled();
    expect(text('title')).toBe('Kitchen');
  });

  it('sends a browser too old even for this to the page that says so', () => {
    open(model(), { win: { XMLHttpRequest: undefined } });
    expect(location.replace).toHaveBeenCalledWith('pages/unsupported.html');
    expect(text('title')).toBe('');
    expect(requests).toEqual([]);
  });
});
