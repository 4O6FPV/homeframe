/**
 * Light detail.
 *
 * The claim worth defending: what this screen offers is read from the bulb, not
 * from a fixed list. A dimmer that shows a colour wheel produces a service call
 * Home Assistant rejects, and the light sits there unchanged while the panel
 * looks broken — so most of these tests are about tabs that are *absent*.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { capabilitiesOf, kelvinToCss, openLightDetail, wheelToHs } from './light.js';
import { closeAllDetails, updateOpenDetails } from './screen.js';

const ENTITY = 'light.kitchen';

function ctxFor(attributes, state = 'on') {
  return {
    states: { [ENTITY]: { entity_id: ENTITY, state, attributes } },
    callService: vi.fn(() => Promise.resolve()),
    notify: vi.fn(),
  };
}

const tabs = () => [...document.querySelectorAll('.hd-tabs2__tab')].map((n) => n.textContent);

beforeEach(() => {
  document.body.replaceChildren();
});

afterEach(() => {
  closeAllDetails();
});

describe('what the bulb says it can do', () => {
  it('reads a plain dimmer as brightness only', () => {
    const caps = capabilitiesOf({ attributes: { supported_color_modes: ['brightness'] } });
    expect(caps.dimmable).toBe(true);
    expect(caps.colour).toBe(false);
    expect(caps.temperature).toBe(false);
  });

  it('reads a tunable white bulb', () => {
    const caps = capabilitiesOf({ attributes: { supported_color_modes: ['color_temp'] } });
    expect(caps.temperature).toBe(true);
    expect(caps.colour).toBe(false);
  });

  it('reads a colour bulb from any of the colour modes', () => {
    for (const mode of ['hs', 'rgb', 'rgbw', 'rgbww', 'xy']) {
      expect(capabilitiesOf({ attributes: { supported_color_modes: [mode] } }).colour).toBe(true);
    }
  });

  it('trusts a current value from an integration that advertises nothing', () => {
    // Older integrations report `hs_color` without listing the mode.
    expect(capabilitiesOf({ attributes: { hs_color: [30, 80] } }).colour).toBe(true);
    expect(capabilitiesOf({ attributes: { color_temp_kelvin: 2700 } }).temperature).toBe(true);
  });

  it('reads an on/off-only light as not dimmable', () => {
    expect(capabilitiesOf({ attributes: { supported_color_modes: ['onoff'] } }).dimmable).toBe(false);
  });

  it('takes the effect list from the device', () => {
    const caps = capabilitiesOf({ attributes: { effect_list: ['Solid', 'Candle', 'Rainbow'] } });
    expect(caps.effects).toEqual(['Solid', 'Candle', 'Rainbow']);
  });

  it('survives a light with no attributes at all', () => {
    expect(capabilitiesOf(null).effects).toEqual([]);
    expect(capabilitiesOf({}).colour).toBe(false);
  });
});

describe('the tabs it offers', () => {
  it('offers none for a plain dimmer', () => {
    openLightDetail(ENTITY, ctxFor({ supported_color_modes: ['brightness'], brightness: 128 }));
    expect(tabs()).toEqual([]);
    expect(document.querySelector('.hd-wheel')).toBeNull();
  });

  it('offers white and colour for a colour bulb that can also tune', () => {
    openLightDetail(ENTITY, ctxFor({ supported_color_modes: ['color_temp', 'hs'] }));
    expect(tabs()).toEqual(['White', 'Colour']);
  });

  it('adds effects when the device has them', () => {
    openLightDetail(
      ENTITY,
      ctxFor({ supported_color_modes: ['hs'], effect_list: ['Solid', 'Candle'] }),
    );
    expect(tabs()).toEqual(['Colour', 'Effects']);
  });

  it('shows no wheel for a bulb that cannot make colour', () => {
    openLightDetail(ENTITY, ctxFor({ supported_color_modes: ['color_temp'] }));
    expect(document.querySelector('.hd-wheel')).toBeNull();
    expect(document.querySelector('.hd-temp')).not.toBeNull();
  });
});

describe('operating it', () => {
  it('sets brightness as a fraction of 255', () => {
    const ctx = ctxFor({ supported_color_modes: ['brightness'], brightness: 128 });
    openLightDetail(ENTITY, ctx);
    document
      .querySelector('.hd-ring')
      .dispatchEvent(new KeyboardEvent('keydown', { key: 'End', bubbles: true }));

    expect(ctx.callService).toHaveBeenCalledWith('light', 'turn_on', {
      target: { entity_id: ENTITY },
      serviceData: { brightness: 255 },
    });
  });

  it('turns the light off at zero rather than asking for brightness 0', () => {
    // `turn_on` with brightness 0 is not off — some integrations take it as a
    // no-op and the light stays where it was.
    const ctx = ctxFor({ supported_color_modes: ['brightness'], brightness: 128 });
    openLightDetail(ENTITY, ctx);
    document
      .querySelector('.hd-ring')
      .dispatchEvent(new KeyboardEvent('keydown', { key: 'Home', bubbles: true }));

    expect(ctx.callService).toHaveBeenCalledWith('light', 'turn_off', expect.anything());
  });

  it('toggles from the centre of the ring', () => {
    const ctx = ctxFor({ supported_color_modes: ['brightness'] });
    openLightDetail(ENTITY, ctx);
    document.querySelector('.hd-detail__ringtap').click();
    expect(ctx.callService).toHaveBeenCalledWith('light', 'turn_off', expect.anything());
  });

  it('sends the effect the device named, not an index', () => {
    const ctx = ctxFor({ supported_color_modes: ['hs'], effect_list: ['Solid', 'Candle'] });
    openLightDetail(ENTITY, ctx);
    [...document.querySelectorAll('.hd-tabs2__tab')].find((t) => t.textContent === 'Effects').click();
    [...document.querySelectorAll('.hd-fx')].find((b) => b.textContent === 'Candle').click();

    expect(ctx.callService).toHaveBeenCalledWith('light', 'turn_on', {
      target: { entity_id: ENTITY },
      serviceData: { effect: 'Candle' },
    });
  });

  it('marks the effect the light is already running', () => {
    openLightDetail(
      ENTITY,
      ctxFor({ supported_color_modes: ['hs'], effect_list: ['Solid', 'Candle'], effect: 'Candle' }),
    );
    [...document.querySelectorAll('.hd-tabs2__tab')].find((t) => t.textContent === 'Effects').click();
    const on = [...document.querySelectorAll('.hd-fx.is-on')].map((n) => n.textContent);
    expect(on).toEqual(['Candle']);
  });

  it('offers temperature swatches only where the bulb can tune', () => {
    openLightDetail(ENTITY, ctxFor({ supported_color_modes: ['hs'] }));
    const count = document.querySelectorAll('.hd-swatch').length;
    // The six colours, not the four whites.
    expect(count).toBe(6);
  });

  it('sends a swatch as the right kind of value', () => {
    const ctx = ctxFor({ supported_color_modes: ['color_temp'] });
    openLightDetail(ENTITY, ctx);
    document.querySelector('.hd-swatch').click();
    const [, service, payload] = ctx.callService.mock.calls[0];
    expect(service).toBe('turn_on');
    expect(payload.serviceData).toHaveProperty('color_temp_kelvin');
  });

  it('reports a rejected call rather than swallowing it', async () => {
    const ctx = ctxFor({ supported_color_modes: ['brightness'] });
    ctx.callService = vi.fn(() => Promise.reject(new Error('unsupported')));
    openLightDetail(ENTITY, ctx);
    document.querySelector('.hd-detail__ringtap').click();
    await Promise.resolve();
    await Promise.resolve();
    expect(ctx.notify).toHaveBeenCalledWith('unsupported', 'error');
  });
});

describe('the wheel', () => {
  it('reads hue around and saturation out from the centre', () => {
    expect(wheelToHs(1, 0, 100)).toEqual([0, 1]);
    expect(wheelToHs(100, 0, 100)).toEqual([0, 100]);
    expect(wheelToHs(0, 100, 100)).toEqual([90, 100]);
    expect(wheelToHs(-100, 0, 100)).toEqual([180, 100]);
  });

  it('is grey in the middle and saturated at the rim', () => {
    expect(wheelToHs(0, 0, 100)[1]).toBe(0);
    expect(wheelToHs(70, 70, 100)[1]).toBe(99);
  });

  it('clamps a drag that leaves the wheel rather than exceeding 100', () => {
    // Fingers overshoot the rim constantly; saturation 140 is a rejected call.
    expect(wheelToHs(500, 0, 100)[1]).toBe(100);
  });
});

describe('kelvin as a colour', () => {
  it('gets warmer as the number gets lower', () => {
    const warm = kelvinToCss(2000);
    const cool = kelvinToCss(6500);
    expect(warm).not.toBe(cool);
    // Blue is what separates daylight from candlelight.
    const blueOf = (css) => Number(css.match(/\d+(?=\))/)[0]);
    expect(blueOf(warm)).toBeLessThan(blueOf(cool));
  });
});

describe('finding one effect among many', () => {
  const MANY = Array.from({ length: 60 }, (_, i) => `Effect ${i}`).concat(['Candle', 'Rainbow']);

  it('offers no filter for a list you can just read', () => {
    openLightDetail(ENTITY, ctxFor({ supported_color_modes: ['hs'], effect_list: ['Solid', 'Candle'] }));
    [...document.querySelectorAll('.hd-tabs2__tab')].find((t) => t.textContent === 'Effects').click();
    expect(document.querySelector('.hd-fxfilter')).toBeNull();
  });

  it('offers one once scanning stops working', () => {
    openLightDetail(ENTITY, ctxFor({ supported_color_modes: ['hs'], effect_list: MANY }));
    [...document.querySelectorAll('.hd-tabs2__tab')].find((t) => t.textContent === 'Effects').click();
    const filter = document.querySelector('.hd-fxfilter');
    expect(filter).not.toBeNull();
    // A search field, so the on-screen keyboard opens for it on a wall panel.
    expect(filter.getAttribute('type')).toBe('search');
  });

  it('hides what does not match without removing it', () => {
    openLightDetail(ENTITY, ctxFor({ supported_color_modes: ['hs'], effect_list: MANY }));
    [...document.querySelectorAll('.hd-tabs2__tab')].find((t) => t.textContent === 'Effects').click();
    const filter = document.querySelector('.hd-fxfilter');

    filter.value = 'candle';
    filter.dispatchEvent(new Event('input', { bubbles: true }));

    const shown = [...document.querySelectorAll('.hd-fx')].filter((n) => !n.hidden);
    expect(shown.map((n) => n.textContent)).toEqual(['Candle']);

    // Clearing brings everything back, rather than needing the tab reopened.
    // MANY has no firmware-idle entry, so the grid is every effect plus the
    // None chip the v2 exclusion rule adds.
    filter.value = '';
    filter.dispatchEvent(new Event('input', { bubbles: true }));
    expect([...document.querySelectorAll('.hd-fx')].filter((n) => !n.hidden)).toHaveLength(MANY.length + 1);
  });

  it('renders every effect the device has, not a slice of them', () => {
    // Showing the first two dozen under a heading that says 251 is a cap the
    // user cannot see and cannot get past. (+1 is the None chip.)
    openLightDetail(ENTITY, ctxFor({ supported_color_modes: ['hs'], effect_list: MANY }));
    [...document.querySelectorAll('.hd-tabs2__tab')].find((t) => t.textContent === 'Effects').click();
    expect(document.querySelectorAll('.hd-fx')).toHaveLength(MANY.length + 1);
  });
});

describe('colour and effect are mutually exclusive (v2)', () => {
  // interactions.drilldown_chain.swatch_effect_exclusion: "picking a color
  // swatch resets the effect chips to None (index 0)" — and before the None
  // chip existed this screen could start an effect but never stop one.
  const showEffects = () =>
    [...document.querySelectorAll('.hd-tabs2__tab')].find((t) => t.textContent === 'Effects').click();
  const chip = (label) => [...document.querySelectorAll('.hd-fx')].find((b) => b.textContent === label);
  const onChips = () => [...document.querySelectorAll('.hd-fx.is-on')].map((n) => n.textContent);

  it('leads the grid with a None chip, folding the firmware idle entry into it', () => {
    openLightDetail(
      ENTITY,
      ctxFor({ supported_color_modes: ['hs'], effect_list: ['Solid', 'Bermuda', 'Candle'] }),
    );
    showEffects();
    const labels = [...document.querySelectorAll('.hd-fx')].map((n) => n.textContent);
    // "Solid" is WLED's idle spelling — it IS None, and must not appear twice.
    expect(labels).toEqual(['None', 'Bermuda', 'Candle']);
  });

  it('None stops the effect using the light’s own idle spelling', () => {
    const ctx = ctxFor({
      supported_color_modes: ['hs'],
      effect_list: ['Solid', 'Bermuda'],
      effect: 'Bermuda',
    });
    openLightDetail(ENTITY, ctx);
    showEffects();
    chip('None').click();
    expect(ctx.callService).toHaveBeenCalledWith('light', 'turn_on', {
      target: { entity_id: ENTITY },
      serviceData: { effect: 'Solid' },
    });
    expect(onChips()).toEqual(['None']);
  });

  it('None is marked when nothing is running', () => {
    openLightDetail(
      ENTITY,
      ctxFor({ supported_color_modes: ['hs'], effect_list: ['Solid', 'Bermuda'], effect: 'Solid' }),
    );
    showEffects();
    expect(onChips()).toEqual(['None']);
  });

  it('a swatch pick clears the running effect claim, in the same call', () => {
    // The round trip: Bermuda running → swatch picked → the service call
    // carries the effect stop alongside the colour, and the grid says None.
    const ctx = ctxFor({
      supported_color_modes: ['hs', 'color_temp'],
      effect_list: ['Solid', 'Bermuda'],
      effect: 'Bermuda',
    });
    openLightDetail(ENTITY, ctx);
    showEffects();
    expect(onChips()).toEqual(['Bermuda']);

    document.querySelector('.hd-swatch').click();
    const [, service, payload] = ctx.callService.mock.calls.at(-1);
    expect(service).toBe('turn_on');
    expect(payload.serviceData.effect).toBe('Solid');
    expect(onChips()).toEqual(['None']);

    // Picking an effect again reclaims the chip — the exclusion runs both ways.
    chip('Bermuda').click();
    expect(onChips()).toEqual(['Bermuda']);
    expect(ctx.callService).toHaveBeenLastCalledWith('light', 'turn_on', {
      target: { entity_id: ENTITY },
      serviceData: { effect: 'Bermuda' },
    });
  });

  it('a wheel pick clears the effect too — any colour choice does', () => {
    const ctx = ctxFor({
      supported_color_modes: ['hs'],
      effect_list: ['Solid', 'Bermuda'],
      effect: 'Bermuda',
    });
    openLightDetail(ENTITY, ctx);
    const down = new MouseEvent('pointerdown', { bubbles: true, cancelable: true });
    Object.defineProperty(down, 'clientX', { value: 10 });
    Object.defineProperty(down, 'clientY', { value: 10 });
    document.querySelector('.hd-wheel').dispatchEvent(down);

    const [, , payload] = ctx.callService.mock.calls.at(-1);
    expect(payload.serviceData).toHaveProperty('hs_color');
    expect(payload.serviceData.effect).toBe('Solid');
    showEffects();
    expect(onChips()).toEqual(['None']);
  });

  it('a light with no effects sends plain colour calls — no stray effect key', () => {
    const ctx = ctxFor({ supported_color_modes: ['color_temp'] });
    openLightDetail(ENTITY, ctx);
    document.querySelector('.hd-swatch').click();
    const [, , payload] = ctx.callService.mock.calls[0];
    expect(payload.serviceData).not.toHaveProperty('effect');
  });
});

describe('a state batch repaints the dialog only when it names this light', () => {
  // The lag and the flash: the update body ran the whole dial, caption, temp
  // slider and every effect chip on every batch for any of the ~100 lights the
  // panel subscribes to. It now mirrors the generic detail's guard (entity.js).
  const caption = () => document.querySelector('.hd-ring__caption').textContent;
  const onChips = () => [...document.querySelectorAll('.hd-fx.is-on')].map((n) => n.textContent);
  const off = { [ENTITY]: { entity_id: ENTITY, state: 'off', attributes: {} } };

  it('ignores a batch that changes only some other entity', () => {
    openLightDetail(
      ENTITY,
      ctxFor({ supported_color_modes: ['hs'], effect_list: ['Solid', 'Bermuda'], effect: 'Bermuda' }),
    );
    expect(caption()).toBe('On');
    expect(onChips()).toEqual(['Bermuda']);

    // The light is off in the new map, but the batch names an unrelated sensor —
    // so the body must not run, and nothing about the dialog may move.
    updateOpenDetails(off, ['sensor.somewhere_else']);

    expect(caption()).toBe('On');
    expect(onChips()).toEqual(['Bermuda']);
  });

  it('still repaints when the batch names this light', () => {
    openLightDetail(
      ENTITY,
      ctxFor({ supported_color_modes: ['hs'], effect_list: ['Solid', 'Bermuda'], effect: 'Bermuda' }),
    );
    expect(caption()).toBe('On');
    expect(onChips()).toEqual(['Bermuda']);

    updateOpenDetails(off, [ENTITY]);

    expect(caption()).toBe('Off');
    // Off means nothing is running; the chips fall back to None.
    expect(onChips()).toEqual(['None']);
  });

  it('repaints on a full snapshot, which carries no changed list', () => {
    openLightDetail(ENTITY, ctxFor({ supported_color_modes: ['hs'], effect: 'Bermuda', effect_list: ['Solid', 'Bermuda'] }));
    expect(caption()).toBe('On');
    // An empty `changed` is a snapshot, not "nothing changed" — repaint.
    updateOpenDetails(off, []);
    expect(caption()).toBe('Off');
  });
});

describe('switching tabs keeps every pane mounted', () => {
  // The tab switch used to `replaceChildren` the pane host, tearing down the
  // outgoing pane and mounting the incoming one — remounting the effects grid
  // and jumping the pane height, which reflowed the dialog. Panes now stay put
  // and a switch only toggles visibility. (jsdom cannot measure computed
  // heights, so height stability is asserted structurally: the panes that hold
  // it steady are never unmounted.)
  const tabButton = (label) =>
    [...document.querySelectorAll('.hd-tabs2__tab')].find((t) => t.textContent === label);

  it('does not remount panes or call replaceChildren on switch', () => {
    openLightDetail(
      ENTITY,
      ctxFor({ supported_color_modes: ['color_temp', 'hs'], effect_list: ['Solid', 'Bermuda'] }),
    );
    const paneHost = document.querySelector('.hd-detail__pane');
    const count = paneHost.childElementCount;
    // White, Colour, Effects — three panes, all mounted at once.
    expect(count).toBe(3);

    const spy = vi.spyOn(paneHost, 'replaceChildren');
    tabButton('Effects').click();
    tabButton('White').click();
    tabButton('Colour').click();

    expect(spy).not.toHaveBeenCalled();
    // Nothing was torn down: the pane host still holds every pane.
    expect(paneHost.childElementCount).toBe(count);
    // Exactly one pane is visible; the rest keep their layout footprint (hidden,
    // not removed), which is what holds the height steady across a switch.
    const visible = [...paneHost.children].filter((n) => n.style.visibility !== 'hidden');
    expect(visible).toHaveLength(1);
  });

  it('builds the effects grid once, not per switch', () => {
    openLightDetail(
      ENTITY,
      ctxFor({ supported_color_modes: ['color_temp', 'hs'], effect_list: ['Solid', 'Bermuda', 'Candle'] }),
    );
    const grid = document.querySelector('.hd-fxs');
    tabButton('Effects').click();
    tabButton('White').click();
    tabButton('Effects').click();
    // The same node throughout — a remount would have replaced it.
    expect(document.querySelector('.hd-fxs')).toBe(grid);
  });
});
