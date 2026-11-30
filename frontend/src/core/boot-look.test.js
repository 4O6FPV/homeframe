import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { rememberBootLook, _resetBootLook, BOOT_LOOK_PREFIX } from './boot-look.js';

/* The page shell's first paint (backend homeframe/pages/wall-boot.js) runs
 * before any of the bundle: it is run here as the shell runs it. */
const WALL_BOOT = readFileSync(resolve(import.meta.dirname, '../../../backend/homeframe/pages/wall-boot.js'), 'utf8');
const runShell = () => new Function(WALL_BOOT)();
const key = () => `${BOOT_LOOK_PREFIX}${location.pathname}`;
const PHOTO = { url: '/api/wallpapers/img/a/p1.jpg?size=hd', shade: 0.3 };

describe('boot look', () => {
  beforeEach(() => {
    localStorage.clear();
    _resetBootLook();
    const r = document.documentElement;
    r.className = '';
    r.removeAttribute('style');
    r.removeAttribute('data-theme');
  });
  afterEach(() => localStorage.clear());

  it('remembers palette and night per board path, written only on change', () => {
    rememberBootLook({ theme: 'dark' });
    rememberBootLook({ night: true });
    expect(JSON.parse(localStorage.getItem(key()))).toEqual({ theme: 'dark', night: true });
    localStorage.setItem(key(), 'tampered');
    rememberBootLook({ night: true });
    expect(localStorage.getItem(key())).toBe('tampered');
  });

  it('at night the shell puts up no photo and starts black and dark', () => {
    localStorage.setItem(`hd-wall-last:${location.pathname}`, JSON.stringify(PHOTO));
    rememberBootLook({ theme: 'dark', night: true });
    runShell();
    const r = document.documentElement;
    expect(r.classList.contains('hd-win-night')).toBe(true);
    expect(r.classList.contains('hd-wall-boot')).toBe(false);
    expect(r.style.background).toBe('');
    expect(r.dataset.theme).toBe('dark');
  });

  it('in the day the shell puts the last photo up as before', () => {
    localStorage.setItem(`hd-wall-last:${location.pathname}`, JSON.stringify(PHOTO));
    rememberBootLook({ theme: 'light', night: false });
    runShell();
    const r = document.documentElement;
    expect(r.classList.contains('hd-wall-boot')).toBe(true);
    // jsdom's CSSOM drops the url() shorthand; the photo is asked for all the same.
    expect(r.style.getPropertyValue('--hd-wall-shade')).toBe('0.3');
    expect(r.classList.contains('hd-win-night')).toBe(false);
    expect(r.dataset.theme).toBe('light');
  });

  it('ignores a palette that is not a name', () => {
    localStorage.setItem(key(), JSON.stringify({ theme: 'x" onload="1', night: 'yes' }));
    runShell();
    expect(document.documentElement.dataset.theme).toBeUndefined();
    expect(document.documentElement.classList.contains('hd-win-night')).toBe(false);
  });
});

describe('a reload while resting dark', () => {
  beforeEach(() => {
    localStorage.clear();
    _resetBootLook();
    document.documentElement.className = '';
  });

  it('starts black like the night; a rest on the photos does not', () => {
    localStorage.setItem(`hd-wall-last:${location.pathname}`, JSON.stringify(PHOTO));
    rememberBootLook({ theme: 'dark', night: false, rest: 'dark' });
    runShell();
    expect(document.documentElement.classList.contains('hd-win-night')).toBe(true);
    expect(document.documentElement.classList.contains('hd-wall-boot')).toBe(false);
    document.documentElement.className = '';
    rememberBootLook({ rest: 'lit' });
    runShell();
    expect(document.documentElement.classList.contains('hd-wall-boot')).toBe(true);
  });
});
