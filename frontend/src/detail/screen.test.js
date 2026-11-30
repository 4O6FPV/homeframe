/**
 * The detail screen's escape hatches — the regression fence around a class
 * bug (USER-REPORTED): the desk panel got physically stuck on the music
 * search sheet, and again on the long-press light detail. Escape needs a
 * keyboard and a scrim only works if you know it is a target, so EVERY
 * detail surface must mount with a labelled, reachable dismiss control —
 * one in the header flow (back) and one pinned to the screen's own corner
 * (close), which owes nothing to the body's layout. FR-R-5: a panel must
 * never trap.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { el } from '../core/dom.js';
import { closeControlSheet, openControlSheet } from '../core/sheet.js';
import { openLightDetail } from './light.js';
import { openMusicSearch } from './music.js';
import { closeAllDetails, ENTER_HOLD_MS, isDetailOpen, openDetail } from './screen.js';
import { _resetSurfaceManager, createSurfaceManager } from '../core/surface-manager.js';

/** The dismiss controls a mounted detail screen must carry. */
function dismissControls() {
  return {
    back: document.querySelector('.hd-detail__back[aria-label^="Back"]'),
    close: document.querySelector('.hd-detail__close[aria-label="Close"]'),
  };
}

beforeEach(() => {
  document.body.replaceChildren();
});

afterEach(() => {
  closeAllDetails();
  closeControlSheet();
});

describe('every detail screen mounts with a reachable dismiss control', () => {
  it('a plain detail carries both the Back pill and the corner close', () => {
    openDetail({ title: 'Thing', body: el('div') });
    const { back, close } = dismissControls();
    expect(back).not.toBeNull();
    expect(close).not.toBeNull();
    // The corner close is a child of the fixed screen itself, not of the
    // header or body — content overflow cannot push it out of reach.
    expect(close.parentElement.classList.contains('hd-detail')).toBe(true);
  });

  it('the corner close leaves, without a keyboard and without the scrim', () => {
    openDetail({ title: 'Thing', body: el('div') });
    expect(isDetailOpen()).toBe(true);
    dismissControls().close.click();
    expect(isDetailOpen()).toBe(false);
  });

  it('Escape still closes for the panel that has a keyboard', () => {
    openDetail({ title: 'Thing', body: el('div') });
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    expect(isDetailOpen()).toBe(false);
  });

  it('the music search sheet is dismissible — the first reported trap', () => {
    openMusicSearch({
      api: {
        musicSearch: vi.fn(() => Promise.resolve({ results: {} })),
        musicPlayers: vi.fn(() => Promise.resolve({ players: [] })),
        musicPlay: vi.fn(() => Promise.resolve({ ok: true })),
      },
      notify: vi.fn(),
    });
    const { back, close } = dismissControls();
    expect(back).not.toBeNull();
    expect(close).not.toBeNull();
    close.click();
    expect(isDetailOpen()).toBe(false);
  });

  it('the long-press light detail is dismissible — the second reported trap', () => {
    openLightDetail('light.desk', {
      states: {
        'light.desk': {
          entity_id: 'light.desk',
          state: 'on',
          attributes: { supported_color_modes: ['hs'], brightness: 128 },
        },
      },
      callService: vi.fn(() => Promise.resolve()),
      notify: vi.fn(),
    });
    const { back, close } = dismissControls();
    expect(back).not.toBeNull();
    expect(close).not.toBeNull();
    close.click();
    expect(isDetailOpen()).toBe(false);
  });

  it('a drill-down keeps a dismiss on every level', () => {
    openDetail({ title: 'Group', body: el('div') });
    openDetail({ title: 'Member', body: el('div') });
    const { back } = dismissControls();
    expect(back).not.toBeNull();
    back.click();
    // Back one level, not out: the parent screen returns, with its own pair.
    expect(isDetailOpen()).toBe(true);
    expect(dismissControls().back).not.toBeNull();
    expect(dismissControls().close).not.toBeNull();
  });
});

