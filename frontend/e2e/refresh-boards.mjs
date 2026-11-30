/**
 * Are the e2e board fixtures still the boards on the wall?
 *
 * `e2e/fixtures/boards/*.json` claims to be the real house boards, and
 * board-fit, chrome-band and shoot-board measure *those*. They drift: every
 * one differed from the published store by 2026-08-07, and a blank-glance bug
 * on the tablet was invisible to board-fit precisely because the fixture's
 * glances were empty for a different reason. A green board-fit over a stale
 * fixture is a statement about last month's board.
 *
 * This reads each fixture's live counterpart out of the running container
 * (read-only: `docker exec … cat`) and diffs the two with the volatile fields
 * removed. Exit 1 on drift, naming what moved; `--write` copies the live
 * board over the fixture so the next board-fit run measures the wall.
 *
 *   node e2e/refresh-boards.mjs            # report drift
 *   node e2e/refresh-boards.mjs --write    # refresh the fixtures
 *
 * Needs the container on this host. A board with no published copy is
 * reported, not treated as drift — a fixture can outlive a board on purpose.
 */
import { execFileSync } from 'node:child_process';
import { readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const BOARDS = join(here, 'fixtures', 'boards');
const CONTAINER = process.env.HOMEFRAME_CONTAINER ?? 'homeframe';
const LIVE_DIR = '/data/store/dashboards_published';
const write = process.argv.includes('--write');

// Bumped by every save and every publish; a difference here is not drift.
const VOLATILE = new Set(['revision', 'updated_at', 'published_at']);

function normalized(board) {
  return JSON.stringify(
    board,
    (key, value) => (VOLATILE.has(key) ? undefined : value),
    2,
  );
}

function live(id) {
  try {
    return execFileSync('docker', ['exec', CONTAINER, 'cat', `${LIVE_DIR}/${id}.json`], {
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'pipe'],
    });
  } catch (error) {
    if (/No such file/.test(String(error.stderr))) return null;
    throw new Error(`docker exec ${CONTAINER} failed: ${String(error.stderr || error).trim()}`);
  }
}

/** The top-level keys and pages that differ, so the report says what moved. */
function whatMoved(fixture, current) {
  const moved = [];
  const keys = new Set([...Object.keys(fixture), ...Object.keys(current)]);
  for (const key of keys) {
    if (VOLATILE.has(key)) continue;
    const a = JSON.stringify(fixture[key] ?? null);
    const b = JSON.stringify(current[key] ?? null);
    if (a === b) continue;
    if (key === 'pages') {
      const fixturePages = new Map((fixture.pages ?? []).map((p) => [p.id, p]));
      const livePages = new Map((current.pages ?? []).map((p) => [p.id, p]));
      for (const id of new Set([...fixturePages.keys(), ...livePages.keys()])) {
        const fp = fixturePages.get(id);
        const lp = livePages.get(id);
        if (!fp) moved.push(`pages.${id}: only live`);
        else if (!lp) moved.push(`pages.${id}: only in fixture`);
        else if (JSON.stringify(fp) !== JSON.stringify(lp)) {
          moved.push(`pages.${id}: ${fp.widgets?.length ?? 0} → ${lp.widgets?.length ?? 0} widgets`);
        }
      }
    } else if (!(key in fixture)) moved.push(`${key}: only live`);
    else if (!(key in current)) moved.push(`${key}: only in fixture`);
    else moved.push(`${key}: differs`);
  }
  return moved;
}

let drifted = 0;
let refreshed = 0;
const fixtures = readdirSync(BOARDS).filter((name) => name.endsWith('.json'));
for (const name of fixtures) {
  const path = join(BOARDS, name);
  const fixture = JSON.parse(readFileSync(path, 'utf8'));
  const raw = live(fixture.id);
  if (raw === null) {
    console.log(`${fixture.id.padEnd(12)} no published board in ${CONTAINER}:${LIVE_DIR}`);
    continue;
  }
  const current = JSON.parse(raw);
  if (normalized(fixture) === normalized(current)) {
    console.log(`${fixture.id.padEnd(12)} matches the wall`);
    continue;
  }
  drifted += 1;
  console.log(`${fixture.id.padEnd(12)} DRIFT`);
  for (const line of whatMoved(fixture, current)) console.log(`    ${line}`);
  if (write) {
    writeFileSync(path, `${JSON.stringify(current, null, 2)}\n`);
    refreshed += 1;
    console.log('    refreshed from the wall');
  }
}

console.log(
  `${fixtures.length} fixtures examined, ${drifted} drifted${write ? `, ${refreshed} refreshed` : ''}`,
);
if (drifted && !write) {
  console.error('board fixtures have drifted from the published boards; run with --write to refresh');
  process.exit(1);
}
