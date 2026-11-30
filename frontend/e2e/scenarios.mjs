/**
 * The four journeys that were actually complained about, in the reporter's own
 * words, so a run can be checked against the complaint rather than against my
 * paraphrase of it.
 *
 * They live here because two probes drive them from opposite ends of the same
 * pipeline — `screencast.mjs` watches what the renderer produced, `panelcast.mjs`
 * watches what the compositor put on the glass — and a difference between those
 * two is only meaningful if the finger did the identical thing both times.
 */

/** Tap through the input pipeline, the way a finger does. */
export function makeTap(cdp, page) {
  return async function tap(x, y, holdMs = 0) {
    await cdp.send('Input.dispatchTouchEvent', {
      type: 'touchStart',
      touchPoints: [{ x, y, radiusX: 8, radiusY: 8, force: 1 }],
    });
    if (holdMs) await page.waitForTimeout(holdMs);
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
  };
}

const centreOf = (page, selector) => page.evaluate((sel) => {
  const node = document.querySelector(sel);
  if (!node) return null;
  const box = node.getBoundingClientRect();
  return [Math.round(box.x + box.width / 2), Math.round(box.y + box.height / 2)];
}, selector);

/**
 * Build the scenario set against one page.
 *
 * Every step reports what it did — including when it did NOTHING, which is the
 * failure that produced four separate calm-looking reports about experiments
 * that never ran. A missing selector says so loudly instead of passing.
 */
export function makeScenarios(page, cdp) {
  const tap = makeTap(cdp, page);

  const tapSelector = async (selector, holdMs = 0) => {
    const at = await centreOf(page, selector);
    if (!at) return `MISSING ${selector} — this step did nothing`;
    await tap(at[0], at[1], holdMs);
    return `tapped ${selector}`;
  };

  /** A button inside the open sheet, found by its visible label. */
  const sheetButton = (want) => page.evaluate((label) => {
    const sheet = document.querySelector('.hd-detail');
    const btn = [...(sheet?.querySelectorAll('button') ?? [])]
      .find((n) => new RegExp(`^${label}$`, 'i').test((n.textContent || '').trim()));
    if (!btn) return null;
    const box = btn.getBoundingClientRect();
    return [Math.round(box.x + box.width / 2), Math.round(box.y + box.height / 2)];
  }, want);

  return {
    // "Recipes takes quite a while to load"
    recipes: async (note) => {
      note(await tapSelector('.hd-tabs__tab[data-page-id="recipes"]'));
      await page.waitForTimeout(6000);
    },

    // "very slow to switch from white to color to effects it also went to white
    //  when I pressed effect then color then effects I hit back and it flashed a ton"
    lights: async (note) => {
      note(await tapSelector('.hd-tabs__tab[data-page-id="home"]'));
      await page.waitForTimeout(1500);
      note(await tapSelector('.hd-widget[data-widget-id="k_lights"] .hd-tile', 800));
      await page.waitForTimeout(2000);
      for (const label of ['Effects', 'Colour', 'Effects']) {
        const at = await sheetButton(label);
        if (!at) { note(`MISSING tab ${label} — this step did nothing`); continue; }
        await tap(at[0], at[1]);
        await page.waitForTimeout(1600);
        const current = await page.evaluate(() => {
          const sheet = document.querySelector('.hd-detail');
          const tabs = [...(sheet?.querySelectorAll('button') ?? [])]
            .filter((n) => /^(white|colour|effects)$/i.test((n.textContent || '').trim()));
          const on = tabs.find((n) => n.classList.contains('is-current')
            || n.getAttribute('aria-selected') === 'true');
          return on ? (on.textContent || '').trim() : '(none)';
        });
        note(`pressed ${label} -> current tab is ${current}`);
      }
      // "I hit back and it flashed a ton"
      note(await tapSelector('.hd-detail__back'));
      await page.waitForTimeout(4000);
    },

    // "going to house or camera the camera fps is not even low it's like
    //  stuttering so it goes back and forth"
    cameras: async (note) => {
      note(await tapSelector('.hd-tabs__tab[data-page-id="house"]'));
      await page.waitForTimeout(3000);
      note(await tapSelector('.hd-tabs__tab[data-page-id="cameras"]'));
      await page.waitForTimeout(8000);
    },

    // "Tapping [the shopping list] had flashing etc."
    shopping: async (note) => {
      note(await tapSelector('.hd-tabs__tab[data-page-id="home"]'));
      await page.waitForTimeout(1500);
      note(await tapSelector('.hd-widget[data-widget-id="k_shopping"] .hd-tile'));
      await page.waitForTimeout(5000);
    },

    // Plain tab-to-tab movement, which is what most of the "jitters" reports
    // were doing when they saw it. No sheets, no loading — just the board
    // changing, over and over, so a rare glitch gets many chances to appear.
    tabs: async (note) => {
      for (const round of [0, 1, 2]) {
        for (const id of ['home', 'media', 'house', 'cameras']) {
          note(await tapSelector(`.hd-tabs__tab[data-page-id="${id}"]`));
          await page.waitForTimeout(1200);
        }
        note(`round ${round + 1} of 3 done`);
      }
    },
  };
}