describe('the control sheet is a detail screen now', () => {
  it('carries a labelled close control on the touch floor', () => {
    openControlSheet({ title: 'Controls', children: [el('div')] });
    const close = document.querySelector('.hd-sheet .hd-detail__close[aria-label="Close"]');
    expect(close).not.toBeNull();
    close.click();
    expect(document.querySelector('.hd-sheet')).toBeNull();
  });

  it('an untitled sheet still has its way out', () => {
    openControlSheet({ children: [el('div')] });
    expect(document.querySelector('.hd-sheet .hd-detail__back')).not.toBeNull();
    expect(document.querySelector('.hd-sheet .hd-detail__close')).not.toBeNull();
  });

  it('is a detail screen, not a bottom sheet — so it stacks instead of erasing', () => {
    // The v1 mechanism had no back-stack: opening a second sheet destroyed the
    // first, which is why every caller hand-rolled close-before-open.
    openControlSheet({ title: 'Lights', children: [el('div', { text: 'lights' })] });
    openDetail({ title: 'Kitchen Lamp', body: el('div') });
    expect(document.querySelector('.hd-detail h2').textContent).toBe('Kitchen Lamp');
    // Back returns to the sheet underneath rather than to the board.
    document.querySelector('.hd-detail__back').click();
    expect(document.querySelector('.hd-detail h2').textContent).toBe('Lights');
  });

  it('closes its own screen, not whatever happens to be on top', () => {
    openControlSheet({ title: 'Lights', children: [el('div')] });
    openDetail({ title: 'Kitchen Lamp', body: el('div') });
    closeControlSheet();
    // The lamp survives; the sheet under it is gone.
    expect(document.querySelector('.hd-detail h2').textContent).toBe('Kitchen Lamp');
    closeAllDetails();
    expect(isDetailOpen()).toBe(false);
  });
});

describe('the back affordance names where it goes (v2)', () => {
  it('is a labelled pill, not an icon-only chevron', () => {
    openDetail({ title: 'Thing', body: el('div') });
    const back = document.querySelector('.hd-detail__back');
    expect(back.textContent).toContain('←');
    expect(back.textContent).toContain('Back');
  });

  it('names the parent level once there is one', () => {
    // The artifact's "← Kitchen Lights": back from a drilled-in member says
    // which level it returns to, not merely that it returns.
    openDetail({ title: 'Kitchen Lights', body: el('div') });
    openDetail({ title: 'Counter Strip', body: el('div') });
    const back = document.querySelector('.hd-detail__back');
    expect(back.textContent).toContain('Kitchen Lights');
    expect(back.getAttribute('aria-label')).toBe('Back to Kitchen Lights');
  });

  it('the corner Close closes — the whole stack, as it says', () => {
    // It used to say Close and perform Back: two mismatched affordances for
    // one action, and the × was the honest-looking one.
    openDetail({ title: 'Kitchen Lights', body: el('div') });
    openDetail({ title: 'Counter Strip', body: el('div') });
    dismissControls().close.click();
    expect(isDetailOpen()).toBe(false);
  });
});

describe('a right-to-left title stays isolated (bidi)', () => {
  it('the title and the Back pill take their own direction; the Back label wraps the name', () => {
    openDetail({ title: 'שירה (אורחת)', body: el('div') });
    openDetail({ title: 'Counter Strip', body: el('div') });
    const back = document.querySelector('.hd-detail__back');
    expect(back.querySelector('.hd-detail__back-label').getAttribute('dir')).toBe('auto');
    expect(back.getAttribute('aria-label')).toBe('Back to \u2068שירה (אורחת)\u2069');
    expect(document.querySelector('.hd-detail h2').getAttribute('dir')).toBe('auto');
  });
});

describe('focus stays inside the open screen (keyboard)', () => {
  const tab = (shiftKey = false) =>
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', shiftKey, cancelable: true }));

  it('opens with the way out focused — the first control in the frame', () => {
    openDetail({ title: 'Thing', body: el('div') });
    expect(document.activeElement).toBe(document.querySelector('.hd-detail__back'));
  });

  it('Tab from the last control wraps to the first, and Shift+Tab the other way', () => {
    openDetail({ title: 'Thing', body: el('div', { children: [el('button', { attrs: { type: 'button' }, text: 'Mid' })] }) });
    const back = document.querySelector('.hd-detail__back');
    // The corner close is the screen's last child, so the last stop.
    const close = document.querySelector('.hd-detail__close');
    close.focus();
    tab();
    expect(document.activeElement).toBe(back);
    tab(true);
    expect(document.activeElement).toBe(close);
  });

  it('a Tab arriving from outside the screen lands on the first control', () => {
    openDetail({ title: 'Thing', body: el('div') });
    const stray = el('button', { attrs: { type: 'button' } });
    document.body.append(stray);
    stray.focus();
    tab();
    expect(document.activeElement).toBe(document.querySelector('.hd-detail__back'));
  });

  it('a held phone is told to the screen, so it can stack its frame', () => {
    const canvas = el('div', { class: 'hd-canvas' });
    canvas.dataset.held = 'phone';
    document.body.append(canvas);
    openDetail({ title: 'Thing', body: el('div') });
    expect(document.querySelector('.hd-detail').dataset.held).toBe('phone');
  });
});

