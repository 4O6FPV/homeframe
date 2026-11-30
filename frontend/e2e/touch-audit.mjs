/**
 * What happened when you touched it — the whole chain, one row per tap.
 *
 * Asked for directly, after a night of one-off probes that each answered a
 * narrow question and sent the user back to the glass: "how do we do a
 * comprehensive review of the touch actions? How do we log appropriately to
 * fix it etc."
 *
 * Every probe built tonight watched ONE layer, and every one came back clean
 * while the panel still felt wrong — because a tap that fails can fail in six
 * different places and each probe could only see its own. This watches the
 * whole path for a single touch and reports it as one story:
 *
 *   1. TOUCH     the raw sequence and its timings — down, up, click
 *   2. TARGET    what was actually under the finger, and whether it was
 *                interactive at all. A tap on a container is not a bug in the
 *                touch stack, and telling those apart is most of the work
 *   3. HANDLER   whether anything in the app reacted
 *   4. CALL      whether a service call went out, and how long it took to ack
 *   5. PAINT     whether the screen changed, and when
 *   6. NOISE     errors, viewport scale changes, layout shifts
 *
 * It survives a reload — records go to `localStorage` — so it can be armed and
 * left, and read whenever somebody has actually used the panel. That is the
 * point: no coordinating, no "tap now while I watch".
 *
 *   node e2e/touch-audit.mjs arm  <cdp-port>     install and start recording
 *   node e2e/touch-audit.mjs read <cdp-port>     print the report
 *   node e2e/touch-audit.mjs clear <cdp-port>    forget what it has seen
 *
 * A run that captured nothing SAYS SO, loudly. Three separate probes tonight
 * reported calm about an action that never happened, and a silent empty report
 * is how that keeps happening.
 */
import { chromium } from 'playwright';

const [, , mode = 'read', port = '9223'] = process.argv;
const KEY = 'hd.touchAudit';

const browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
const context = browser.contexts()[0];
const page = context.pages().find((p) => p.url().includes('/dashboards/'))
  ?? context.pages()[0];

/** Everything below runs INSIDE the panel, and must survive a reload. */
function installer(storeKey) {
  if (window.__touchAudit) return 'already armed';

  const load = () => {
    try {
      return JSON.parse(localStorage.getItem(storeKey) || '[]');
    } catch {
      return [];
    }
  };
  const save = (rows) => {
    try {
      // A wall panel runs for weeks; keep the last 200 and let the rest go.
      localStorage.setItem(storeKey, JSON.stringify(rows.slice(-200)));
    } catch { /* storage full or disabled: the in-memory copy still works */ }
  };

  const rows = load();
  const audit = { rows, save: () => save(rows) };
  window.__touchAudit = audit;

  const INTERACTIVE = 'button,a,input,select,textarea,[role=button],[role=tab],[role=slider],[onclick]';
  const name = (node) => {
    if (!(node instanceof Element)) return '(none)';
    const cls = String(node.className || '').split(' ').filter(Boolean)[0];
    return `${node.tagName.toLowerCase()}${cls ? `.${cls}` : ''}`;
  };

  /* The record for the tap currently in flight. A tap is not one event, it is
   * a story that unfolds over a second or so, and the row stays open until the
   * story stops. */
  let live = null;

  const openRow = (event) => {
    const x = Math.round(event.clientX ?? -1);
    const y = Math.round(event.clientY ?? -1);
    const el = document.elementFromPoint(x, y);
    const hit = el?.closest?.(INTERACTIVE) ?? null;
    live = {
      at: new Date().toLocaleTimeString(),
      t0: performance.now(),
      xy: [x, y],
      page: document.querySelector('.hd-tabs__tab.is-current')?.dataset.pageId ?? null,
      under: name(el),
      // The distinction that mattered most tonight: a card is not a control.
      control: hit ? (hit.getAttribute('aria-label') || hit.textContent || '').trim().slice(0, 34) : null,
      interactive: Boolean(hit),
      downMs: 0,
      clickMs: null,
      handlerMs: null,
      calls: [],
      paintMs: null,
      scaleBefore: Number(visualViewport?.scale?.toFixed(3) ?? 1),
      scaleAfter: null,
      errors: [],
    };
  };

  const closeRow = () => {
    if (!live) return;
    live.scaleAfter = Number(visualViewport?.scale?.toFixed(3) ?? 1);
    delete live.t0;
    rows.push(live);
    audit.save();
    live = null;
  };

  document.addEventListener('pointerdown', (e) => {
    if (live) closeRow();
    openRow(e);
  }, true);

  document.addEventListener('click', (e) => {
    if (!live) openRow(e);
    live.clickMs = Math.round(performance.now() - live.t0);
    // Anything the app does in response lands after this; give it a second,
    // then write the row down.
    setTimeout(closeRow, 1200);
  }, true);

  /* Did the app react at all? Any DOM change while a tap is in flight counts —
   * a class flipping, text changing, a sheet mounting. */
  new MutationObserver(() => {
    if (live && live.handlerMs === null) live.handlerMs = Math.round(performance.now() - live.t0);
    if (live && live.paintMs === null) {
      requestAnimationFrame(() => {
        if (live) live.paintMs = Math.round(performance.now() - live.t0);
      });
    }
  }).observe(document.documentElement, {
    subtree: true, childList: true, attributes: true, characterData: true,
  });

  /* Outbound service calls.
   *
   * Patched on the PROTOTYPE, which is what makes this work on the socket the
   * page already has open — there is no way to re-wrap an existing instance's
   * listeners, and reconnecting one to observe it would change the thing being
   * measured. The ack is matched by id on the way back in. */
  const pending = new Map();
  const realSend = WebSocket.prototype.send;
  WebSocket.prototype.send = function send(data) {
    try {
      const msg = JSON.parse(data);
      if (msg?.type === 'call_service') {
        const entry = { what: `${msg.domain}.${msg.service}`, sentAt: performance.now(), ackMs: null };
        pending.set(msg.id, entry);
        if (live) live.calls.push(entry);
        // Watch this socket's replies once, the first time we see it used.
        if (!this.__auditHooked) {
          this.__auditHooked = true;
          this.addEventListener('message', (event) => {
            try {
              const reply = JSON.parse(event.data);
              const open = pending.get(reply?.id);
              if (!open) return;
              open.ackMs = Math.round(performance.now() - open.sentAt);
              open.ok = reply.success !== false && !reply.error;
              if (reply.error) open.error = String(reply.error).slice(0, 80);
              pending.delete(reply.id);
            } catch { /* not JSON, not ours */ }
          });
        }
      }
    } catch { /* not JSON: a binary frame or a ping */ }
    return realSend.call(this, data);
  };

  addEventListener('error', (e) => { if (live) live.errors.push(String(e.message).slice(0, 80)); });
  addEventListener('unhandledrejection', (e) => {
    if (live) live.errors.push(String(e.reason).slice(0, 80));
  });

  return 'armed';
}

