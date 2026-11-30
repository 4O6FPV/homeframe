/**
 * From the finger, how long until the wall stops changing — measured on glass.
 *
 * Every latency number in this directory so far has been a DOM proxy:
 * pointerdown to the first rAF after the first mutation. It does not correlate
 * with any traced phase (the fastest transition recorded 46ms of Layout, a
 * slower one 8ms), so it has been a poor thing to optimise against.
 *
 * This measures what a person actually experiences. It captures the panel's own
 * compositor output through `grim` over ssh, taps, and then reports:
 *
 *   first change   how long before anything at all happens — the "did it hear
 *                  me" number, and the one an iPad wins on
 *   settled        the last frame that still differed from the final picture
 *   distinct       how many different pictures appeared in between; more than
 *                  two means the screen changed its mind on the way, which is
 *                  the "things jumping around" complaint
 *
 * Frames are compared as 8x8 greyscale fingerprints, so "different" is a fact
 * about the picture rather than about a byte count.
 *
 *   node settle.mjs <host> <cdpPort> <from> <to> [runs]
 */
import { execFileSync, spawn } from 'node:child_process';
import { mkdirSync, writeFileSync } from 'node:fs';
import { chromium } from 'playwright';

const host = process.argv[2] ?? 'piuser@192.0.2.151';
const port = process.argv[3] ?? '9223';
const from = process.argv[4] ?? 'cameras';
const to = process.argv[5] ?? 'media';
const runs = Number(process.argv[6] ?? 4);

const KEY = `${process.env.HOME}/.ssh/hadash_pi`;
const SHM = '/dev/shm/hdsettle';
const AS = 'sudo -u hadash XDG_RUNTIME_DIR=/run/user/999 WAYLAND_DISPLAY=wayland-0';

const ssh = (script) => execFileSync(
  'ssh', ['-i', KEY, '-o', 'ConnectTimeout=8', host, 'bash -s'],
  { input: script, encoding: 'utf8', maxBuffer: 64 << 20 },
);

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
    im.convert('RGB').resize((480, 270), Image.BILINEAR).save(
        path.replace('.ppm', '.jpg'), quality=72)
    rows.append({'ms': ms, 'fp': list(im.convert('L').resize((8, 8), Image.BILINEAR).getdata())})
    os.remove(path)