describe('the detail screen and the surface arbiter (core/surface-manager.js)', () => {
  afterEach(() => {
    closeAllDetails();
    _resetSurfaceManager();
  });

  it('a popup covers an open screen (music mode over the window) and hands it back', () => {
    const manager = createSurfaceManager({ log: { error: () => {} } });
    _resetSurfaceManager(manager);
    openDetail({ title: 'Music mode', body: el('div') });
    const screen = document.querySelector('.hd-detail');
    expect(manager.front()).toBe('detail');
    // The camera popup lands on the window's card, under this full-screen layer:
    // the screen steps aside (and the board shows) while the card is up.
    const card = manager.request({ key: 'window-card', layer: 'popup' });
    expect(screen.style.visibility).toBe('hidden');
    expect(screen.hasAttribute('inert')).toBe(true);
    expect(document.documentElement.classList.contains('hd-has-detail')).toBe(false);
    card.end();
    expect(screen.style.visibility).toBe('');
    expect(screen.hasAttribute('inert')).toBe(false);
    expect(document.documentElement.classList.contains('hd-has-detail')).toBe(true);
    // Closed, it gives the front back: nobody is mid-task.
    closeAllDetails();
    expect(manager.busy()).toBe(false);
  });

  it('opened over the window\'s pages, it covers them; closed, they come back', () => {
    const manager = createSurfaceManager({ log: { error: () => {} } });
    _resetSurfaceManager(manager);
    const log = [];
    manager.request({ key: 'window-nav', layer: 'page', suspend: () => log.push('nav:covered'), resume: () => log.push('nav:back') });
    openDetail({ title: 'Music mode', body: el('div') });
    closeAllDetails();
    expect(log).toEqual(['nav:covered', 'nav:back']);
  });
});

describe('the board under a screen that is fading in', () => {
  afterEach(() => {
    closeAllDetails();
    vi.useRealTimers();
  });

  it('stays painted until the entrance ends, then hides (no black frames)', () => {
    openDetail({ title: 'Music mode', body: el('div') });
    const html = document.documentElement;
    expect(html.classList.contains('hd-has-detail')).toBe(true);
    expect(html.classList.contains('hd-detail-entering')).toBe(true);
    // An animation of something inside the screen is not the screen's entrance.
    document.querySelector('.hd-detail__body').dispatchEvent(new Event('animationend', { bubbles: true }));
    expect(html.classList.contains('hd-detail-entering')).toBe(true);
    document.querySelector('.hd-detail').dispatchEvent(new Event('animationend'));
    expect(html.classList.contains('hd-detail-entering')).toBe(false);
  });

  it('hides it after ENTER_HOLD_MS when no animation runs (reduced motion)', () => {
    vi.useFakeTimers();
    openDetail({ title: 'Thing', body: el('div') });
    expect(document.documentElement.classList.contains('hd-detail-entering')).toBe(true);
    vi.advanceTimersByTime(ENTER_HOLD_MS);
    expect(document.documentElement.classList.contains('hd-detail-entering')).toBe(false);
  });

  it('a screen opened over a screen does not show the board again', () => {
    vi.useFakeTimers();
    openDetail({ title: 'Group', body: el('div') });
    vi.advanceTimersByTime(ENTER_HOLD_MS);
    openDetail({ title: 'Member', body: el('div') });
    expect(document.documentElement.classList.contains('hd-detail-entering')).toBe(false);
  });
});

describe('a press on a screen is seen on the touch (RESP-1)', () => {
  afterEach(() => closeAllDetails());

  it('Back wears is-pressed from pointerdown, before any click', () => {
    openDetail({ title: 'Music mode', body: el('div') });
    const back = document.querySelector('.hd-detail__back');
    back.dispatchEvent(new Event('pointerdown', { bubbles: true }));
    expect(back.classList.contains('is-pressed')).toBe(true);
  });
});
