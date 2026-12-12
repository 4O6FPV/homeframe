/**
 * Puts the demo's server (server.js) under the real app, before the app runs:
 * imported first by demo/app.js and demo/admin.js, so by the time the runtime
 * or the admin asks for anything, `fetch`, `WebSocket` and `XMLHttpRequest`
 * answer from the visitor's own browser, and the pictures the app asks the
 * server for come from the demo's folder. Nothing goes to any network: a
 * request that is not the demo's own (a page or asset of this site) is refused.
 *
 * The app is told where it is served (`<meta name="hf-base">`), the way Home
 * Assistant's ingress tells it (backend auth/ingress.py), so every server path
 * it builds is under the demo's folder and lands here.
 */

import capture from '../fixtures/capture.json';
import { DEVICES, createServer } from './server.js';
import { pictureFor } from './pictures.js';

/** The demo's folder (`/homeframe/demo`), from where this script was served. */
function demoRoot() {
  const here = new URL(import.meta.url);
  return here.pathname.replace(/\/assets\/[^/]*$/, '').replace(/\/$/, '');
}

const root = demoRoot();
const params = new URLSearchParams(window.location.search);
const device = DEVICES[params.get('as')] ? params.get('as')
  : window.innerWidth < 600 ? 'phone' : 'wall';

const meta = document.createElement('meta');
meta.name = 'hf-base';
meta.content = root;
document.head.prepend(meta);
// Signed in already: the demo's admin (the admin page) or a family member's
// screen (a board). A kiosk's caches are its own: start clean each load.
try {
  for (const key of Object.keys(localStorage)) if (key.startsWith('hadash.cache.')) localStorage.removeItem(key);
} catch {
  // Storage refused: nothing cached to clear.
}

const server = createServer({ capture, base: root, device, textSize: params.get('text'), fresh: ['welcome', 'ha', 'have'].includes(params.get('step')),
  newRooms: params.has('step'),
  night: params.get('phase') === 'night',
  awake: ['day', 'evening'].includes(params.get('phase')) ? params.get('phase') : null });
const ours = (url) => url.origin === window.location.origin
  && (url.pathname.startsWith(`${root}/api/`) || url.pathname.startsWith('/api/'));

/* --- fetch ---------------------------------------------------------------- */
const realFetch = window.fetch.bind(window);
window.fetch = async (input, given) => {
  const init = given ?? {};
  const request = input instanceof Request ? input : null;
  const url = new URL(request ? request.url : String(input), window.location.href);
  const method = (init.method ?? request?.method ?? 'GET').toUpperCase();
  if (url.origin !== window.location.origin) {
    // No real network: the demo never leaves the visitor's browser.
    if (/^(https?:)$/.test(url.protocol)) throw new TypeError('The demo makes no network requests');
    return realFetch(input, init);
  }
  if (ours(url)) {
    if (method === 'GET' && /\/api\/(wallpapers|tv-hub)\/img\/|\/api\/media\/cover$/.test(url.pathname)) {
      const picture = pictureFor(url, root);
      if (picture) return realFetch(picture);
    }
    let body = init.body ?? null;
    if (body === null && request && !['GET', 'HEAD'].includes(method)) body = await request.clone().text();
    const text = typeof body === 'string' ? body : body ? await new Response(body).text() : '';
    const answer = await server.request(method, url, text);
    await new Promise((resolve) => setTimeout(resolve, 25));
    if (init.signal?.aborted || request?.signal?.aborted) throw new DOMException('Aborted', 'AbortError');
    return new Response(answer.status === 204 ? null : JSON.stringify(answer.body ?? {}), {
      status: answer.status,
      headers: { 'content-type': 'application/json' },
    });
  }
  // A page of the board itself (the socket's sign-in probe), or the demo's assets.
  if (url.pathname.startsWith(`${root}/dashboards/`) || url.pathname === `${root}/panel`) {
    return new Response('<!doctype html><title>Homeframe demo</title>', { status: 200, headers: { 'content-type': 'text/html' } });
  }
  return realFetch(input, init);
};

