((push) => {
  // What the eye sees between settles, frame by frame: the glitches a settled
  // glass never shows (docs/UI-QUALITY.md, "Glitches"). Installed once by
  // engine.py WATCH; each finding is pushed as [code, detail] and read by
  // invariants.js with the rest of the watch.
  //
  //   SHEET-GREW        a sheet drawn as a sheet, then grown into a page
  //                     (window-nav.js promote): a visible jump in size
  //   PLACEHOLDER-DRAWN an empty placeholder drawn where a page will be
  //                     built, then swapped for it (window-open.js)
  //   IMG-POP           a picture drawn while it was still loading, then
  //                     popped in (UI-STANDARDS MOT-9)
  //   THEME-MIDMOVE     the day/night palette switched while a layer was
  //                     moving (window.js applyNight)
  //   SCROLL-JUMP       a page's scroll moved while nobody scrolled it
  //                     (a Back restoring a stale offset: window-nav.js)
  //
  // Sampled after each frame is produced (rAF, then a task): what that frame
  // showed, not what a script is about to change before it.
  const html = document.documentElement;
  const cls = (e) => (e?.className && typeof e.className === 'string' ? e.className.split(' ').slice(0, 3).join('.') : String(e?.tagName));
  // Once per thing (an element, or a string naming the case) and code.
  const seen = new Set();
  const seenOn = new WeakMap();
  // `evidence`: what was true of the thing when it happened, kept apart from the
  // detail (the detail names the finding and stays short; the evidence is for
  // whoever looks for the cause, and costs nothing while nothing is found).
  const once = (code, key, detail, evidence) => {
    if (key && typeof key === 'object') {
      const codes = seenOn.get(key) ?? new Set();
      if (codes.has(code)) return;
      seenOn.set(key, codes.add(code));
    } else {
      if (seen.has(`${code}|${key}`)) return;
      seen.add(`${code}|${key}`);
    }
    push(evidence ? [code, String(detail).slice(0, 200), String(evidence).slice(0, 360)] : [code, String(detail).slice(0, 200)]);
  };
  const drawn = (e) => {
    let o = 1;
    for (let p = e; p && p.nodeType === 1; p = p.parentElement) {
      const cs = getComputedStyle(p);
      if (cs.display === 'none' || cs.visibility === 'hidden') return 0;
      o *= +cs.opacity;
    }
    return o;
  };
  const onGlass = (e) => {
    const r = e.getBoundingClientRect();
    return r.width > 1 && r.height > 1 && r.bottom > 0 && r.right > 0 && r.top < innerHeight && r.left < innerWidth;
  };
  const inView = (e) => {
    const r = e.getBoundingClientRect();
    return r.bottom >= 0 && r.right >= 0 && r.top <= innerHeight && r.left <= innerWidth && (r.width > 0 || r.height > 0 || e.isConnected);
  };
  const live = () => [...document.querySelectorAll('.hd-win__overlay')]
    .filter((o) => o.isConnected && !o.matches('.is-parked, .is-covered'));

  // --- per frame -------------------------------------------------------
  const plain = new WeakSet(); // overlays drawn without is-grown
  const loading = new Map(); // img -> { where, at, frames, was }: first drawn unloaded
  // An intermittent IMG-POP (a camera still, 2026-12-08) was fixed by guess three
  // times: the line named the picture and nothing about it. What the picture
  // was when it was first drawn unloaded, read once, only for a candidate:
  // where its bytes come from (blob:, http:, data:), its classes, the elements
  // beside it, what is drawn over its middle (itself, a sibling, something else).
  const scheme = (img) => /^([a-z][a-z0-9+.-]*):/i.exec(img.currentSrc || img.getAttribute('src') || '')?.[1] ?? 'relative';
  const names = (e) => (e ? `${e.tagName.toLowerCase()}.${String(e.className?.baseVal ?? e.className ?? '').trim().split(/\s+/).join('.')}` : 'none');
  const about = (img) => {
    const r = img.getBoundingClientRect();
    let over = 'unknown';
    try {
      const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
      if (!top) over = 'nothing (off the glass)';
      else if (top === img) over = 'itself';
      else if (top.parentElement === img.parentElement) over = `its sibling ${names(top)}`;
      else if (top.contains(img)) over = `its ancestor ${names(top)} (not hit itself)`;
      else over = names(top);
    } catch { /* evidence, not a verdict */ }
    return `src ${scheme(img)}: class "${String(img.className).slice(0, 70)}" opacity ${drawn(img).toFixed(2)} box ${Math.round(r.width)}x${Math.round(r.height)} `
      + `prev ${names(img.previousElementSibling).slice(0, 50)} next ${names(img.nextElementSibling).slice(0, 50)} drawn on top at its middle: ${over.slice(0, 60)}`;
  };
  const scrolls = new WeakMap(); // scroller -> last offset seen
  const heights = new WeakMap(); // scroller -> last scrollHeight seen
  let userScrolled = 0;
  // A finger or a wheel that moves scrolls; a tap does not (a Back is a tap).
  for (const t of ['touchmove', 'wheel']) addEventListener(t, () => { userScrolled = performance.now(); }, { capture: true, passive: true });

  function sample() {
    for (const o of live()) {
      // A frame laid out as a sheet counts even at opacity 0: the fade starts
      // there, and on a Pi the grow two frames later lands well into it.
      if (o.classList.contains('is-grown')) {
        if (plain.has(o)) once('SHEET-GREW', o, `${cls(o.querySelector(':scope > .hd-win__sheet'))}: drawn as a sheet, then grown into a page`);
      } else if (!o.classList.contains('is-page') && getComputedStyle(o).display !== 'none') plain.add(o);
      const op = drawn(o);
      if (op <= 0.01) continue;
      for (const slot of o.querySelectorAll('.is-pending:empty')) {
        if (drawn(slot) > 0.01 && onGlass(slot)) once('PLACEHOLDER-DRAWN', slot, `${cls(slot)} drawn empty in ${cls(o.querySelector(':scope > .hd-win__sheet'))}`);
      }
    }
    // Pictures drawn before they loaded: candidates now, a pop once they load.
    for (const img of document.images) {
      if (!img.getAttribute('src')) continue;
      if (!img.complete) {
        // Zero-sized counts: a picture with no reserved box (no width/height,
        // no aspect-ratio) is 0 px until it loads, then pops in AND shifts.
        // A camera still changing under its decoded copy (widgets/camera/
        // picture.js swapStill) is covered by the same picture, already
        // decoded: nothing unloaded is drawn. Under host load the blob takes
        // more than a frame to complete and was reported as a pop.
        if (img.nextElementSibling?.classList.contains('hd-camera__swap')) continue;
        const first = loading.get(img);
        if (first) first.frames += 1;
        else if (inView(img) && drawn(img) > 0.02) {
          loading.set(img, { where: cls(img.parentElement) + ' > ' + cls(img), at: performance.now(), frames: 1, was: about(img) });
        }
      } else if (loading.has(img)) {
        const { where, at, frames, was } = loading.get(img);
        loading.delete(img);
        if (img.naturalWidth > 0 && img.isConnected && drawn(img) > 0.02) {
          once('IMG-POP', img, `${where} (${img.getAttribute('src').slice(-40)}) drawn before it loaded`,
            `[first drawn unloaded: ${was}; loaded ${Math.round(performance.now() - at)} ms and ${frames} frame(s) later, `
            + `then class "${String(img.className).slice(0, 70)}" src ${scheme(img)}:]`);
        }
      }
    }
    // A scroller of the top page moved with no finger, wheel or scroll of its own asking.
    const top = live().filter((o) => !o.matches('.is-under, .is-leaving, .is-closing')).at(-1);
    if (top) {
      for (const s of [top.querySelector(':scope > .hd-win__sheet'), ...top.querySelectorAll('[data-scroller], .hd-recipes__grid, .hd-results')]) {
        if (!s) continue;
        // Only what is drawn: a list hidden (display: none) reads 0 and is no jump.
        if (drawn(s) <= 0.01) { scrolls.delete(s); continue; }
        const was = scrolls.get(s);
        const now = Math.round(s.scrollTop);
        scrolls.set(s, now);
        // What it scrolls changed under it (a recipe in place of the book): a
        // new page of content starts where it starts, that is no jump.
        const tall = heights.get(s);
        heights.set(s, s.scrollHeight);
        if (tall !== undefined && Math.abs(tall - s.scrollHeight) > 2) continue;
        if (was === undefined || was === now) continue;
        // A finger, a wheel, or the crawl itself scrolling (engine.py marks __hfScrollBy).
        const by = Math.max(userScrolled, window.__hfScrollBy ?? -1e9);
        if (performance.now() - by < 600) continue;
        if (Math.abs(was - now) > 2) once('SCROLL-JUMP', `${cls(s)}|${was}|${now}`, `${cls(s)} jumped ${was} -> ${now} with nobody scrolling`);
      }
    }
  }
  const tick = () => {
    requestAnimationFrame(() => {
      setTimeout(() => {
        try {
          sample();
        } catch (error) {
          push(['WATCH-THREW', String(error)]);
        }
        tick();
      }, 0);
    });
  };
  tick();

  // --- the palette: never switched under a moving layer -----------------
  const moving = () => (document.getAnimations ? document.getAnimations() : []).filter((a) => {
    if (a.playState !== 'running') return false;
    const t = a.effect?.getComputedTiming?.();
    if (!t || !Number.isFinite(Number(t.endTime))) return false;
    const target = a.effect?.target;
    // The layer moving (its slide or fade), not a control's own press color
    // inside it: a chip's 150 ms background transition under a palette change
    // is a color easing to the new palette, which is what it should do (the
    // soak flagged five of those in 300 bursts; core/layer.js whenLayersStill
    // waits for the layers, as designed).
    return target?.matches?.('.hd-win__overlay, .hd-win__sheet, .hd-win__greet, .hd-win__note, .hd-win__track, .hd-detail, .hd-detail > *');
  });
  new MutationObserver((records) => {
    for (const r of records) {
      const e = r.target;
      if (!(e instanceof Element) || !e.classList.contains('hd-win')) continue;
      const was = /\bis-night\b/.test(r.oldValue || '');
      if (was === e.classList.contains('is-night')) continue;
      const m = moving();
      if (m.length) once('THEME-MIDMOVE', performance.now(), `${was ? 'day' : 'night'} came while ${m.length} layer animation(s) ran: ${m.slice(0, 3).map((a) => `${a.transitionProperty || a.animationName} on ${cls(a.effect.target)}`).join(', ')}`);
    }
  }).observe(document.body, { subtree: true, attributes: true, attributeFilter: ['class'], attributeOldValue: true });
  void html;
})
