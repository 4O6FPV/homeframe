/**
 * The setup wizard — FR-HA-1, FR-HA-8, FR-SEC-2, FR-P-6.
 *
 * Every one of these flows already existed as an API and had no screen, so the
 * only way to connect Home Assistant, point at Frigate or provision a panel was
 * to call the endpoints by hand. A system only its author can set up is not a
 * product, and an untested screen is how it becomes one again.
 *
 * The properties worth pinning are the ones a settings page gets wrong: that a
 * secret goes in and never comes back, that a panel token is shown once, and
 * that "saved" means something was actually reached.
 */

import { expect, test } from '@playwright/test';
import { BackendProcess, MockHaProcess } from './fixtures/server.mjs';
import { pinAfternoon } from './fixtures/clock.mjs';

let ha;
let backend;

const DASHBOARD = {
  id: 'kitchen',
  name: 'Kitchen',
  profile_id: 'pi-15in-1080p',
  pages: [{ id: 'home', name: 'Home', widgets: [] }],
};

test.beforeAll(async () => {
  ha = await new MockHaProcess().start();
  backend = await new BackendProcess().start(ha.wsBase);
  await backend.publishDashboard(DASHBOARD);
});

test.afterAll(async () => {
  backend?.stop();
  ha?.stop();
});

test.beforeEach(async ({ context }) => {
  await context.addCookies(backend.playwrightCookies());
});

/**
 * Navigation is the rail (#131).
 *
 * These tests predate it: they clicked a "Settings" button into a modal
 * tablist, and that door was demolished when every screen became a place on
 * the rail — so the whole file failed on unmodified code. Each test now names
 * the rail section its cards live in ("Your house" was split across
 * People & rooms, Alerts and Hidden entities), and the section lives in the
 * URL hash, which is why a reload lands back on the same screen rather than
 * on a default tab.
 */
async function openSection(page, label) {
  // The rail became the wall's pill tab row (`hda-tabs`); a tab's accessible
  // name can carry an attention count ("Panels 2"), so anchor at the start.
  await page.locator('.hda-tabs').getByRole('link', { name: new RegExp(`^${label}`) }).click();
  await expect(page.locator('.hda-pagehead h1')).toHaveText(label);
}

async function openSettings(page, section) {
  await pinAfternoon(page);
  await page.goto(`${backend.baseUrl}/admin`);
  await expect(page.getByRole('heading', { name: 'Dashboards' })).toBeVisible();
  await openSection(page, section);
}

/**
 * By heading, not by text. `hasText: 'Home Assistant'` also matches the MQTT
 * card, whose hint mentions Home Assistant — and a locator that quietly matches
 * two cards asserts against whichever comes first.
 */
const card = (page, title) =>
  page.locator('.hda-section').filter({
    has: page.getByRole('heading', { name: title, exact: true }),
  });

test('every settings screen is reachable from the rail, and back again', async ({ page }) => {
  await openSettings(page, 'Connections');
  await expect(card(page, 'Home Assistant')).toBeVisible();
  await expect(card(page, 'Frigate')).toBeVisible();
  await expect(card(page, 'MQTT broker')).toBeVisible();

  // Panels is a place of its own on the rail. Eleven cards in one column meant
  // reaching the broker involved scrolling past the people and the pictures;
  // the cost is that "settings is reachable" has to mean the sections are.
  await expect(page.locator('#panels')).toHaveCount(0);
  await openSection(page, 'Panels');
  await expect(page.locator('#panels')).toBeVisible();

  await openSection(page, 'Dashboards');
  await expect(page.getByRole('heading', { name: 'Dashboards' })).toBeVisible();
});

test('it shows the connected Home Assistant without showing the token', async ({ page }) => {
  await openSettings(page, 'Connections');
  const ha_ = card(page, 'Home Assistant');

  await expect(ha_).toContainText('Connected');
  // The address is not a secret and pre-filling it is the point. The token is,
  // and a settings page that renders it leaks it to anyone walking past.
  await expect(ha_.locator('input').first()).toHaveValue(/127\.0\.0\.1|localhost/);
  const token = ha_.locator('input[type="password"]');
  await expect(token).toHaveValue('');
  await expect(token).toHaveAttribute('placeholder', /•/);
});

