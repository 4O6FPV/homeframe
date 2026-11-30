/**
 * What the PANEL showed — captured below the browser, on the panel itself.
 *
 * `screencast.mjs` is the same idea one layer up: it asks Chromium for the
 * frames its renderer produced. That covers layout, paint and the GPU, and it
 * found nothing in three of the four reported journeys. But it cannot see past
 * its own output. Everything after the renderer — cage, wlroots, the DRM page
 * flip, the panel's own scaler — is downstream of it, and a flash introduced
 * there would leave the renderer's frames perfectly clean while the wall
 * visibly misbehaved. Which is exactly the report I have.
 *
 * So this one runs `grim` against cage's Wayland socket on the panel, which
 * copies the composited output — the real picture, after everything. Measured
 * at ~27 frames a second on the kitchen Pi, enough to catch anything visible
 * for more than about 37ms. A single-frame blip can still slip between samples;
 * "it flashed a ton" should not.
 *
 * Frames are compared as PICTURES, not as file sizes. Each is reduced on the
 * panel to an 8x8 greyscale fingerprint, and a flash means the fingerprint
 * moved a long way and then came back to near where it started. This is the
 * correction the sibling probe needed: compressed size cannot tell "returned"
 * from "moved to somewhere else of similar density", and it duly reported a
 * board -> skeleton -> loaded-grid transition as a spike.
 *
 * Nothing is installed on the panel. The capture and reduction go over ssh on
 * stdin, and the panel keeps only thumbnails, which are fetched on demand.
 *
 * ONE THING THIS CANNOT SETTLE. `grim` copies an output buffer; DRM presents an
 * output buffer. They are not guaranteed to be the same one. So if two
 * consecutive captures hold two different pages, what is proven is that the
 * compositor was holding two pages at once — not, by itself, that both reached
 * the glass. It is a strong lead and it is the right layer to go and look at.
 * It is not a photograph of the wall. Say which of those you have.
 *
 *   node e2e/panelcast.mjs <host> <cdpPort> [scenario]
 *   node e2e/panelcast.mjs piuser@192.0.2.151 9223 tabs
 */
import { execFileSync, spawn } from 'node:child_process';
import { mkdirSync, writeFileSync } from 'node:fs';
import { chromium } from 'playwright';
import { makeScenarios } from './scenarios.mjs';

const host = process.argv[2] ?? 'piuser@192.0.2.151';
const port = process.argv[3] ?? '9223';
const wanted = process.argv[4] ?? 'all';

const KEY = `${process.env.HOME}/.ssh/hadash_pi`;
const OUT = `${process.env.CLAUDE_JOB_DIR ?? '/tmp'}/tmp/panelframes`;
const SHM = '/dev/shm/hdcast';
/* cage runs as its own user, so the socket is under that user's runtime dir
 * rather than the login user's — the first attempt looked in the wrong one and
 * concluded there was no compositor to talk to. */
const AS = 'sudo -u hadash XDG_RUNTIME_DIR=/run/user/999 WAYLAND_DISPLAY=wayland-0';

mkdirSync(OUT, { recursive: true });

const ssh = (script, opts = {}) => execFileSync(
  'ssh', ['-i', KEY, '-o', 'ConnectTimeout=8', host, 'bash -s'],
  { input: script, encoding: 'utf8', maxBuffer: 64 << 20, ...opts },
);

/** Reduce every captured frame to a fingerprint, then throw the big ones away. */
const REDUCE = `
python3 - <<'PY'
import glob, json, os
from PIL import Image
rows = []
for path in sorted(glob.glob('${SHM}/*.ppm')):
    ms = int(os.path.basename(path).split('.')[0])
    try:
        im = Image.open(path)
    except Exception:
        continue
    # The fingerprint: what the picture looks like, coarsely. Two frames of the
    # same screen agree closely; two different screens do not, even when they
    # happen to compress to the same number of bytes.
    fp = list(im.convert('L').resize((8, 8), Image.BILINEAR).getdata())
    im.convert('RGB').resize((320, 180), Image.BILINEAR).save(
        path.replace('.ppm', '.jpg'), quality=70)
    os.remove(path)
    rows.append({'ms': ms, 'fp': fp})
print(json.dumps(rows))
PY
`;

/**
 * How far the panel's clock is ahead of ours, in milliseconds.
 *
 * Frames are named by the panel's own `date`, notes by ours, and the first run
 * printed the two on one timeline as though they agreed. They did not, and a
 * flash was reported ~1.5s away from the tap that caused it — which is the
 * difference between "the page change did this" and "something else did".
 * Halving the round trip assumes a symmetric link; on a LAN that is worth a
 * millisecond or two, far below what is being measured.
 */
function clockSkew() {
  const before = Date.now();
  const remote = Number(ssh('date +%s%3N').trim());
  const rtt = Date.now() - before;
  return Math.round(remote - (before + rtt / 2));
}

