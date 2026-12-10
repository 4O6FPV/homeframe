/**
 * The first-run page of a screen from an image (agent/hadash_agent/setup.html),
 * run here as the kiosk runs it: the page's own script against a fake of the
 * agent's /state and /choose.
 *
 * What a person standing at a new screen must be able to do from the first
 * moment: see that it is looking, and type the address instead. A screen on
 * another network than the server never finds it by itself, and used to show
 * nothing but "Looking…" for a minute.
 */

import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const PAGE = readFileSync(resolve(import.meta.dirname, '../../../agent/hadash_agent/setup.html'), 'utf8');
const parsed = new DOMParser().parseFromString(PAGE, 'text/html');
const SCRIPT = parsed.querySelector('script').textContent;

let state;
let posts;
let keydown;

const $ = (id) => document.getElementById(id);
const visible = () => ['waiting', 'wifi', 'searching', 'choose', 'code'].filter((id) => !$(id).hidden);
const press = (label) => [...$('addrKeys').querySelectorAll('button')].find((b) => b.textContent === label).click();
const settle = async () => { for (let i = 0; i < 8; i += 1) await Promise.resolve(); };
const poll = async () => { await vi.advanceTimersByTimeAsync(2000); await settle(); };

beforeEach(async () => {
  vi.useFakeTimers();
  state = { stage: 'searching', servers: [], searches: 0, nothing_after_s: 10 };
  posts = [];
  vi.stubGlobal('fetch', vi.fn(async (path, init = {}) => {
    if (init.method === 'POST') {
      posts.push([path, JSON.parse(init.body), init.headers['X-Setup-Token']]);
      return { ok: true, json: async () => ({ ok: true }) };
    }
    return { ok: true, json: async () => structuredClone(state) };
  }));
  // The page listens on the document for a real keyboard: one listener per load.
  const add = document.addEventListener.bind(document);
  vi.spyOn(document, 'addEventListener').mockImplementation((type, handler, options) => {
    if (type === 'keydown') keydown = handler;
    else add(type, handler, options);
  });
  document.body.innerHTML = parsed.body.innerHTML;
  window.location.hash = '#tok';
  new Function(SCRIPT)();
  await vi.advanceTimersByTimeAsync(0);
  await settle();
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('the first-run page while it looks for the server', () => {
  it('shows progress and offers the address box from the first moment', () => {
    expect(visible()).toEqual(['searching']);
    expect($('searching').querySelector('[role="progressbar"]')).not.toBeNull();
    expect($('looking').textContent).toBe('Looking… this can take a few seconds.');
    expect($('typeIt').textContent).toBe('Type the address instead');
  });

  it('says so plainly after about ten seconds with nothing found, not after a minute', async () => {
    state.searches = 1;
    await poll();
    expect($('looking').textContent).toMatch(/^Looking…/);
    for (let i = 0; i < 5; i += 1) await poll();
    expect($('looking').textContent).toBe(
      'Nothing found yet. If your Homeframe is on another part of your network, type its address, '
      + 'like 192.0.2.20:8080. This screen keeps looking.',
    );
    expect(visible()).toEqual(['searching']);
    expect($('typeIt').hidden).toBe(false);
  });

  it('does not say "nothing found" before a search has finished', async () => {
    for (let i = 0; i < 8; i += 1) await poll();
    expect($('looking').textContent).toMatch(/^Looking…/);
  });

  it('opens the address box at once, and sends what is typed on its own keys', async () => {
    $('typeIt').click();
    expect(visible()).toEqual(['choose']);
    expect($('chooseTitle').textContent).toBe("Type your Homeframe's address");
    expect($('none').hidden).toBe(false);
    expect($('none').textContent).toContain('192.0.2.20:8080');
    expect($('still').hidden).toBe(false);
    for (const key of ['1', '9', '2', '.', '0', '.', '2', '.', '2', '0', ':', '8', '0', '8', '0']) press(key);
    expect($('addr').textContent).toBe('192.0.2.20:8080');
    // The next poll does not throw the typing away.
    await poll();
    expect(visible()).toEqual(['choose']);
    expect($('addr').textContent).toBe('192.0.2.20:8080');
    press('Connect');
    await settle();
    expect(posts).toEqual([['/choose', { url: '192.0.2.20:8080' }, 'tok']]);
  });

  it('takes a real keyboard too', async () => {
    $('typeIt').click();
    for (const key of ['h', 'f', 'x', 'Backspace', '.', 'l', 'a', 'n', 'Shift', '!']) keydown(new KeyboardEvent('keydown', { key }));
    expect($('addr').textContent).toBe('hf.lan');
    keydown(new KeyboardEvent('keydown', { key: 'Enter' }));
    await settle();
    expect(posts).toEqual([['/choose', { url: 'hf.lan' }, 'tok']]);
  });

  it('lets the search win behind the address box when it finds the server', async () => {
    $('typeIt').click();
    state = { ...state, stage: 'code', code: 'ACD-3FG', setup_key: 'ABCD-EFGH', server_name: 'hub' };
    await poll();
    expect(visible()).toEqual(['code']);
    expect($('codeText').textContent).toBe('ACD-3FG');
  });

  it('goes back to looking', () => {
    $('typeIt').click();
    $('backToLooking').click();
    expect(visible()).toEqual(['searching']);
  });

  it('keeps Back among the keys, where it costs no line of the page (#254)', () => {
    // Below the keys it ran off the bottom of a 1280x800 screen.
    const back = () => $('backToLooking');
    expect(back().parentElement.id).toBe('addrKeys');
    expect(back().textContent).toBe('Back');
    expect(back().hidden).toBe(true);
    $('typeIt').click();
    expect(back().hidden).toBe(false);
    // The last row: Delete, Clear, Back, Connect.
    expect([...$('addrKeys').querySelectorAll('button.wide')].map((b) => b.textContent)).toEqual(['Delete', 'Clear', 'Back', 'Connect']);
    // The same key, not a new one, while the person types: a key replaced under a finger loses the tap.
    const key = back();
    press('h');
    expect(back()).toBe(key);
    expect(document.querySelectorAll('#backToLooking').length).toBe(1);
    key.click();
    expect(back().hidden).toBe(true);
  });

  it('bounds the text by the height of the screen as well as its width (#254)', () => {
    // 1280x800, 1280x720, 1024x600: wide enough for the largest text, not tall enough for the page at that size.
    const css = parsed.querySelector('style').textContent;
    expect(css).toMatch(/@media \(min-height: 521px\) \{ html, body \{ font-size: clamp\(16px, min\(2\.2vw, 3vh\), 26px\); \} \}/);
    // The small panel's own rules start where that one stops.
    expect(css).toContain('@media (max-height: 520px)');
  });

  it('says when a typed address did not answer, and keeps the box', async () => {
    $('typeIt').click();
    state = { ...state, stage: 'choose', error: 'Homeframe did not answer at http://192.0.2.9.' };
    await poll();
    expect(visible()).toEqual(['choose']);
    expect($('err').textContent).toBe('Homeframe did not answer at http://192.0.2.9.');
    expect($('backToLooking').hidden).toBe(true);
  });

  it('still asks which one when several are found', async () => {
    state = {
      ...state,
      stage: 'choose',
      servers: [
        { name: 'Homeframe on hub', url: 'http://192.0.2.20:8080' },
        { name: '<img src=x onerror=alert(1)>', url: 'http://192.0.2.30:8080' },
      ],
    };
    await poll();
    expect(visible()).toEqual(['choose']);
    expect($('chooseTitle').textContent).toBe('Which Homeframe is yours?');
    const offered = [...$('servers').querySelectorAll('button')];
    expect(offered.map((b) => b.textContent)).toEqual([
      'Homeframe on hub (192.0.2.20:8080)',
      '<img src=x onerror=alert(1)> (192.0.2.30:8080)',
    ]);
    expect($('servers').querySelector('img')).toBeNull();
    expect($('none').hidden).toBe(true);
    offered[0].click();
    await settle();
    expect(posts).toEqual([['/choose', { url: 'http://192.0.2.20:8080' }, 'tok']]);
  });
});

describe('a screen that cannot reach its server (#252)', () => {
  it('says it is starting before the agent has said anything', () => {
    document.body.innerHTML = parsed.body.innerHTML;
    expect(visible()).toEqual(['waiting']);
    expect($('waitText').textContent).toBe('Starting…');
  });

  it('says where it is connecting', async () => {
    state = { stage: 'connecting', server: '192.0.2.10:8080', fixed: true };
    await poll();
    expect(visible()).toEqual(['waiting']);
    expect($('waitTitle').textContent).toBe('Set up this screen');
    expect($('waitText').textContent).toBe('Connecting to Homeframe at 192.0.2.10:8080…');
  });

  it('says in plain words that the server cannot be reached, and what it is doing', async () => {
    state = { stage: 'unreachable', server: '192.0.2.10:8080', fixed: true };
    await poll();
    expect(visible()).toEqual(['waiting']);
    expect($('waitTitle').textContent).toBe("Can't reach Homeframe at 192.0.2.10:8080");
    expect($('waitText').textContent).toBe("Check this screen's network.");
    expect($('waitMore').textContent).toBe('This screen keeps trying, and shows its code as soon as Homeframe answers.');
    state = { ...state, no_network: true };
    await poll();
    expect($('waitText').textContent).toBe('This screen is not connected to a network. Check its Wi-Fi, or plug in a network cable.');
  });

  it('says when the server answered without a code', async () => {
    state = { stage: 'refused', server: '192.0.2.10:8080', fixed: true };
    await poll();
    expect($('waitText').textContent).toBe('Homeframe at 192.0.2.10:8080 answered, but did not give this screen a code.');
  });

  it('shows the code alone on a screen installed for one server', async () => {
    state = { stage: 'code', code: 'K7P-4QX', setup_key: '', server_name: '192.0.2.10:8080', fixed: true };
    await poll();
    expect(visible()).toEqual(['code']);
    expect($('codeText').textContent).toBe('K7P-4QX');
    for (const id of ['setupLabel', 'setupText', 'keyNote', 'notThis', 'lost']) expect($(id).hidden).toBe(true);
    expect($('how').textContent).toContain('Choose Adopt and type the code shown here.');
    expect($('at').textContent).toBe('Homeframe at 192.0.2.10:8080');
  });

  it('keeps the code and the setup key up, and says so, when the server stops answering', async () => {
    state = { stage: 'code', code: 'ACD-3FG', setup_key: 'ABCD-EFGH', server_name: 'hub', server: '192.0.2.7:8080', unreachable: true };
    await poll();
    expect(visible()).toEqual(['code']);
    expect($('setupText').textContent).toBe('ABCD-EFGH');
    expect($('setupText').hidden).toBe(false);
    expect($('notThis').hidden).toBe(false);
    expect($('keyNote').hidden).toBe(true);
    expect($('lost').hidden).toBe(false);
    expect($('lost').textContent).toBe("Can't reach Homeframe at 192.0.2.7:8080 right now. Check this screen's network. This screen keeps trying.");
    state = { ...state, unreachable: false };
    await poll();
    expect($('lost').hidden).toBe(true);
    expect($('keyNote').hidden).toBe(false);
  });
});
