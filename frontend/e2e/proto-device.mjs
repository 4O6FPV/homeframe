/**
 * Put the prototype on a named device, and prove it landed.
 *
 * `#devsw` and `#phasesw` are divs of `<button>`, not `<select>`s. Both
 * comparison probes were setting `.value` on them and dispatching `change`,
 * which a div ignores in silence — so every "desk vs artifact" reading taken
 * before this helper existed was actually measured against the *wall* screen,
 * at a different width, with different cards in it, and reported as the desk.
 *
 * That is the failure mode this whole directory keeps hitting: the probe does
 * something plausible, gets a number back, and nothing anywhere says the
 * number is about the wrong thing. So this asserts rather than sets — if the
 * device did not change, it throws, and a run that cannot reach the desk says
 * so instead of quietly measuring something else.
 */
export async function putOnDevice(page, label, phase = 'day') {
  const pressed = async () => page.evaluate(() =>
    [...document.querySelectorAll('#devsw button')]
      .find((b) => b.getAttribute('aria-pressed') === 'true')
      ?.childNodes[0]?.textContent?.trim());

  await page.evaluate((want) => {
    const button = [...document.querySelectorAll('#devsw button')]
      .find((b) => b.childNodes[0]?.textContent?.trim() === want);
    if (!button) throw new Error(`no device button labelled ${want}`);
    button.click();
  }, label);
  await page.waitForTimeout(1200);

  const now = await pressed();
  if (now !== label) throw new Error(`device is "${now}", asked for "${label}"`);

  await page.evaluate((want) => {
    const button = [...document.querySelectorAll('#phasesw button')]
      .find((b) => (b.textContent || '').trim().toLowerCase().startsWith(want));
    button?.click();
  }, phase);
  await page.waitForTimeout(900);
  return now;
}

/** Click a tab on the prototype's screen by its visible name. */
export async function openTab(page, name) {
  const ok = await page.evaluate((want) => {
    const button = [...document.querySelectorAll('.screen .tabs button')]
      .find((b) => (b.textContent || '').trim() === want);
    if (!button) return false;
    button.click();
    return true;
  }, name);
  if (!ok) throw new Error(`no tab named ${name} on the prototype screen`);
  await page.waitForTimeout(900);
  return true;
}