async function record(name, drive, page, skew) {
  /* World-writable on purpose: the directory is made by the login user and
   * written by the compositor's user, and the first run produced zero frames
   * because grim could not create a file in a directory it did not own. */
  ssh(`rm -rf ${SHM}; mkdir -p ${SHM}; chmod 777 ${SHM}`);

  // Capture runs on the panel for a fixed window while the scenario is driven
  // from here. Detached, so the local side is not waiting on it.
  const capture = spawn('ssh', ['-i', KEY, '-o', 'ConnectTimeout=8', host, 'bash -s'], {
    stdio: ['pipe', 'ignore', 'ignore'],
  });
  /* Stopped by removing a sentinel, not by pkill: a pattern kill here would be
   * matching on `grim`, and the panel's own agent may be taking screenshots for
   * reasons of its own. The 40s ceiling is only a backstop against an ssh that
   * dies without cleaning up. */
  ssh(`touch ${SHM}/.go`);
  capture.stdin.end(
    `${AS} bash -c 'end=$(( $(date +%s) + 40 ));`
    + ` while [ -f ${SHM}/.go ] && [ $(date +%s) -lt $end ]; do`
    + ` grim -t ppm ${SHM}/$(date +%s%3N).ppm 2>/dev/null || true; done'\n`,
  );

  await page.waitForTimeout(1500);          // let the capture loop spin up
  const notes = [];
  const t0 = Date.now();
  const note = (line) => { notes.push({ at: Date.now(), line }); };
  await drive(note);
  await page.waitForTimeout(800);

  ssh(`rm -f ${SHM}/.go`);
  await page.waitForTimeout(400);          // let the loop notice and exit
  const frames = JSON.parse(ssh(REDUCE) || '[]');

  console.log(`\n=== ${name} on the glass — ${frames.length} frames`);
  for (const n of notes) console.log(`    +${String(n.at - t0).padStart(5)}ms  ${n.line}`);
  if (frames.length < 3) {
    console.log('    TOO FEW FRAMES — this run measured nothing');
    return;
  }

  const gaps = frames.slice(1).map((f, i) => f.ms - frames[i].ms).sort((a, b) => a - b);
  console.log(`    frame gaps: median ${gaps[Math.floor(gaps.length / 2)]}ms,`
    + ` worst ${gaps[gaps.length - 1]}ms`);

  /* Distance between two pictures: mean absolute difference per cell, 0-255. */
  const dist = (a, b) => a.reduce((sum, v, i) => sum + Math.abs(v - b[i]), 0) / a.length;

  const spikes = [];
  for (let i = 1; i < frames.length - 1; i += 1) {
    const out = dist(frames[i - 1].fp, frames[i].fp);
    const back = dist(frames[i].fp, frames[i + 1].fp);
    const net = dist(frames[i - 1].fp, frames[i + 1].fp);
    // Went a long way, came a long way back, and ended up where it started.
    // `net` is the test the size-based probe could not make.
    if (out > 12 && back > 12 && net < 4) {
      // Reported on the SAME clock as the notes above, so a flash can be read
      // against the tap that preceded it.
      spikes.push({ i, ms: frames[i].ms - skew - t0, out: out.toFixed(1) });
    }
  }
  console.log(`    FLASHES (out and back to the same picture): ${spikes.length}`);
  for (const s of spikes.slice(0, 10)) {
    console.log(`      +${String(s.ms).padStart(5)}ms  moved ${s.out}/255 and returned`);
  }

  for (const s of spikes.slice(0, 6)) {
    for (const [tag, idx] of [['before', s.i - 1], ['flash', s.i], ['after', s.i + 1]]) {
      const f = frames[idx];
      if (!f) continue;
      const b64 = ssh(`base64 -w0 ${SHM}/${f.ms}.jpg 2>/dev/null || true`).trim();
      if (b64) writeFileSync(`${OUT}/${name}-${s.ms}-${tag}.jpg`, Buffer.from(b64, 'base64'));
    }
  }
  ssh(`rm -rf ${SHM}`);
}

const browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
const context = browser.contexts()[0];
const page = context.pages().find((p) => p.url().includes('/dashboards/'))
  ?? context.pages()[0];
const cdp = await context.newCDPSession(page);
const SCENARIOS = makeScenarios(page, cdp);

await page.mouse.click(5, 5);           // wake; never part of a measurement
await page.waitForTimeout(1500);

const skew = clockSkew();
console.log(`panel clock is ${skew >= 0 ? '+' : ''}${skew}ms against ours`);

for (const [name, drive] of Object.entries(SCENARIOS)) {
  if (wanted !== 'all' && wanted !== name) continue;
  await record(name, drive, page, skew);
  await page.waitForTimeout(1200);
}

await browser.close();
