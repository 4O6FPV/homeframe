/**
 * The resting clock on the glass, frame by frame — the arbiter.
 *
 * Every DOM-side measurement of the kitchen's minute flash has been a proxy.
 * The picture on the glass is the thing the owner sees, and on 2026-09-15 a
 * grim crop of the ambient clock at ~22fps across 12:06:00 showed it plainly:
 * "12:05pm" (A) → two ±1/255 renderings (B, C — the settle nudges) → another
 * at :00.14 from the strip's repaint under the saver → "12:06pm" (E) for 0.4s
 * → "12:05pm" again (F, pixel-identical to A) held until the next 20s tick.
 * A stale swapchain buffer, presented back.
 *
 * This is that measurement as a tool. It captures the panel's own compositor
 * output through `grim` over ssh, cropped to the clock, and reports the
 * sequence of DISTINCT pictures with timestamps: for each minute boundary in
 * the window, when A became B, and whether A ever came back. The first frame
 * of each distinct picture comes home as a PNG so a revert can be looked at
 * rather than inferred.
 *
 * Frames are compared by md5 of the crop's raw pixels, so "different" is a
 * fact about the picture, not a byte count; the settle's ±1/255 renderings
 * are therefore distinct pictures, and show as runs of a frame or two right
 * after the boundary — which is what they should be. A run that lasts is a
 * picture the wall is holding.
 *
 * Touches nothing. The drift moves the clock ±24px every five minutes, so
 * the crop read over CDP is padded by 32px; a drift inside the window shows
 * as a burst of distinct pictures over ~6s and is labelled as such.
 *
 *   node e2e/clock-crop.mjs [host] [--port 9223] [--rect x,y,w,h] [--seconds 75] [--out dir]
 *
 * With --port the rect is read from `.hd-ambient__time` over the CDP tunnel
 * (ssh -i ~/.ssh/hadash_pi -N -L 9223:127.0.0.1:9222 <host>); --rect names
 * it outright. 75s spans at least one boundary wherever it starts; the plan
 * asks for three, so run it three times or pass --seconds 195.
 */
import { execFileSync } from 'node:child_process';
import { mkdirSync, readFileSync, existsSync } from 'node:fs';
import { join } from 'node:path';
import { chromium } from '@playwright/test';

const args = process.argv.slice(2);
const opt = (name, fallback) => {
  const i = args.indexOf(name);
  return i >= 0 && args[i + 1] !== undefined ? args[i + 1] : fallback;
};
const host = args.find((a, i) => !a.startsWith('--') && (i === 0 || !args[i - 1].startsWith('--')))
  ?? 'piuser@192.0.2.151';
const port = opt('--port', null);
const seconds = Number(opt('--seconds', 75));
const OUT = opt('--out', `${process.env.CLAUDE_JOB_DIR ?? '/tmp'}/tmp/clockcrop-${Date.now()}`);
let rect = opt('--rect', null);

const KEY = `${process.env.HOME}/.ssh/hadash_pi`;
const SHM = '/dev/shm/hdclock';
const AS = 'sudo -u hadash XDG_RUNTIME_DIR=/run/user/999 WAYLAND_DISPLAY=wayland-0';
const PAD = 32;

const ssh = (script, extra = {}) => execFileSync(
  'ssh', ['-i', KEY, '-o', 'ConnectTimeout=8', host, 'bash -s'],
  { input: script, encoding: 'utf8', maxBuffer: 256 << 20, ...extra },
);

