import { chromium } from 'playwright';
const b = await chromium.connectOverCDP(`http://127.0.0.1:${process.argv[2] ?? '9223'}`);
const c = b.contexts()[0];
const p = c.pages().find(x => x.url().includes('/dashboards/')) ?? c.pages()[0];
const cdp = await c.newCDPSession(p);

const rows = [];
for (const id of ['home','media','house','cameras','home','media','house','cameras']) {
  const sel = `.hd-tabs__tab[data-page-id="${id}"]`;
  const at = await p.evaluate((s) => { const n=document.querySelector(s); if(!n) return null;
    const r=n.getBoundingClientRect(); return [Math.round(r.x+r.width/2), Math.round(r.y+r.height/2)]; }, sel);
  if (!at) { rows.push({ id, miss: true }); continue; }
  // Arm in the page: record the first click, the first DOM change, and the
  // first frame painted after the finger goes down.
  await p.evaluate(() => {
    window.__m = { down: null, click: null, react: null, paint: null };
    const t = () => performance.now();
    document.addEventListener('pointerdown', () => { window.__m.down = t(); }, { once: true, capture: true });
    document.addEventListener('click', () => { if (window.__m.down !== null) window.__m.click = t(); }, { once: true, capture: true });
    const mo = new MutationObserver(() => {
      if (window.__m.down !== null && window.__m.react === null) {
        window.__m.react = t();
        requestAnimationFrame(() => { window.__m.paint = t(); mo.disconnect(); });
      }
    });
    mo.observe(document.documentElement, { subtree: true, childList: true, attributes: true, characterData: true });
  });
  await cdp.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[{x:at[0],y:at[1],radiusX:8,radiusY:8,force:1}]});
  await cdp.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});
  await p.waitForTimeout(1400);
  const m = await p.evaluate(() => window.__m);
  if (m.down === null) { rows.push({ id, miss: true }); continue; }
  rows.push({ id, click: m.click === null ? null : Math.round(m.click - m.down),
    react: m.react === null ? null : Math.round(m.react - m.down),
    paint: m.paint === null ? null : Math.round(m.paint - m.down) });
}
for (const r of rows) console.log('  ', JSON.stringify(r));
const nums = (k) => rows.map(r => r[k]).filter(v => typeof v === 'number').sort((a,b)=>a-b);
for (const k of ['click','react','paint']) {
  const v = nums(k);
  if (v.length) console.log(`${k}: median ${v[Math.floor(v.length/2)]}ms  worst ${v[v.length-1]}ms  (n=${v.length})`);
}
await b.close();
