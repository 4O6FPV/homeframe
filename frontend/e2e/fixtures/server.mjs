/**
 * Boots a real backend + mock HA for end-to-end tests.
 *
 * The whole stack runs for real: uvicorn serving the built runtime, the
 * backend's single HA WebSocket pointed at the scripted mock, and a browser
 * loading `/dashboards/<id>`. Only Home Assistant is a double — which is the
 * point: drive deterministic state changes without touching a live house.
 */

import { spawn } from 'node:child_process';
import { createServer } from 'node:net';
import { mkdtempSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';

const BACKEND_DIR = resolve(import.meta.dirname, '../../../backend');
const PYTHON = join(BACKEND_DIR, '.venv/bin/python');

export const ADMIN_USER = 'e2e';
export const ADMIN_PASSWORD = 'an-e2e-password-long-enough';

/** A port the kernel says is free, released immediately before we claim it. */
function freePort() {
  return new Promise((resolve, reject) => {
    const probe = createServer();
    probe.unref();
    probe.on('error', reject);
    probe.listen(0, '127.0.0.1', () => {
      const { port } = probe.address();
      probe.close(() => resolve(port));
    });
  });
}

async function waitFor(check, { timeoutMs = 30000, label = 'condition' } = {}) {
  const deadline = Date.now() + timeoutMs;
  let lastError;
  while (Date.now() < deadline) {
    try {
      if (await check()) return;
    } catch (error) {
      lastError = error;
    }
    await new Promise((r) => setTimeout(r, 150));
  }
  throw new Error(`Timed out waiting for ${label}: ${lastError ?? 'no result'}`);
}

/** Runs the mock HA in its own Python process so the test can drive it. */
export class MockHaProcess {
  /**
   * `seed` is a list of `{entity_id, state, attributes, area_id?}` rows placed
   * in the house — registry and state table both — before the backend ever
   * connects. Use it for entities the default house does not ship and a
   * board does not name (a media player the dock should find on its own, a
   * person the resting screen needs); see the note at the top of
   * mock_ha_server.py for why `setState` alone is not enough.
   */
  async start({ seed = null } = {}) {
    const env = { ...process.env };
    if (seed) {
      this.seedDir = mkdtempSync(join(tmpdir(), 'homeframe-seed-'));
      const path = join(this.seedDir, 'seed.json');
      writeFileSync(path, JSON.stringify(seed));
      env.HOMEFRAME_E2E_SEED = path;
    }
    this.process = spawn(
      PYTHON,
      ['-u', resolve(import.meta.dirname, 'mock_ha_server.py')],
      { cwd: BACKEND_DIR, stdio: ['ignore', 'pipe', 'inherit'], env },
    );

    const ports = await new Promise((resolvePorts, reject) => {
      let buffer = '';
      const timer = setTimeout(() => reject(new Error('mock HA did not report a port')), 20000);
      this.process.stdout.on('data', (chunk) => {
        buffer += chunk.toString();
        const match = buffer.match(/HA_PORT=(\d+) CONTROL_PORT=(\d+)/);
        if (match) {
          clearTimeout(timer);
          resolvePorts({ ws: Number(match[1]), control: Number(match[2]) });
        }
      });
      this.process.on('exit', (code) => reject(new Error(`mock HA exited: ${code}`)));
    });

    this.port = ports.ws;
    this.controlUrl = `http://127.0.0.1:${ports.control}`;
    return this;
  }

  get wsBase() {
    return `http://127.0.0.1:${this.port}`;
  }

  /** Drive a state change in the fake house. */
  async setState(entityId, state, attributes = null) {
    const response = await fetch(`${this.controlUrl}/set_state`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ entity_id: entityId, state, attributes }),
    });
    if (!response.ok) throw new Error(`set_state failed: ${response.status}`);
  }

  /**
   * Put entities in the house after it is up: registry and state, then a
   * registry event. The backend resyncs a second later and a panel reads its
   * scope when it connects, so call this before the page opens and give it
   * that second. Returns the ids that were new to the registry.
   */
  async seed(entities) {
    const response = await fetch(`${this.controlUrl}/seed`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ entities }),
    });
    if (!response.ok) throw new Error(`seed failed: ${response.status}`);
    return (await response.json()).registered;
  }

  /** Every service call the backend has forwarded. */
  async serviceCalls() {
    const response = await fetch(`${this.controlUrl}/service_calls`);
    return response.json();
  }

  async reset() {
    await fetch(`${this.controlUrl}/reset`, { method: 'POST' });
  }

  /** Base URL of the mock Frigate running alongside. */
  async frigateUrl() {
    const response = await fetch(`${this.controlUrl}/frigate_url`);
    return (await response.json()).base_url;
  }

  /** Stream accounting, for the NFR-3 cap assertions. */
  async frigateState() {
    return (await fetch(`${this.controlUrl}/frigate_state`)).json();
  }

  async frigateFault(fault) {
    await fetch(`${this.controlUrl}/frigate_fault`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(fault),
    });
  }

  stop() {
    this.process?.kill('SIGTERM');
    if (this.seedDir) rmSync(this.seedDir, { recursive: true, force: true });
  }
}