/* The crop, from the glass's own DOM when a CDP port is given. */
if (!rect && port) {
  const browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
  const page = browser.contexts().flatMap((c) => c.pages())
    .find((p) => p.url().includes('/dashboards/'));
  if (!page) { console.error('no dashboard page on that endpoint'); process.exit(1); }
  const found = await page.evaluate(() => {
    const node = document.querySelector(
      '.hd-ambient__time, .hd-screensaver__time, .hd-night__time, .hd-photoframe__time');
    if (!node) return { awake: !document.querySelector('[data-saver]') };
    const r = node.getBoundingClientRect();
    return { x: r.x, y: r.y, w: r.width, h: r.height, dpr: window.devicePixelRatio,
      saver: document.querySelector('[data-saver]')?.dataset.saver ?? null, text: node.textContent };
  });
  await browser.close();
  if (found.awake) {
    console.log('AWAKE — the dashboard is up and there is no resting clock to crop.');
    console.log('Nothing was touched; wait out idle_seconds and run again.');
    process.exit(0);
  }
  if (!found.x && found.x !== 0) { console.error('no resting clock on the glass'); process.exit(1); }
  const s = found.dpr || 1;
  const x = Math.max(0, Math.round((found.x - PAD) * s));
  const y = Math.max(0, Math.round((found.y - PAD) * s));
  rect = `${x},${y},${Math.round((found.w + 2 * PAD) * s)},${Math.round((found.h + 2 * PAD) * s)}`;
  console.log(`clock "${found.text}" under ${found.saver}: crop ${rect} (padded ${PAD}px for the drift)`);
}
if (!rect) {
  console.error('need --rect x,y,w,h or --port <cdp> to read the clock rect');
  process.exit(1);
}
const [rx, ry, rw, rh] = rect.split(',').map(Number);
const geometry = `${rx},${ry} ${rw}x${rh}`;

/* Panel clock vs ours, halving the round trip, so the boundaries below are
 * the panel's boundaries: the frames are stamped with the panel's clock. */
const t0 = Date.now();
const remote = Number(ssh('date +%s%3N').trim());
const skew = Math.round(remote - (t0 + (Date.now() - t0) / 2));

/* Capture. Each frame is hashed as it lands and a frame identical to the
 * last is deleted at once, so /dev/shm only ever holds the first frame of
 * each distinct picture; frames.log keeps every frame's timestamp and hash. */
console.log(`capturing ${geometry} on ${host} for ${seconds}s as hadash…`);
ssh(`rm -rf ${SHM}; mkdir -p ${SHM}; chmod 777 ${SHM}`);
ssh(
  `${AS} bash -c '`
  + `end=$(( $(date +%s) + ${seconds} )); last=""; `
  + `while [ $(date +%s) -lt $end ]; do `
  + `ms=$(date +%s%3N); f=${SHM}/$ms.ppm; `
  + `grim -g "${geometry}" -t ppm "$f" 2>/dev/null || continue; `
  + `sum=$(md5sum < "$f"); sum=\${sum%% *}; `
  + `echo "$ms $sum" >> ${SHM}/frames.log; `
  + `if [ "$sum" = "$last" ]; then rm -f "$f"; else last=$sum; fi; `
  + `done'\n`,
  { timeout: (seconds + 30) * 1000 },
);

/* PPM → PNG on the panel with the stdlib (PIL is not installed there), then
 * everything comes home in one tarball. */
ssh(`cd ${SHM} && python3 - <<'PY'
import glob, os, struct, zlib
def tokens(data):
    out, i = [], 0
    while len(out) < 4:
        while data[i:i+1].isspace(): i += 1
        j = i
        while not data[j:j+1].isspace(): j += 1
        out.append(data[i:j]); i = j
    return out, i + 1
def chunk(kind, body):
    return struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body) & 0xffffffff)
for path in sorted(glob.glob('*.ppm')):
    data = open(path, 'rb').read()
    head, offset = tokens(data)
    if head[0] != b'P6':
        os.remove(path); continue
    w, h = int(head[1]), int(head[2])
    raw = data[offset:offset + w * h * 3]
    rows = b''.join(b'\\x00' + raw[y * w * 3:(y + 1) * w * 3] for y in range(h))
    png = (b'\\x89PNG\\r\\n\\x1a\\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
           + chunk(b'IDAT', zlib.compress(rows, 6)) + chunk(b'IEND', b''))
    open(path[:-4] + '.png', 'wb').write(png)
    os.remove(path)
PY
`);
mkdirSync(OUT, { recursive: true });
const tarball = ssh(`cd ${SHM} && tar cf - frames.log *.png | base64 -w0`).trim();
execFileSync('tar', ['xf', '-', '-C', OUT], { input: Buffer.from(tarball, 'base64') });
ssh(`rm -rf ${SHM}`);

