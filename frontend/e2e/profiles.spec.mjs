/**
 * The device-profiles editor, against the real backend.
 *
 * `max_band` and `diagonal_inches` existed in the model with no screen: the
 * ladder's cap and the number that makes a touch target a physical size were
 * editable only by PUTting raw JSON at `/api/profiles`. What these tests pin
 * is that the whole model is now reachable from the admin, that the standard
 * save contract holds (nothing to save until dirty), and that the backend's
 * refusal comes back onto the field it names rather than as a toast quoting
 * `body.grid.columns`.
 */

import { expect, test } from '@playwright/test';
import { BackendProcess, MockHaProcess } from './fixtures/server.mjs';
import { pinAfternoon } from './fixtures/clock.mjs';

let ha;
let backend;

test.beforeAll(async () => {
  ha = await new MockHaProcess().start();
  backend = await new BackendProcess().start(ha.wsBase);
});

test.afterAll(async () => {
  backend?.stop();
  ha?.stop();
});

test.beforeEach(async ({ context }) => {
  await context.addCookies(backend.playwrightCookies());
});

/** The rail's Panels section, where the screens — and their profiles — live. */
async function openPanels(page) {
  await pinAfternoon(page);
  await page.goto(`${backend.baseUrl}/admin#/panels`);
  // Anchored: the rail link's accessible name can carry a badge count, so a
  // bare text=Panels can match "Panels 2".
  await expect(page.getByRole('link', { name: /^Panels/ })).toBeVisible();
}

/** The Device profiles section — a `Section`, addressed by its id. */
const card = (page) => page.locator('#profiles');

test('the shipped presets are listed with what each one decides', async ({ page }) => {
  await openPanels(page);
  const profiles = card(page);
  await expect(profiles).toBeVisible();

  // The caution is on the card, not in a dialog: a profile edit reaches every
  // board on that profile, and the reader must know before touching a field.
  await expect(profiles).toContainText('every dashboard on that profile');

  // The ladder's facts, readable without opening anything: the 15" wall panel
  // is 8 columns and bands 1–3, the 5" is 3 columns and band 1 only.
  const wall = profiles.locator('tr', { hasText: 'pi-15in-1080p' });
  await expect(wall).toContainText('1920×1080');
  await expect(wall).toContainText('8 × 40px');
  await expect(wall).toContainText('1–3');

  const small = profiles.locator('tr', { hasText: 'small-5in' });
  await expect(small).toContainText('3 × 36px');
  await expect(small).toContainText('low');
});

test('nothing to save until the form is dirty', async ({ page }) => {
  await openPanels(page);
  const profiles = card(page);
  await profiles.locator('tr', { hasText: 'pi-15in-1080p' })
    .getByRole('button', { name: 'Edit' }).click();

  const editor = profiles.getByTestId('profile-editor');
  const save = editor.getByRole('button', { name: 'Save' });
  await expect(save).toBeDisabled();

  await editor.getByLabel('Columns').fill('5');
  await expect(save).toBeEnabled();

  // Typed back to what the record says: nothing to save again.
  await editor.getByLabel('Columns').fill('8');
  await expect(save).toBeDisabled();
});

test('max_band and the diagonal — the raw-API-only fields — save and persist', async ({ page }) => {
  await openPanels(page);
  const profiles = card(page);
  await profiles.locator('tr', { hasText: 'ipad' })
    .getByRole('button', { name: 'Edit' }).click();

  const editor = profiles.getByTestId('profile-editor');
  await editor.getByLabel('Renders').selectOption('3');
  await editor.getByLabel('Diagonal, inches').fill('12.9');
  await editor.getByRole('button', { name: 'Save' }).click();

  // The card reports the save and its reach, and the row shows the new facts.
  await expect(profiles).toContainText(/saved — \d+ panels? reloaded/);
  await expect(profiles.locator('tr', { hasText: 'ipad' })).toContainText('1–3');
  await expect(profiles.locator('tr', { hasText: 'ipad' })).toContainText('12.9″');

  // Persisted, not just reflected — the backend is the record.
  const stored = await page.evaluate(async () =>
    (await (await fetch('/api/profiles')).json()).profiles.find((p) => p.id === 'ipad'),
  );
  expect(stored.max_band).toBe(3);
  expect(stored.diagonal_inches).toBe(12.9);
});

test('a refused save lands on the field the backend names', async ({ page }) => {
  await openPanels(page);
  const profiles = card(page);
  await profiles.locator('tr', { hasText: 'iphone' })
    .getByRole('button', { name: 'Edit' }).click();

  const editor = profiles.getByTestId('profile-editor');
  // 9 is past the model's `le=4.0`; the number input hints at the range but
  // does not gate the save — the backend's answer does.
  await editor.getByLabel('Scale').fill('9');
  await editor.getByRole('button', { name: 'Save' }).click();

  // Inline, inside the Scale field's own label, in the server's words.
  const scaleField = editor.locator('label', { hasText: 'Scale' });
  await expect(scaleField).toContainText('less than or equal to 4');

  // Not saved: the record still says 1.
  const stored = await page.evaluate(async () =>
    (await (await fetch('/api/profiles')).json()).profiles.find((p) => p.id === 'iphone'),
  );
  expect(stored.scale).toBe(1.0);

  // And the editor is still open with the value there to fix — a refusal that
  // closes the form makes the user re-type everything to change one digit.
  await editor.getByLabel('Scale').fill('1.5');
  await editor.getByRole('button', { name: 'Save' }).click();
  await expect(profiles).toContainText(/saved — \d+ panels? reloaded/);
});