export class BackendProcess {
  async start(haBaseUrl) {
    this.dataDir = mkdtempSync(join(tmpdir(), 'homeframe-e2e-'));
    // Asked for from the kernel rather than guessed.
    //
    // `8100 + random(400)` collides often enough that, across seven spec files
    // each booting a backend, roughly one run in three failed — and always on a
    // *different* test, because the loser is whichever process started second.
    // A suite that fails somewhere new each time is one nobody reads.
    this.port = await freePort();

    this.process = spawn(PYTHON, ['-m', 'homeframe'], {
      cwd: BACKEND_DIR,
      stdio: ['ignore', 'pipe', 'inherit'],
      env: {
        ...process.env,
        HOMEFRAME_DATA_DIR: this.dataDir,
        HOMEFRAME_PORT: String(this.port),
        HOMEFRAME_HOST: '127.0.0.1',
        HOMEFRAME_LOG_FORMAT: 'console',
        HOMEFRAME_LOG_LEVEL: 'warning',
      },
    });

    await waitFor(
      async () => (await fetch(`${this.baseUrl}/healthz`)).ok,
      { label: 'backend /healthz' },
    );

    await this.setup(haBaseUrl);
    return this;
  }

  get baseUrl() {
    return `http://127.0.0.1:${this.port}`;
  }

