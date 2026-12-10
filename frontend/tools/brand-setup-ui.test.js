/**
 * The mini PC's first-run setup screens (image/brand/setup-ui): the parts with
 * logic. They are classic scripts with no build step, each hanging its part on
 * `hfSetupUI`, so loading them here is loading what the kiosk loads.
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { beforeAll, describe, expect, it } from 'vitest';

const UI = resolve(import.meta.dirname, '../../image/brand/setup-ui');
const strings = JSON.parse(readFileSync(resolve(UI, 'strings.en.json'), 'utf8'));
const arabic = JSON.parse(readFileSync(resolve(UI, 'strings.ar.json'), 'utf8'));
let i18n, keyboard, flow, mock;

beforeAll(async () => {
  await import('../../image/brand/setup-ui/js/i18n.js');
  await import('../../image/brand/setup-ui/js/keyboard.js');
  await import('../../image/brand/setup-ui/js/flow.js');
  await import('../../image/brand/setup-ui/mock.js');
  ({ i18n, keyboard, flow, mock } = globalThis.hfSetupUI);
});

const server = (change = {}) => ({
  phase: 'setup',
  network: { cable: false, wifi: { available: true, scanning: false, networks: [], connecting: null, connected: null, error: null } },
  disks: [{ id: 'a', name: 'Example SSD', size_bytes: 256e9, holds: ['windows'] }],
  ...change,
});
const withWifi = (wifi, cable = false) => server({
  network: { cable, wifi: { available: true, scanning: false, networks: [], connecting: null, connected: null, error: null, ...wifi } },
});
const at = (step, more = {}) => ({ ...flow.initialUi(), step, ...more });

describe('t()', () => {
  it('fills slots, and leaves one it has no value for', () => {
    const t = i18n.createTranslator('en', strings, strings);
    expect(t('password.title', { name: 'Example Home' })).toBe('Password for Example Home');
    expect(t('password.title')).toBe('Password for {name}');
  });

  it('chooses the plural by count', () => {
    const t = i18n.createTranslator('en', strings, strings);
    expect(t('done.countdown', { count: 1 })).toBe('This screen restarts in 1 second.');
    expect(t('done.countdown', { count: 7 })).toBe('This screen restarts in 7 seconds.');
  });

  it('falls back to English, then to the key', () => {
    const t = i18n.createTranslator('de', { 'common.back': 'Zurück' }, strings);
    expect(t('common.back')).toBe('Zurück');
    expect(t('common.continue')).toBe('Continue');
    expect(t('no.such.key')).toBe('no.such.key');
    expect(t.has('no.such.key')).toBe(false);
  });

  it('knows which way a language reads', () => {
    expect(i18n.dirFor('ar-EG')).toBe('rtl');
    expect(i18n.dirFor('he')).toBe('rtl');
    expect(i18n.dirFor('en-US')).toBe('ltr');
    expect(i18n.createTranslator('xx', { _dir: 'rtl' }, strings).dir).toBe('rtl');
  });

  it('loads English for a language with no catalog', async () => {
    const get = (path) => (path === 'strings.en.json' ? Promise.resolve(strings) : Promise.reject(new Error('404')));
    const t = await i18n.load('fr-CA', get);
    expect(t.lang).toBe('en');
    expect(t('welcome.start')).toBe('Get started');
  });

  it('Arabic has every sentence, with its slots, and reads right to left', async () => {
    const slots = (text) => (text.match(/\{\w+\}/g) || []).sort();
    expect(Object.keys(arabic).sort()).toEqual(Object.keys(strings).sort());
    for (const [key, value] of Object.entries(strings)) {
      if (key === '_name') continue;
      if (typeof value === 'object') {
        // Arabic counts in six ways; each says the number its English does.
        expect(Object.keys(arabic[key]).sort()).toEqual(['few', 'many', 'one', 'other', 'two', 'zero']);
        expect(slots(arabic[key].other)).toEqual(slots(value.other));
      } else {
        expect(slots(arabic[key]), key).toEqual(slots(value));
        if (!/^[\d{}%\w]*$/.test(value)) expect(arabic[key], key).toMatch(/[\u0600-\u06FF]/);
      }
    }
    const get = (path) => Promise.resolve(path === 'strings.ar.json' ? arabic : strings);
    const t = await i18n.load('ar', get);
    expect([t.lang, t.dir]).toEqual(['ar', 'rtl']);
    expect(t('password.title', { name: 'Example Home' })).toContain('Example Home');
    expect(t('done.countdown', { count: 2 })).toBe(arabic['done.countdown'].two);
    expect(t('done.countdown', { count: 5 })).toContain('5');
  });

  it('has every string the screens ask for', () => {
    const source = ['app.js', 'keyboard.js'].map((f) => readFileSync(resolve(UI, 'js', f), 'utf8')).join('\n');
    const asked = [...source.matchAll(/\bt\(\s*'([a-z_.0-9]+)'/g)].map((m) => m[1]);
    expect(asked.length).toBeGreaterThan(40);
    // A key ending in a dot is a prefix, finished by a code (checked below).
    expect(asked.filter((key) => !key.endsWith('.') && !(key in strings))).toEqual([]);
    // Keys built from a code the computer sends.
    for (const code of ['windows', 'macos', 'linux', 'files', 'empty', 'unknown']) {
      expect(strings).toHaveProperty([`disk.holds.${code}`]);
      expect(strings).toHaveProperty([`confirm.lost.${code}`]);
    }
    for (const why of ['usb', 'medium', 'mounted', 'removable', 'raid_lvm', 'unreadable', 'small', 'other']) expect(strings).toHaveProperty([`disk.why.${why}`]);
    for (const step of ['erase', 'copy', 'settings', 'finish', 'other']) expect(strings).toHaveProperty([`install.step.${step}`]);
    for (const level of [0, 1, 2, 3, 4]) expect(strings).toHaveProperty([`wifi.signal.${level}`]);
  });
});

describe('the keyboard', () => {
  const type = (keys, value = '') => {
    let state = keyboard.initialState();
    let caret = value.length;
    for (const key of keys) {
      const result = keyboard.press(state, key);
      state = result.state;
      ({ value, caret } = keyboard.edit(value, caret, caret, result.action, 0));
    }
    return { value, state };
  };

  it('types letters, a space and numbers', () => {
    expect(type(['h', 'i', 'space', 'numbers', '4', '2']).value).toBe('hi 42');
  });

  it('shift is for one letter; twice locks it; a third tap lets go', () => {
    expect(type(['shift', 'a', 'b']).value).toBe('Ab');
    expect(type(['shift', 'shift', 'a', 'b']).value).toBe('AB');
    expect(type(['shift', 'shift', 'shift', 'a']).value).toBe('a');
    expect(type(['shift', 'shift']).state.shift).toBe('lock');
  });

  it('changing layers drops shift and comes back to letters', () => {
    const { value, state } = type(['shift', 'numbers', '1', 'symbols', '#', 'letters', 'a']);
    expect(value).toBe('1#a');
    expect(state).toEqual({ layer: 'letters', shift: 'off' });
  });

  it('can type every printable ASCII character', () => {
    const can = new Set([' ']);
    for (const rows of Object.values(keyboard.LAYERS)) {
      for (const key of rows.flat()) {
        if (key.length === 1) { can.add(key); can.add(key.toUpperCase()); }
      }
    }
    const missing = [];
    for (let code = 32; code < 127; code += 1) if (!can.has(String.fromCharCode(code))) missing.push(String.fromCharCode(code));
    expect(missing).toEqual([]);
  });

  it('no row is wider than ten keys, so a key is 48px on a 480px panel', () => {
    for (const rows of Object.values(keyboard.LAYERS)) {
      expect(rows).toHaveLength(4);
      for (const row of rows) expect(row.length).toBeLessThanOrEqual(10);
    }
  });

  it('edits at the caret and over a selection', () => {
    expect(keyboard.edit('abcd', 2, 2, { type: 'insert', text: 'X' }, 0)).toEqual({ value: 'abXcd', caret: 3 });
    expect(keyboard.edit('abcd', 1, 3, { type: 'insert', text: 'X' }, 0)).toEqual({ value: 'aXd', caret: 2 });
    expect(keyboard.edit('abcd', 2, 2, { type: 'backspace' }, 0)).toEqual({ value: 'acd', caret: 1 });
    expect(keyboard.edit('abcd', 1, 3, { type: 'backspace' }, 0)).toEqual({ value: 'ad', caret: 1 });
    expect(keyboard.edit('abcd', 0, 0, { type: 'backspace' }, 0)).toEqual({ value: 'abcd', caret: 0 });
    expect(keyboard.edit('a😀', 3, 3, { type: 'backspace' }, 0)).toEqual({ value: 'a', caret: 1 });
  });

  it('stops at the longest text allowed', () => {
    expect(keyboard.edit('abc', 3, 3, { type: 'insert', text: 'd' }, 3)).toEqual({ value: 'abc', caret: 3 });
    expect(keyboard.edit('abc', 0, 3, { type: 'insert', text: 'd' }, 3)).toEqual({ value: 'd', caret: 1 });
  });

  it('types into a real field, at the caret, and a physical keyboard still works', () => {
    document.body.innerHTML = '<input id="f"><div id="k"></div>';
    const input = document.getElementById('f');
    const box = document.getElementById('k');
    const seen = [];
    const handle = keyboard.mount(box, input, { max: 5, onChange: (v) => seen.push(v) });
    const tap = (key) => [...box.querySelectorAll('[data-key]')].find((b) => b.dataset.key === key).click();
    tap('h'); tap('shift'); tap('i');
    expect(input.value).toBe('hI');
    input.setSelectionRange(0, 0);
    tap('o');
    expect(input.value).toBe('ohI');
    tap('backspace');
    expect(input.value).toBe('hI');
    tap('numbers');
    expect(box.dataset.layer).toBe('numbers');
    tap('1'); tap('2'); tap('3'); tap('4');
    expect(input.value).toHaveLength(5);
    expect(seen.at(-1)).toBe(input.value);
    // Every key is a real button with a name or a face.
    for (const b of box.querySelectorAll('[data-key]')) {
      expect(b.tagName).toBe('BUTTON');
      expect(b.getAttribute('aria-label') || b.textContent).not.toBe('');
    }
    handle.destroy();
    expect(box.children).toHaveLength(0);
  });
});

describe('which screen', () => {
  const screen = (ui, s) => flow.viewModel(ui, s).screen;

  it('waits for the computer, then welcomes', () => {
    expect(screen(flow.initialUi(), null)).toBe('loading');
    expect(screen(flow.initialUi(), server())).toBe('welcome');
  });

  const LOCALE = {
    language: 'en', languages: [{ id: 'en', name: 'English' }, { id: 'ar', name: 'العربية' }],
    keyboard: 'de', keyboards: [{ id: 'us', name: 'English (US)' }, { id: 'de', name: 'Deutsch' }],
  };

  it('the first screen says the language and the keyboard, and each opens its list', () => {
    const s = server({ locale: LOCALE });
    expect(flow.viewModel(at('welcome'), s)).toEqual({ screen: 'welcome', language: 'English', keyboard: 'Deutsch' });
    let ui = flow.reduce(at('welcome'), { type: 'choose-language' }, s);
    expect(flow.viewModel(ui, s)).toEqual({ screen: 'language', choices: LOCALE.languages, selected: 'en' });
    expect(flow.reduce(ui, { type: 'back' }, s).step).toBe('welcome');
    ui = flow.reduce(at('welcome'), { type: 'choose-keyboard' }, s);
    expect(flow.viewModel(ui, s)).toEqual({ screen: 'keyboard-layout', choices: LOCALE.keyboards, selected: 'de' });
    expect(flow.reduce(ui, { type: 'locale-done' }, s).step).toBe('welcome');
    // Chosen elsewhere in the flow, "done" moves nothing.
    expect(flow.reduce(at('disk'), { type: 'locale-done' }, s).step).toBe('disk');
    expect(['language', 'keyboard-layout'].map(flow.stepNumber)).toEqual([null, null]);
  });

  it('a list of one, or none, is no choice: nothing is offered', () => {
    const one = server({ locale: { ...LOCALE, languages: [LOCALE.languages[0]], keyboards: [] } });
    expect(flow.viewModel(at('welcome'), one)).toEqual({ screen: 'welcome', language: null, keyboard: null });
    expect(screen(at('language'), one)).toBe('welcome');
    expect(screen(at('keyboard'), one)).toBe('welcome');
    // A computer that says nothing about it (an older setup program).
    expect(flow.viewModel(at('welcome'), server())).toEqual({ screen: 'welcome', language: null, keyboard: null });
    // A choice the lists do not hold is not shown as chosen.
    const odd = server({ locale: { ...LOCALE, keyboard: 'xx' } });
    expect(flow.viewModel(at('welcome'), odd).keyboard).toBeNull();
  });

  it('the network step follows what is plugged in', () => {
    const ui = at('network');
    expect(screen(ui, withWifi({}, true))).toBe('cable');
    expect(screen(ui, withWifi({ available: false }))).toBe('no-network');
    expect(screen(ui, withWifi({}))).toBe('wifi-list');
    expect(screen(ui, withWifi({ connected: 'Example Home' }))).toBe('wifi-connected');
    expect(screen(ui, withWifi({ connecting: 'Example Home' }))).toBe('wifi-connecting');
  });

  it('a network with a lock asks for its password; an open one does not', () => {
    let ui = flow.reduce(at('network'), { type: 'pick-network', ssid: 'Example Home', secure: true });
    expect(flow.viewModel(ui, withWifi({}))).toMatchObject({ screen: 'wifi-password', ssid: 'Example Home', error: null, hidden: false });
    ui = flow.reduce(at('network'), { type: 'pick-network', ssid: 'Example Guest', secure: false });
    expect(screen(ui, withWifi({}))).toBe('wifi-list');
  });

  it('a wrong password comes back to the password screen, saying so', () => {
    const ui = flow.reduce(at('network'), { type: 'pick-network', ssid: 'Example Home', secure: true });
    const wrong = withWifi({ error: { ssid: 'Example Home', reason: 'wrong_password' } });
    expect(flow.viewModel(ui, wrong)).toMatchObject({ screen: 'wifi-password', error: 'wrong_password' });
    // Another network's failure is not this one's.
    expect(flow.viewModel(ui, withWifi({ error: { ssid: 'Other', reason: 'failed' } })).error).toBeNull();
    // With no password screen open, a failure shows on the list.
    expect(flow.viewModel(at('network'), wrong)).toMatchObject({ screen: 'wifi-list', error: { ssid: 'Example Home' } });
  });

  it('once connected, the password screen steps aside', () => {
    const ui = flow.reduce(at('network'), { type: 'pick-network', ssid: 'Example Home', secure: true });
    const after = flow.sync(ui, withWifi({ connected: 'Example Home' }));
    expect(after.net.mode).toBeNull();
    expect(flow.sync(ui, withWifi({ connected: 'Somewhere Else' }))).toBe(ui);
  });

  it('a network that is not listed: its name, then its password, and back again', () => {
    let ui = flow.reduce(at('network'), { type: 'other-network' });
    expect(screen(ui, withWifi({}))).toBe('wifi-name');
    ui = flow.reduce(ui, { type: 'name-network', ssid: 'Example Hidden' });
    expect(flow.viewModel(ui, withWifi({}))).toMatchObject({ screen: 'wifi-password', ssid: 'Example Hidden', hidden: true });
    ui = flow.reduce(ui, { type: 'back' });
    expect(screen(ui, withWifi({}))).toBe('wifi-name');
    ui = flow.reduce(ui, { type: 'back' });
    expect(screen(ui, withWifi({}))).toBe('wifi-list');
    expect(flow.reduce(ui, { type: 'back' }).step).toBe('welcome');
  });

  it('connected, but wanting another network, shows the list again', () => {
    const ui = flow.reduce(at('network'), { type: 'choose-network' });
    expect(flow.viewModel(ui, withWifi({ connected: 'Example Home' }))).toMatchObject({ screen: 'wifi-list', connected: 'Example Home' });
  });

  it('lists each network once, strongest first, steady under small changes', () => {
    const list = flow.sortNetworks([
      { ssid: 'B', signal: 60 }, { ssid: 'A', signal: 55 }, { ssid: 'C', signal: 90 }, { ssid: 'A', signal: 70 }, { ssid: '' },
    ]);
    expect(list.map((n) => n.ssid)).toEqual(['C', 'A', 'B']);
    expect(list[1].signal).toBe(70);
    expect([0, 1, 30, 50, 80].map(flow.signalLevel)).toEqual([0, 1, 2, 3, 4]);
  });

  it('the disk step counts the disks', () => {
    const a = { id: 'a', name: 'Example SSD', size_bytes: 256e9 };
    const b = { id: 'b', name: 'Sample Drive', size_bytes: 1e12 };
    expect(screen(at('disk'), server({ disks: [] }))).toBe('disk-none');
    // No disk to offer: what the computer does show, each with why, and nothing else.
    expect(flow.viewModel(at('disk'), server({ disks: [] })).seen).toEqual([]);
    const seen = [{ name: 'Example Flash Drive', size_bytes: 31e9, why: 'medium', path: '/dev/sdb' }, { name: 'x' }, null];
    expect(flow.viewModel(at('disk'), server({ disks: [], disks_seen: seen })).seen).toEqual([
      { name: 'Example Flash Drive', size_bytes: 31e9, why: 'medium' }]);
    const many = Array.from({ length: 12 }, (_, i) => ({ name: `Example ${i}`, size_bytes: 1, why: 'usb' }));
    expect(flow.viewModel(at('disk'), server({ disks: [], disks_seen: many })).seen).toHaveLength(8);
    // A disk to offer: the list of refused ones is not looked at.
    expect(flow.viewModel(at('disk'), server({ disks: [a], disks_seen: seen }))).not.toHaveProperty('seen');
    expect(flow.viewModel(at('disk'), server({ disks: [a] }))).toMatchObject({ screen: 'disk-one', disk: a });
    expect(flow.viewModel(at('disk'), server({ disks: [a, b] }))).toMatchObject({ screen: 'disk-many', selected: null });
    expect(flow.viewModel(at('disk', { disk: 'gone' }), server({ disks: [a, b] })).selected).toBeNull();
  });

  it('nothing is erased without a disk chosen and the box ticked', () => {
    const a = { id: 'a', name: 'Example SSD', size_bytes: 256e9 };
    const b = { id: 'b', name: 'Sample Drive', size_bytes: 1e12 };
    const two = server({ disks: [a, b] });
    // Several disks, none picked: Continue goes nowhere.
    expect(flow.reduce(at('disk'), { type: 'disk-done' }, two).step).toBe('disk');
    let ui = flow.reduce(at('disk'), { type: 'pick-disk', id: 'b' }, two);
    ui = flow.reduce(ui, { type: 'disk-done' }, two);
    expect(flow.viewModel(ui, two)).toMatchObject({ screen: 'confirm', disk: b, agreed: false });
    ui = flow.reduce(ui, { type: 'agree', value: true }, two);
    expect(flow.viewModel(ui, two).agreed).toBe(true);
    // Going back, or picking again, unticks it.
    expect(flow.reduce(ui, { type: 'back' }, two)).toMatchObject({ step: 'disk', agreed: false });
    expect(flow.reduce(ui, { type: 'pick-disk', id: 'a' }, two).agreed).toBe(false);
    // The one disk is chosen for you, but still asked about.
    const one = server({ disks: [a] });
    expect(flow.viewModel(flow.reduce(at('disk'), { type: 'disk-done' }, one), one)).toMatchObject({ screen: 'confirm', disk: a, agreed: false });
    // The chosen disk pulled out while asking: back to choosing.
    expect(screen(ui, server({ disks: [a] }))).toBe('disk-one');
  });

  it('the computer decides installing, done and failed, whatever was on screen', () => {
    const installing = server({ phase: 'installing', install: { steps: ['erase', 'copy', 'finish'], step: 'copy', percent: 41.6 } });
    expect(flow.viewModel(at('welcome'), installing)).toEqual({
      screen: 'installing', percent: 42,
      steps: [{ id: 'erase', status: 'done' }, { id: 'copy', status: 'now' }, { id: 'finish', status: 'todo' }],
    });
    expect(flow.viewModel(at('disk'), server({ phase: 'installing', install: { steps: ['copy'], step: 'copy', percent: 180 } })).percent).toBe(100);
    expect(flow.viewModel(at('disk'), server({ phase: 'done', done: { restart_in: 9.2 } }))).toEqual({ screen: 'done', restartIn: 10 });
    expect(flow.viewModel(at('disk'), server({ phase: 'done', done: { restart_in: null } })).restartIn).toBeNull();
    const failed = flow.viewModel(at('confirm'), server({ phase: 'failed', failure: { disk_changed: false, log: Array.from({ length: 20 }, (_, i) => `line ${i}`) } }));
    expect(failed).toMatchObject({ screen: 'failed', diskChanged: false });
    expect(failed.log).toHaveLength(8);
    expect(failed.log.at(-1)).toBe('line 19');
    // Not told the disk is untouched: do not promise it.
    expect(flow.viewModel(at('confirm'), server({ phase: 'failed' })).diskChanged).toBe(true);
  });

  it('numbers the three steps', () => {
    expect(['welcome', 'wifi-list', 'cable', 'disk-many', 'confirm', 'installing', 'done', 'failed'].map(flow.stepNumber))
      .toEqual([null, 1, 1, 2, 2, 3, null, null]);
  });

  it('says a disk size the way its box does', () => {
    expect(flow.formatSize(256060514304, 'en')).toBe('256 GB');
    expect(flow.formatSize(1000204886016, 'en')).toBe('1 TB');
    expect(flow.formatSize(2000398934016, 'en')).toBe('2 TB');
    expect(flow.formatSize(64023257088, 'en')).toBe('64 GB');
    expect(flow.formatSize(500e6, 'en')).toBe('500 MB');
  });

  it('holds a Wi-Fi password to 8 to 63 characters; a hidden network may have none', () => {
    expect(flow.passwordOk('', false)).toBe(false);
    expect(flow.passwordOk('', true)).toBe(true);
    expect(flow.passwordOk('1234567', true)).toBe(false);
    expect(flow.passwordOk('12345678', false)).toBe(true);
    expect(flow.passwordOk('x'.repeat(63), false)).toBe(true);
    expect(flow.passwordOk('x'.repeat(64), false)).toBe(false);
  });
});

describe('the mock', () => {
  it('opens every state on a screen that exists, with made-up names only', async () => {
    const seen = new Set();
    for (const name of mock.STATES) {
      const demo = mock.create(name, new URLSearchParams());
      const state = await demo.backend.getState();
      seen.add(flow.viewModel(demo.ui || flow.initialUi(), state).screen);
      for (const n of state.network.wifi.networks) expect(n.ssid).toMatch(/Example|Sample|Demo|Test|Made Up/);
      for (const d of [...state.disks, ...(state.disks_seen || [])]) expect(d.name).toMatch(/Example|Sample|Demo/);
    }
    expect([...seen].sort()).toEqual([
      'cable', 'confirm', 'disk-many', 'disk-none', 'disk-one', 'done', 'failed', 'installing', 'keyboard-layout',
      'language', 'no-network', 'welcome', 'wifi-connected', 'wifi-connecting', 'wifi-list', 'wifi-name', 'wifi-password',
    ]);
  });

  it('takes a name that is not a state as the live flow, also one every object has', async () => {
    const live = await mock.create('flow', new URLSearchParams()).backend.getState();
    for (const name of ['constructor', 'toString', '__proto__', 'hasOwnProperty', 'no-such-state', '', null]) {
      const demo = mock.create(name, new URLSearchParams());
      expect(await demo.backend.getState()).toEqual(live);
      expect(demo.ui).toBeNull();
    }
  });

  it('takes a language and a keyboard from its lists, and no other', async () => {
    const demo = mock.create('flow', new URLSearchParams());
    await demo.backend.setLocale({ language: 'ar' });
    await demo.backend.setLocale({ keyboard: 'de' });
    await demo.backend.setLocale({ language: 'xx', keyboard: 'constructor' });
    const { locale } = await demo.backend.getState();
    expect([locale.language, locale.keyboard]).toEqual(['ar', 'de']);
    expect(locale.languages.map((l) => l.id)).toEqual(['en', 'ar']);
  });

  it('refuses to install without the erase being confirmed', async () => {
    const demo = mock.create('disk-one', new URLSearchParams());
    await expect(demo.backend.install({ disk: 'disk-a' })).rejects.toThrow();
  });
});