print(json.dumps(rows))
PY
`;

const OUT = `${process.env.CLAUDE_JOB_DIR ?? '/tmp'}/tmp/settleframes`;
mkdirSync(OUT, { recursive: true });

const browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
const context = browser.contexts()[0];
const page = context.pages().find((p) => p.url().includes('/dashboards/'))
  ?? context.pages()[0];
const cdp = await context.newCDPSession(page);

const tap = async (id) => {
  const at = await page.evaluate((sel) => {
    const node = document.querySelector(sel);
    if (!node) return null;
    const box = node.getBoundingClientRect();
    return [Math.round(box.x + box.width / 2), Math.round(box.y + box.height / 2)];
  }, `.hd-tabs__tab[data-page-id="${id}"]`);
  if (!at) throw new Error(`no tab ${id}`);
  await cdp.send('Input.dispatchTouchEvent', {
    type: 'touchStart',
    touchPoints: [{ x: at[0], y: at[1], radiusX: 8, radiusY: 8, force: 1 }],
  });
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
};

/* Panel clock vs ours, so the tap and the frames share a timeline. Halving the
 * round trip assumes a symmetric LAN link, worth a millisecond or two. */
const before = Date.now();
const remote = Number(ssh('date +%s%3N').trim());
const skew = Math.round(remote - (before + (Date.now() - before) / 2));

const dist = (a, b) => a.reduce((s, v, i) => s + Math.abs(v - b[i]), 0) / a.length;

/* `all` sweeps every ordered pair, which is the only way to know the panel is
 * clean rather than that one transition is. A pair showing more than two
 * distinct pictures is a page that arrives in stages. */
const PAGES = ['home', 'media', 'house', 'cameras'];
const pairs = from === 'all'
  ? PAGES.flatMap((a) => PAGES.filter((b) => b !== a).map((b) => [a, b]))
  : [[from, to]];
const sweep = [];

for (const [pairFrom, pairTo] of pairs) {
const results = [];

for (let run = 0; run < runs; run += 1) {
  await tap(pairFrom);
  await page.waitForTimeout(2600);

  ssh(`rm -rf ${SHM}; mkdir -p ${SHM}; chmod 777 ${SHM}; touch ${SHM}/.go`);
  const capture = spawn('ssh', ['-i', KEY, '-o', 'ConnectTimeout=8', host, 'bash -s'],
    { stdio: ['pipe', 'ignore', 'ignore'] });
  capture.stdin.end(
    `${AS} bash -c 'end=$(( $(date +%s) + 12 ));`
    + ` while [ -f ${SHM}/.go ] && [ $(date +%s) -lt $end ]; do`
    + ` grim -t ppm ${SHM}/$(date +%s%3N).ppm 2>/dev/null || true; done'\n`,
  );
  await page.waitForTimeout(1400);          // let the capture loop spin up

  const tapAt = Date.now();
  await tap(pairTo);
  await page.waitForTimeout(3000);

  ssh(`rm -f ${SHM}/.go`);
  await page.waitForTimeout(400);
  const frames = JSON.parse(ssh(REDUCE) || '[]');
  if (frames.length < 5) { console.log(`  run ${run}: only ${frames.length} frames — skipped`); continue; }

  const at = (f) => f.ms - skew - tapAt;          // ms relative to the tap
  const after = frames.filter((f) => at(f) >= -200);
  const settledPicture = after[after.length - 1].fp;

  let firstChange = null;
  let lastDiffer = null;
  const distinct = [];
  for (const f of after) {
    if (at(f) < 0) continue;
    if (firstChange === null && distinct.length === 0) {
      // Establish the pre-tap picture from the last frame before the tap.
      const pre = after.find((x) => at(x) < 0) ?? after[0];
      if (dist(pre.fp, f.fp) > 6) firstChange = at(f);
    }
    if (dist(f.fp, settledPicture) > 6) lastDiffer = at(f);
    if (!distinct.some((d) => dist(d.fp, f.fp) <= 6)) distinct.push(f);
  }
  /* Write each distinct picture out in order. Three where a clean swap needs
   * two means an intermediate state exists, and the only way to know what it
   * is, is to look at it. */
  for (let d = 0; d < distinct.length; d += 1) {
    const b64 = ssh(`base64 -w0 ${SHM}/${distinct[d].ms}.jpg 2>/dev/null || true`).trim();
    if (b64) writeFileSync(`${OUT}/${pairFrom}-${pairTo}-r${run}-${d}-at${at(distinct[d])}ms.jpg`, Buffer.from(b64, 'base64'));
  }
  results.push({
    firstChange,
    settled: lastDiffer === null ? 0 : lastDiffer,
    distinct: distinct.length,
    frames: after.length,
  });
  console.log(`  run ${run}: first change ${firstChange ?? '-'}ms,`
    + ` settled ${lastDiffer ?? 0}ms, ${distinct.length} distinct pictures`);
}

const med = (key) => {
  const v = results.map((r) => r[key]).filter((x) => typeof x === 'number').sort((a, b) => a - b);
  return v.length ? v[Math.floor(v.length / 2)] : null;
};
sweep.push({
  pair: `${pairFrom} -> ${pairTo}`,
  first: med('firstChange'),
  settled: med('settled'),
  distinct: med('distinct'),
});
console.log(`  ${pairFrom} -> ${pairTo}: first ${med('firstChange') ?? '-'}ms,`
  + ` settled ${med('settled') ?? '-'}ms, ${med('distinct') ?? '-'} pictures`);
}

ssh(`rm -rf ${SHM}`);
console.log(`\n=== every ordered pair on the glass, ${runs} runs each`);
console.log('transition            first  settled  pictures');
for (const r of sweep.sort((a, b) => (b.distinct ?? 0) - (a.distinct ?? 0))) {
  const flag = (r.distinct ?? 0) > 2 ? '  <- arrives in stages' : '';
  console.log(`  ${r.pair.padEnd(20)} ${String(r.first ?? '-').padStart(5)}  `
    + `${String(r.settled ?? '-').padStart(7)}  ${String(r.distinct ?? '-').padStart(8)}${flag}`);
}
await browser.close();