/* --- XMLHttpRequest (only the admin's uploads use it) ----------------------- */
const RealXHR = window.XMLHttpRequest;
class DemoXHR extends RealXHR {
  open(method, url, ...rest) {
    this._demo = { method: String(method).toUpperCase(), url: new URL(String(url), window.location.href) };
    if (this._demo.url.origin !== window.location.origin) {
      // No real network, as for fetch: refused before it starts.
      throw new DOMException('The demo makes no network requests', 'NetworkError');
    }
    if (!ours(this._demo.url)) this._demo = null;
    return this._demo ? super.open(method, 'data:application/json,{}', ...rest) : super.open(method, url, ...rest);
  }

  send(body) {
    if (!this._demo) return super.send(body);
    const { method, url } = this._demo;
    server.request(method, url, typeof body === 'string' ? body : '').then((answer) => {
      const text = JSON.stringify(answer.body ?? {});
      Object.defineProperty(this, 'readyState', { value: 4, configurable: true });
      Object.defineProperty(this, 'status', { value: answer.status, configurable: true });
      Object.defineProperty(this, 'responseText', { value: text, configurable: true });
      Object.defineProperty(this, 'response', { value: text, configurable: true });
      this.dispatchEvent(new Event('readystatechange'));
      this.dispatchEvent(new ProgressEvent('load'));
      this.dispatchEvent(new ProgressEvent('loadend'));
    });
    return undefined;
  }
}
window.XMLHttpRequest = DemoXHR;

/* --- WebSocket ------------------------------------------------------------- */
const RealWebSocket = window.WebSocket;
class DemoSocket extends EventTarget {
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSING = 2;
  static CLOSED = 3;

  constructor(address) {
    super();
    this.url = String(address);
    this.readyState = 0;
    this.protocol = '';
    this.extensions = '';
    this.binaryType = 'blob';
    this.bufferedAmount = 0;
    this.onopen = null;
    this.onmessage = null;
    this.onclose = null;
    this.onerror = null;
    const url = new URL(this.url.replace(/^ws/, 'http'));
    const peer = {
      receive: (message) => {
        if (this.readyState !== 1) return;
        this._fire(new MessageEvent('message', { data: JSON.stringify(message) }));
      },
    };
    setTimeout(() => {
      this._session = server.socket(url, peer);
      if (!this._session) {
        this.readyState = 3;
        this._fire(new Event('error'));
        this._fire(new CloseEvent('close', { code: 1006 }));
        return;
      }
      this.readyState = 1;
      this._fire(new Event('open'));
    }, 30);
  }

  _fire(event) {
    const handler = this[`on${event.type}`];
    if (typeof handler === 'function') handler.call(this, event);
    this.dispatchEvent(event);
  }

  send(data) {
    if (this.readyState !== 1) throw new DOMException('The socket is not open', 'InvalidStateError');
    this._session?.send(typeof data === 'string' ? data : '');
  }

  close(code = 1000) {
    if (this.readyState >= 2) return;
    this.readyState = 3;
    this._session?.close();
    setTimeout(() => this._fire(new CloseEvent('close', { code, wasClean: true })), 0);
  }
}
for (const name of ['CONNECTING', 'OPEN', 'CLOSING', 'CLOSED']) DemoSocket.prototype[name] = DemoSocket[name];
window.WebSocket = DemoSocket;
window.__realWebSocket = RealWebSocket;

/* --- pictures ---------------------------------------------------------------
 * An <img>, a CSS background or a <source> pointed at the server (or at any
 * other site) gets the demo's own picture instead. */
function rewrite(value) {
  if (typeof value !== 'string' || !value || value.startsWith('data:') || value.startsWith('blob:')) return value;
  let url;
  try {
    url = new URL(value, window.location.href);
  } catch {
    return value;
  }
  if (ours(url)) return pictureFor(url, root);
  if (url.origin !== window.location.origin && /^https?:$/.test(url.protocol)) return pictureFor(new URL(`${root}/api/media/cover?url=${encodeURIComponent(value)}`, window.location.href), root);
  return value;
}