  /** Create the admin and connect HA, returning the session cookies. */
  async setup(haBaseUrl) {
    const created = await fetch(`${this.baseUrl}/api/setup/admin`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        username: ADMIN_USER,
        display_name: 'E2E',
        password: ADMIN_PASSWORD,
      }),
    });
    if (!created.ok) throw new Error(`setup/admin failed: ${created.status}`);

    this.cookies = created.headers.getSetCookie().map((raw) => raw.split(';')[0]).join('; ');
    this.csrfToken = (await created.json()).csrf_token;

    const connected = await this.api('POST', '/api/setup/ha', {
      base_url: haBaseUrl,
      token: 'valid-long-lived-token',
    });
    if (!connected.ok) {
      throw new Error(`setup/ha failed: ${connected.status} ${await connected.text()}`);
    }
  }

  api(method, path, body) {
    return fetch(`${this.baseUrl}${path}`, {
      method,
      headers: {
        'Content-Type': 'application/json',
        Cookie: this.cookies,
        'X-CSRF-Token': this.csrfToken,
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  }

  async configureFrigate(baseUrl) {
    const response = await this.api('POST', '/api/frigate/config', { base_url: baseUrl });
    if (!response.ok) throw new Error(`frigate config failed: ${await response.text()}`);
    return response.json();
  }

  async publishDashboard(dashboard) {
    const saved = await this.api('PUT', `/api/dashboards/${dashboard.id}`, dashboard);
    if (!saved.ok) throw new Error(`save failed: ${await saved.text()}`);
    const published = await this.api('POST', `/api/dashboards/${dashboard.id}/publish`);
    if (!published.ok) throw new Error(`publish failed: ${await published.text()}`);
  }

  /**
   * Register a panel and mint its device token (FR-SEC-2 / FR-P-6).
   *
   * Returns the token, which is what makes the panel's WebSocket eligible for
   * directives — an admin session can view a dashboard but is not a panel, so
   * the directive bus has nowhere to send to.
   */
  async createPanel(id, { name = id, roomId = null, dashboardId = null } = {}) {
    const created = await this.api('POST', '/api/panels', {
      id,
      name,
      room_id: roomId,
      dashboard_id: dashboardId,
      default_dashboard_id: dashboardId,
    });
    if (!created.ok && created.status !== 409) {
      throw new Error(`panel create failed: ${await created.text()}`);
    }
    const minted = await this.api('POST', `/api/panels/${id}/token`);
    if (!minted.ok) throw new Error(`token mint failed: ${await minted.text()}`);
    return (await minted.json()).token;
  }

  async saveRoom(id, { name = id, occupancySources = [] } = {}) {
    const saved = await this.api('PUT', `/api/rooms/${id}`, {
      id,
      name,
      occupancy_sources: occupancySources,
    });
    if (!saved.ok) throw new Error(`room save failed: ${await saved.text()}`);
  }

  async saveRule(rule) {
    const saved = await this.api('PUT', `/api/rules/${rule.id}`, rule);
    if (!saved.ok) throw new Error(`rule save failed: ${await saved.text()}`);
  }

  /** Cookies in the shape Playwright's context wants. */
  /**
   * Edit one seeded alert rule, through the API that owns it.
   *
   * The rules are data — editable, excludable, deletable by contract — so
   * turning the panel rule's ten-minute flap filter down to zero for a test
   * is configuration and not a stub. `PUT /api/alerts/<id>` replaces the
   * whole rule, so the current one is read back first and patched.
   */
  async setAlertRule(ruleId, patch) {
    const listed = await this.api('GET', '/api/alerts');
    if (!listed.ok) throw new Error(`alerts list failed: ${await listed.text()}`);
    const current = (await listed.json()).alerts.find((rule) => rule.id === ruleId);
    if (!current) throw new Error(`no alert rule ${ruleId} to edit`);
    const body = { ...current, ...patch };
    delete body.id;
    delete body.schema_version;
    const saved = await this.api('PUT', `/api/alerts/${ruleId}`, body);
    if (!saved.ok) throw new Error(`alert rule save failed: ${await saved.text()}`);
    return saved.json();
  }

  /**
   * Where the backend actually wrote a panel's record.
   *
   * Found rather than composed: the collection name and the store directory
   * are the backend's (`models/panel.py`, `core/settings.py`), and a spec that
   * spelled either out here would keep passing after the backend moved them
   * and stop meaning anything.
   */
  _panelRecordPath(id) {
    const walk = (dir) => {
      for (const entry of readdirSync(dir)) {
        const path = join(dir, entry);
        if (statSync(path).isDirectory()) {
          const found = walk(path);
          if (found) return found;
        } else if (entry === `${id}.json` && dir.endsWith('panels')) {
          return path;
        }
      }
      return null;
    };
    const found = walk(this.dataDir);
    if (!found) throw new Error(`no stored record for panel ${id}`);
    return found;
  }

  /**
   * Make a registered panel report as dark, deterministically.
   *
   * `liveness_seen` is `agent_last_seen or last_seen` (models/panel.py) and it
   * is the KEEPER's clock — the agent's report, the Fully bridge's poll —
   * never the browser's. Ageing it past the 90s threshold is the only honest
   * way to produce the state: there is no endpoint that declares a panel
   * offline, and inventing one would be a backdoor the live house does not
   * have.
   *
   * Written straight to the record because `JsonStore.get` reads from disk on
   * every call (`storage/json_store.py`) — there is no in-memory cache to
   * invalidate and no restart to wait for. `schema_version` is left exactly as
   * the backend wrote it so no migration fires on the next read.
   */
  markPanelOffline(id, { secondsAgo = 3600 } = {}) {
    const path = this._panelRecordPath(id);
    const record = JSON.parse(readFileSync(path, 'utf8'));
    record.agent_last_seen = new Date(Date.now() - secondsAgo * 1000).toISOString();
    writeFileSync(path, JSON.stringify(record));
    return path;
  }

  playwrightCookies() {
    return this.cookies.split('; ').map((pair) => {
      const [name, ...rest] = pair.split('=');
      return {
        name,
        value: rest.join('='),
        domain: '127.0.0.1',
        path: '/',
      };
    });
  }

  stop() {
    this.process?.kill('SIGTERM');
    if (this.dataDir) rmSync(this.dataDir, { recursive: true, force: true });
  }
}