test('testing a connection reports what it found (FR-HA-1)', async ({ page }) => {
  await openSettings(page, 'Connections');
  const ha_ = card(page, 'Home Assistant');

  await ha_.locator('input[type="password"]').fill('valid-long-lived-token');
  await ha_.getByRole('button', { name: 'Test' }).click();

  // The version is the evidence. "Saved" with nothing behind it is the state
  // that has you debugging a panel when the problem is a typo in a hostname.
  await expect(ha_.locator('.hda-status')).toContainText('2025.7.0');
});

test('a bad token fails loudly rather than saving quietly', async ({ page }) => {
  await openSettings(page, 'Connections');
  const ha_ = card(page, 'Home Assistant');

  await ha_.locator('input[type="password"]').fill('not-the-token');
  await ha_.getByRole('button', { name: 'Test' }).click();

  await expect(ha_.getByRole('alert')).toBeVisible();
});

test('discovery offers what it found, and says so when it finds nothing', async ({ page }) => {
  await openSettings(page, 'Connections');
  const ha_ = card(page, 'Home Assistant');

  await ha_.getByRole('button', { name: 'Find it' }).click();

  // The e2e runs in a container with no multicast route, so the honest answer
  // here is "nothing answered" — and that has to read as a fact with a usable
  // address field beside it, not as a failure (FR-HA-8's manual fallback).
  await expect(ha_.locator('.hda-status')).toContainText(
    /Found \d+ instance|Nothing answered/,
  );
  await expect(ha_.locator('input').first()).toBeEditable();
});

/**
 * The panels screen is sections now, not one card: the list (`#panels`), the
 * add form (`#add-panel`), the tablet form, the profiles. The token reveal is a
 * surface under the list with the URL as `kiosk-url`; the feedback line is the
 * `hda-status` of the section the action ran in.
 */
const panelsList = (page) => page.locator('#panels');
const addPanelForm = (page) => page.locator('#add-panel');

async function addPanel(page, id, name) {
  const form = addPanelForm(page);
  await form.getByLabel('Id').fill(id);
  await form.getByLabel('Name').fill(name);
  await form.getByRole('button', { name: 'Add panel' }).click();
}

test('a new panel shows its kiosk URL exactly once (FR-SEC-2)', async ({ page }) => {
  await openSettings(page, 'Panels');
  const panels = panelsList(page);

  await addPanel(page, 'bedroom', 'Bedroom panel');

  const url = panels.getByTestId('kiosk-url');
  await expect(url).toBeVisible();
  // `/panel`, not `/dashboards/<id>`: since #75 the kiosk URL names the glass
  // and the server resolves which board it gets — the token is the identity.
  await expect(url).toContainText('/panel?');
  await expect(url).toContainText('token=');

  // Dismissed, and not recoverable — the token is not stored anywhere it could
  // be read back from.
  await panels.getByRole('button', { name: 'Done' }).click();
  await expect(panels.getByTestId('kiosk-url')).toHaveCount(0);

  await page.reload();
  // The section lives in the URL hash, so the reload lands back on Panels.
  await expect(panelsList(page)).toContainText('Bedroom panel');
  await expect(panelsList(page).getByTestId('kiosk-url')).toHaveCount(0);
});

test('assigning a dashboard to a panel takes effect (FR-P-6)', async ({ page }) => {
  await openSettings(page, 'Panels');
  const panels = panelsList(page);

  await addPanel(page, 'hall', 'Hall panel');
  await expect(panels).toContainText('Hall panel');

  const row = panels.locator('tr', { hasText: 'Hall panel' });
  await row.locator('select').selectOption('kitchen');
  await expect(panels.locator('.hda-status').last()).toContainText('reassigned');

  // Persisted, not just reflected in the select.
  const state = await page.evaluate(async () =>
    (await (await fetch('/api/panels')).json()).panels.find((p) => p.id === 'hall'),
  );
  expect(state.dashboard_id).toBe('kitchen');
});