function wrapSetter(proto, property, map) {
  const own = Object.getOwnPropertyDescriptor(proto, property);
  if (!own?.set) return;
  Object.defineProperty(proto, property, {
    ...own,
    set(value) {
      own.set.call(this, map(value));
    },
  });
}

wrapSetter(HTMLImageElement.prototype, 'src', rewrite);
wrapSetter(HTMLSourceElement.prototype, 'src', rewrite);
wrapSetter(HTMLImageElement.prototype, 'srcset', () => '');
const cssUrls = (value) => (typeof value === 'string'
  ? value.replace(/url\((['"]?)([^'")]+)\1\)/g, (all, quote, inner) => `url("${rewrite(inner)}")`)
  : value);
/* The prototype that owns a style property: CSSStyleDeclaration in older
 * engines, CSSStyleProperties (its subclass) in newer ones. Wrapping the
 * wrong one left `style.backgroundImage = url(server)` going to the network. */
function styleOwner(property) {
  for (let proto = Object.getPrototypeOf(document.createElement('i').style); proto; proto = Object.getPrototypeOf(proto)) {
    if (Object.getOwnPropertyDescriptor(proto, property)) return proto;
  }
  return CSSStyleDeclaration.prototype;
}
for (const property of ['backgroundImage', 'background', 'cssText']) wrapSetter(styleOwner(property), property, cssUrls);
/* Chromium keeps the style properties off every prototype (named properties),
 * so `style.backgroundImage = url(server)` passes the setters above. A style
 * attribute naming the server is put right before the next style recalc, so
 * nothing is fetched: a mutation is answered in a microtask, before any frame. */
const fixStyles = (records) => {
  for (const record of records) {
    const node = record.target;
    const value = node.getAttribute?.('style');
    if (value && value.includes('/api/') && value.includes('url(')) {
      const fixed = cssUrls(value);
      if (fixed !== value) realSetAttribute.call(node, 'style', fixed);
    }
  }
};
new MutationObserver(fixStyles).observe(document.documentElement, { subtree: true, attributes: true, attributeFilter: ['style'] });
const realSetProperty = CSSStyleDeclaration.prototype.setProperty;
CSSStyleDeclaration.prototype.setProperty = function setProperty(name, value, priority) {
  return realSetProperty.call(this, name, /^background|^--/.test(name) ? cssUrls(value) : value, priority);
};
const realSetAttribute = Element.prototype.setAttribute;
Element.prototype.setAttribute = function setAttribute(name, value) {
  const lower = String(name).toLowerCase();
  if ((this instanceof HTMLImageElement || this instanceof HTMLSourceElement) && lower === 'src') return realSetAttribute.call(this, name, rewrite(value));
  if (this instanceof HTMLImageElement && lower === 'srcset') return realSetAttribute.call(this, name, '');
  if (this instanceof HTMLMediaElement && lower === 'src') return realSetAttribute.call(this, name, noMedia(value));
  if (lower === 'style') return realSetAttribute.call(this, name, cssUrls(String(value)));
  return realSetAttribute.call(this, name, value);
};

/* Media elements (a camera's stream, a clip): nothing to play in the demo. */
const noMedia = (value) => {
  try {
    const url = new URL(String(value), window.location.href);
    return ours(url) || url.origin !== window.location.origin ? '' : value;
  } catch {
    return '';
  }
};
wrapSetter(HTMLMediaElement.prototype, 'src', noMedia);
HTMLMediaElement.prototype.play = function play() {
  return Promise.resolve();
};

/* No sound at all: the chime, the alarms and the intercom stay silent. */
if (window.AudioContext) {
  window.AudioContext = class SilentAudio extends window.AudioContext {
    constructor(...args) {
      super(...args);
      this.suspend().catch(() => {});
    }

    resume() {
      return Promise.resolve();
    }
  };
}

if (navigator.sendBeacon) navigator.sendBeacon = () => true;

/** For the landing page and the recordings: the demo's own server. */
window.__demo = server;
window.__demoRoot = root;