if (mode === 'arm') {
  const state = await page.evaluate(installer, KEY);
  console.log(`touch audit: ${state} on port ${port}`);
  console.log('Use the panel normally, then:  node e2e/touch-audit.mjs read ' + port);
} else if (mode === 'clear') {
  await page.evaluate((k) => {
    localStorage.removeItem(k);
    if (window.__touchAudit) window.__touchAudit.rows.length = 0;
  }, KEY);
  console.log('touch audit: cleared');
} else {
  const { rows, armed } = await page.evaluate((k) => {
    let stored = [];
    try {
      stored = JSON.parse(localStorage.getItem(k) || '[]');
    } catch { /* unreadable is the same as empty */ }
    return { rows: stored, armed: Boolean(window.__touchAudit) };
  }, KEY);

  if (!rows.length) {
    console.log(`NOTHING RECORDED on port ${port}.`);
    console.log(armed
      ? 'The recorder is armed but nothing has been touched since. This is not evidence of anything.'
      : 'The recorder is NOT armed (a reload clears it). Run:  node e2e/touch-audit.mjs arm ' + port);
    await browser.close();
    process.exit(0);
  }

  console.log(`${rows.length} interactions recorded on port ${port}`
    + `${armed ? '' : '  (recorder no longer armed — page reloaded since)'}\n`);
  console.log('  time      page      xy           click  react  paint   target / control                calls');
  for (const r of rows.slice(-40)) {
    const target = r.interactive ? `[${r.control}]` : `${r.under}  <- NOT INTERACTIVE`;
    const calls = r.calls.length
      ? r.calls.map((c) => `${c.what} ${c.ackMs === null ? 'NO ACK' : `${c.ackMs}ms`}${c.error ? ` ERR:${c.error}` : ''}`).join(', ')
      : '—';
    console.log(`  ${r.at}  ${String(r.page ?? '?').padEnd(9)} ${String(r.xy.join(',')).padEnd(11)}`
      + ` ${String(r.clickMs ?? '—').padStart(5)}  ${String(r.handlerMs ?? '—').padStart(5)}`
      + ` ${String(r.paintMs ?? '—').padStart(5)}   ${target.padEnd(30).slice(0, 30)} ${calls}`);
    if (r.errors.length) console.log(`             errors: ${r.errors.join(' | ')}`);
    if (r.scaleBefore !== r.scaleAfter) {
      console.log(`             VIEWPORT SCALE CHANGED ${r.scaleBefore} -> ${r.scaleAfter}`);
    }
  }

  /* The summary is the point. Each line below is a different fix, and telling
   * them apart is what a night of single-layer probes could not do. */
  const dead = rows.filter((r) => !r.interactive);
  const noReact = rows.filter((r) => r.interactive && r.handlerMs === null);
  const noCall = rows.filter((r) => r.interactive && r.handlerMs !== null && !r.calls.length);
  const failed = rows.flatMap((r) => r.calls).filter((c) => c.ackMs === null || c.error);
  const slow = rows.flatMap((r) => r.calls).filter((c) => c.ackMs !== null && c.ackMs > 1000);
  const zoomed = rows.filter((r) => r.scaleBefore !== r.scaleAfter);
  const slowPaint = rows.filter((r) => r.paintMs !== null && r.paintMs > 300);

  console.log('\nSUMMARY');
  console.log(`  ${String(dead.length).padStart(3)}  taps landed on nothing interactive   -> a layout problem, not touch`);
  console.log(`  ${String(noReact.length).padStart(3)}  hit a control that did not react     -> a handler problem`);
  console.log(`  ${String(noCall.length).padStart(3)}  reacted but sent no service call     -> local-only, or a swallowed error`);
  console.log(`  ${String(failed.length).padStart(3)}  service calls failed or never acked  -> backend or Home Assistant`);
  console.log(`  ${String(slow.length).padStart(3)}  service calls slower than 1s         -> the device, not the panel`);
  console.log(`  ${String(slowPaint.length).padStart(3)}  took over 300ms to repaint           -> the renderer`);
  console.log(`  ${String(zoomed.length).padStart(3)}  changed the viewport scale           -> the browser zoomed`);
}

await browser.close();