test('rotating a token issues a new one and invalidates the old (FR-SEC-2)', async ({ page }) => {
  await openSettings(page, 'Panels');
  const panels = panelsList(page);

  await addPanel(page, 'study', 'Study panel');
  const first = await panels.getByTestId('kiosk-url').textContent();
  await panels.getByRole('button', { name: 'Done' }).click();

  await panels.locator('tr', { hasText: 'Study panel' })
    .getByRole('button', { name: 'New token' }).click();
  // Rotation asks first, in the house's own dialog now rather than the
  // browser's — killing a wall's credential stopped being one unguarded
  // click. The test is the operator who means it.
  await page.getByRole('dialog').getByRole('button', { name: 'Issue new token' }).click();
  await expect(panels.getByTestId('kiosk-url')).toBeVisible();
  const second = await panels.getByTestId('kiosk-url').textContent();

  expect(second).not.toBe(first);
  await expect(panels.locator('.hda-status').last()).toContainText('no longer works');

  // And the old one really is dead, not merely superseded in the UI.
  //
  // `credentials: 'omit'` matters: this page holds an admin session, and the
  // runtime accepts *either* a panel token or a session. With the cookie
  // attached, a revoked token still gets a 200 and the assertion proves
  // nothing at all.
  const oldToken = new URL(first).searchParams.get('token');
  const status = await page.evaluate(
    async (token) =>
      (
        await fetch(`/dashboards/kitchen?token=${encodeURIComponent(token)}`, {
          credentials: 'omit',
        })
      ).status,
    oldToken,
  );
  expect(status).toBe(401);
});