/* The sequence. Runs of one picture, labelled A, B, C… in order of first
 * appearance so a revert reads as "A again" rather than as a hash. */
const logPath = join(OUT, 'frames.log');
if (!existsSync(logPath)) { console.error('no frames captured — is the panel on Wayland with grim?'); process.exit(1); }
const frames = readFileSync(logPath, 'utf8').trim().split('\n').filter(Boolean)
  .map((line) => { const [ms, md5] = line.split(' '); return { ms: Number(ms), md5 }; });
const letters = new Map();
const letterOf = (md5) => {
  if (!letters.has(md5)) letters.set(md5, String.fromCharCode(65 + (letters.size % 26)) + (letters.size >= 26 ? Math.floor(letters.size / 26) : ''));
  return letters.get(md5);
};
const runs = [];
for (const f of frames) {
  const last = runs.at(-1);
  if (last && last.md5 === f.md5) { last.to = f.ms; last.count += 1; continue; }
  runs.push({ md5: f.md5, letter: letterOf(f.md5), from: f.ms, to: f.ms, count: 1 });
}
const first = frames[0].ms;
const last = frames.at(-1).ms;
const fps = frames.length / Math.max(1, (last - first) / 1000);
const clock = (ms) => new Date(ms).toLocaleTimeString([], { hour12: false }) + '.' + String(ms % 1000).padStart(3, '0');

console.log(`\n=== ${frames.length} frames over ${((last - first) / 1000).toFixed(1)}s (${fps.toFixed(1)} fps), ${runs.length} distinct-picture runs, ${letters.size} distinct pictures; panel clock ${skew >= 0 ? '+' : ''}${skew}ms vs here`);
console.log('  pic  from          to            held      frames  png');
for (const run of runs) {
  const held = (run.to - run.from) / 1000;
  const note = held < 0.15 ? '  (a frame or two — a settle nudge or a transition)' : '';
  console.log(`  ${run.letter.padEnd(3)}  ${clock(run.from)}  ${clock(run.to)}  ${`${held.toFixed(2)}s`.padStart(8)}  ${String(run.count).padStart(6)}  ${run.from}.png${note}`);
}

/* The verdict, per minute boundary inside the window: the picture held just
 * before :00 is A; the first different picture after it is the turnover;
 * any later run that is A again, within the minute, is the revert. */
console.log('\n--- boundaries ---');
let boundary = Math.ceil(first / 60_000) * 60_000;
let verdicts = 0;
while (boundary + 1000 <= last) {
  const beforeRun = [...runs].reverse().find((r) => r.from < boundary);
  const a = beforeRun?.md5;
  const afterRuns = runs.filter((r) => r.from >= boundary && r.from < boundary + 60_000);
  const turnover = afterRuns.find((r) => r.md5 !== a);
  const held = afterRuns.find((r) => r.md5 !== a && (r.to - r.from) >= 1000);
  const revert = turnover ? afterRuns.find((r) => r.from > turnover.from && r.md5 === a) : null;
  const at = (r) => `+${r.from - boundary}ms`;
  const line = [`${clock(boundary)}:`];
  if (!turnover) line.push(`NO TURNOVER — ${beforeRun?.letter ?? '?'} held through the boundary`);
  else {
    line.push(`${beforeRun?.letter ?? '?'}→${turnover.letter} at ${at(turnover)}`);
    if (held && held !== turnover) line.push(`settled on ${held.letter} at ${at(held)}`);
    if (revert) line.push(`REVERT to ${beforeRun.letter} at ${at(revert)} for ${((revert.to - revert.from) / 1000).toFixed(1)}s`);
    else line.push('no revert — clean');
  }
  console.log(`  ${line.join('  ')}`);
  verdicts += 1;
  boundary += 60_000;
}
if (!verdicts) console.log('  no minute boundary inside the window — run longer');
console.log(`\nframes in ${OUT}`);