test('revoking a token leaves the panel without one, after asking (FR-SEC-2)', async ({ page }) => {
  // The backend has taken DELETE /token since the model existed and no screen
  // offered it. Afterwards the row says so and the old token is dead.
  await openSettings(page, 'Panels');
  const panels = panelsList(page);

  await addPanel(page, 'porch', 'Porch panel');
  const issued = await panels.getByTestId('kiosk-url').textContent();
  await panels.getByRole('button', { name: 'Done' }).click();

  const row = panels.locator('tr', { hasText: 'Porch panel' });
  await row.getByRole('button', { name: 'Revoke token' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Revoke token' }).click();
  await expect(panels.locator('tr', { hasText: 'Porch panel' })).toContainText('no token');
  await expect(panels.locator('tr', { hasText: 'Porch panel' })
    .getByRole('button', { name: 'Revoke token' })).toHaveCount(0);

  const token = new URL(issued).searchParams.get('token');
  const status = await page.evaluate(
    async (t) => (await fetch(`/dashboards/kitchen?token=${encodeURIComponent(t)}`, { credentials: 'omit' })).status,
    token,
  );
  expect(status).toBe(401);
  const state = await page.evaluate(async () =>
    (await (await fetch('/api/panels')).json()).panels.find((p) => p.id === 'porch'),
  );
  expect(state.has_token).toBe(false);
});

test('an unreachable Frigate is reported, not swallowed', async ({ page }) => {
  await openSettings(page, 'Connections');
  const frigate = card(page, 'Frigate');

  await frigate.locator('input').first().fill('http://127.0.0.1:9');
  await frigate.getByRole('button', { name: 'Save' }).click();

  await expect(frigate.getByRole('alert')).toBeVisible();
});

test('an unreachable broker is reported, not swallowed', async ({ page }) => {
  await openSettings(page, 'Connections');
  const mqtt = card(page, 'MQTT broker');

  await mqtt.locator('input').first().fill('127.0.0.1');
  await mqtt.locator('input[type="number"]').fill('9');
  await mqtt.getByRole('button', { name: 'Save' }).click();

  // The endpoint saves and *then* dials, so it answers `ok: true` for a broker
  // that will never respond. Reporting that as success is the exact failure
  // this screen exists to prevent, so the UI reads `connected` instead.
  await expect(mqtt.getByRole('alert')).toBeVisible({ timeout: 30000 });
  await expect(mqtt.getByRole('alert')).toContainText('did not answer');
});

/**
 * People.
 *
 * The property that matters is that nobody types the household in: it arrives
 * from Home Assistant, and the screen's whole job is filling in the one thing
 * HA does not have.
 */
test('the household arrives from Home Assistant, asking for photos', async ({ page }) => {
  await openSettings(page, 'People & rooms');
  const people = card(page, 'People');
  await expect(people).toBeVisible();

  // Both `person.*` entities the mock house has, discovered rather than added.
  await expect(people.getByText('person.sam')).toBeVisible();
  await expect(people.getByText('person.alex')).toBeVisible();

  // And each says what it needs, rather than showing an empty circle.
  await expect(people.getByText('Upload a photo').first()).toBeVisible();
  await expect(people.getByText('No photo yet').first()).toBeVisible();
});

test('the framing control is disabled until there is something to frame', async ({ page }) => {
  // A zoom slider that does nothing is worse than no slider: it invites you to
  // drag it and then silently ignores you.
  await openSettings(page, 'People & rooms');
  const people = page.locator('#people');
  // The framer (and its zoom slider) opens from "Frame", which does not exist
  // until the person has a photo — the same contract, one control earlier:
  // nothing to frame, no framing control at all. The upload is what is offered.
  await expect(people.getByRole('button', { name: 'Frame' })).toHaveCount(0);
  await expect(people.getByText('Upload a photo').first()).toBeVisible();
});

test('every person field is labelled (WCAG 3.3.2)', async ({ page }) => {
  await openSettings(page, 'People & rooms');
  const people = card(page, 'People');
  // Wait for the household to arrive before counting.
  //
  // The card fetches its people, so counting inputs immediately races the
  // fetch and reads whatever half of the form has rendered. This was latent
  // while every card was on one long page — People had the render time of ten
  // other cards to finish in. Behind a tab it mounts on click and the test
  // outran it about half the time.
  await expect(people.getByText('person.sam')).toBeVisible();

  const inputs = people.locator('input:not([type=file])');
  const count = await inputs.count();
  expect(count).toBeGreaterThan(0);
  for (let i = 0; i < count; i += 1) {
    // `getByLabel` would find it by any means; this asserts the accessible
    // name exists at all, which is what a screen reader actually needs.
    const name = await inputs.nth(i).evaluate((node) => {
      const label = node.closest('label');
      return label?.textContent?.trim() ?? node.getAttribute('aria-label') ?? '';
    });
    expect(name, `input ${i} has no label`).not.toBe('');
  }
});

/**
 * Groups.
 *
 * The property that matters is the same one as People: the answer is already on
 * the screen. HA's areas describe the house, so the first action is accepting
 * the groups it implies rather than building them by hand.
 */
test('areas are offered as groups, and accepting them creates them', async ({ page }) => {
  await openSettings(page, 'People & rooms');
  // Suggestions are their own section beside Groups now, not a strip inside it.
  const suggested = page.locator('#suggested-groups');
  await expect(suggested).toBeVisible();

  // The mock house has a kitchen with more than one light in it.
  await expect(suggested.getByText(/suggest/)).toBeVisible();
  await suggested.getByRole('button', { name: 'Create them' }).click();

  await expect(page.getByText(/Created .* from your Home Assistant areas/)).toBeVisible();
  // And once created they are no longer offered — accepting is not repeatable.
  await expect(page.getByRole('button', { name: 'Create them' })).toHaveCount(0);
});

test('a group can be created by hand and named', async ({ page }) => {
  await openSettings(page, 'People & rooms');
  const groups = card(page, 'Groups');
  await groups.getByLabel('New group').fill('Porch lights');
  await groups.getByRole('button', { name: 'Create', exact: true }).click();
  await expect(groups.getByRole('textbox', { name: 'Name of Porch lights' })).toBeVisible();
});

test('an entity can be ignored, and says what that means', async ({ page }) => {
  // Home Assistant calls a car a media_player. The dock will happily put a
  // podcast playing on the driveway onto the kitchen wall.
  await openSettings(page, 'Hidden entities');
  const card = page.locator('#ignored');
  await expect(card).toBeVisible();
  await expect(card).toContainText('now-playing bar');
  // And it is explicit that placing a card is not overridden.
  await expect(card).toContainText('never hidden');
  await expect(card.getByText(/Nothing hidden/).first()).toBeVisible();
});

test('blind limits are offered with a default range', async ({ page }) => {
  await openSettings(page, 'People & rooms');
  const card = page.locator('#travel-limits');
  await expect(card).toBeVisible();
  // `open_cover` means fully and has nowhere to put a limit — the copy has to
  // say so, because it is the surprising part.
  await expect(card).toContainText('open all');
  await expect(card.getByLabel('Every blind — closed at')).toHaveValue('0');
  await expect(card.getByLabel('open at')).toHaveValue('100');
});

test('alerts arrive seeded, and the delay is offered in minutes', async ({ page }) => {
  // The seeded set is the whole point of "works on day one" — an alerts screen
  // that starts empty asks somebody to imagine what could go wrong in their
  // house, which is not a question anybody answers well from a blank form.
  await openSettings(page, 'Alerts');
  const card = page.locator('#alerts-rules');
  await expect(card).toBeVisible();
  await expect(card.locator('.hda-alerts-row')).not.toHaveCount(0);

  await card.locator('.hda-alerts-row', { hasText: 'Door unlocked' }).getByRole('button', { name: 'Edit' }).click();
  // Minutes, because nobody thinks about a door in seconds.
  await expect(card.locator('.hda-alerts-delay')).toContainText('minutes');
  await expect(card.locator('.hda-alerts-delay input')).toHaveValue('5');
});

test('an alert can be turned off without being deleted', async ({ page }) => {
  // A rule somebody turned off is a rule they may turn back on; hiding it
  // makes them recreate it from scratch instead.
  await openSettings(page, 'Alerts');
  const card = page.locator('#alerts-rules');
  const row = card.locator('.hda-alerts-row', { hasText: 'Lock jammed' });

  await row.locator('input[type="checkbox"]').uncheck();
  await expect(row).toHaveClass(/is-off/);
  await page.reload();
  // The hash keeps the section, so the reload lands back on Alerts.
  await expect(page.locator('.hda-alerts-row', { hasText: 'Lock jammed' })).toHaveClass(/is-off/);
});

/**
 * Provisioning had a backend and no door.
 *
 * Adding a screen still meant an SSH session, a script run by hand and a token
 * copied across — which is the whole thing the probe and installer were built
 * to delete. An endpoint nobody can reach is a feature nobody has.
 */
async function registerPanel(page, id) {
  // Through the API: registering a panel has its own tests, and doing it
  // through the form here would make this test fail for reasons that have
  // nothing to do with provisioning.
  await backend.createPanel(id, { name: id });
  await openSettings(page, 'Panels');
  await expect(page.getByRole('button', { name: 'Install agent' }).first()).toBeVisible();
}

test('a panel can be installed onto from here, once it has been looked at', async ({ page }) => {
  await registerPanel(page, 'installtarget');
  await page.getByRole('button', { name: 'Install agent' }).first().click();

  const form = page.getByTestId('provision');
  await expect(form).toBeVisible();

  // Install is refused until a probe has run. The install writes systemd units
  // and rewrites a kiosk launcher; doing that to a machine nobody has looked
  // at is how a working panel gets reconfigured wrongly.
  const install = form.getByRole('button', { name: 'Install', exact: true });
  await expect(install).toBeDisabled();

  await form.getByLabel('Address').fill('192.0.2.10');
  await form.getByLabel('User').fill('pi');
  await form.getByLabel('Password', { exact: true }).fill('hunter2');
  await expect(install).toBeDisabled();
});

test('the password never reaches the DOM as readable text', async ({ page }) => {
  // It is sent, used for one request and dropped on both ends. What it must
  // never be is sitting in the page for a screenshot or a bug report.
  await registerPanel(page, 'secrettarget');
  await page.getByRole('button', { name: 'Install agent' }).first().click();

  const form = page.getByTestId('provision');
  await form.getByLabel('Password', { exact: true }).fill('hunter2');

  await expect(form.getByLabel('Password', { exact: true })).toHaveAttribute('type', 'password');
  expect(await form.innerText()).not.toContain('hunter2');
});
