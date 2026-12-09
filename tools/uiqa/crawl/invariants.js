(() => {
  // What must hold on the glass once it has settled, whatever was pressed before.
  // Evaluated after every crawl press and Back (engine.py) and after every burst of
  // the soak (soak.py). Each violation is [code, detail]; codes are stable so a
  // gate can fail on them and a soak can bucket them.
  //
  // The crawl's own probes (SIG, audit.js) skip anything `.is-closing`, inert,
  // parked or covered: right for "what is the top layer", and exactly why a layer
  // stuck half-faded was invisible to them. These do the opposite: they look at
  // everything that is connected and ask whether it has a right to be there.
  const V = [];
  const bad = (code, detail) => V.push([code, String(detail).slice(0, 200)]);
  const html = document.documentElement;
  const vw = innerWidth, vh = innerHeight;
  const cls = (e) => (e.className && e.className.baseVal !== undefined ? e.className.baseVal : String(e.className || e.tagName)).split(' ').slice(0, 3).join('.');
  const rect = (e) => e.getBoundingClientRect();
  const big = (e) => { const r = rect(e); return r.width * r.height > vw * vh * 0.04; };
  const op = (e) => { let o = 1; for (let p = e; p && p.nodeType === 1; p = p.parentElement) o *= +getComputedStyle(p).opacity; return o; };
  const shown = (e) => { for (let p = e; p && p.nodeType === 1; p = p.parentElement) {
    const cs = getComputedStyle(p); if (cs.display === 'none' || cs.visibility === 'hidden') return false; } return true; };

  // --- the arbiter's word (core/surface-manager.js) -----------------------
  const sm = window.__hf?.surfaces;
  const snap = sm ? sm.snapshot() : [];
  const fronts = snap.filter((e) => e.status === 'front');
  // On a real device there is no harness to ask the arbiter (window.__hf): what
  // is in front is read off the glass, and the checks of the arbiter's own word
  // (its entries, ORPHAN-*) are skipped.
  let front = fronts[0]?.key ?? null;
  if (fronts.length > 1) bad('ARB-TWO-FRONTS', fronts.map((e) => e.key).join(','));
  if (sm?.transitioning?.()) bad('ARB-TRANSITION-AT-REST', 'a transition window is still open after settle');
  for (const e of snap) if (e.status === 'waiting' && e.policy !== 'defer') bad('ARB-WAITING', `${e.key} waits with nothing in the way`);

  // --- frames that reach the glass (frontend core/glass.js) ----------------
  // A Pi 5 wall shows a frame only once two more follow it: every change needs
  // its tail of frames. Watched from boot on every tier but the low one; a tail
  // that never ends would draw for ever.
  const glass = window.__homeframeGlass;
  if (glass && html.dataset.tier !== 'low' && !glass.watching()) bad('GLASS-UNWATCHED', 'core/glass.js watchGlass is not installed: changes get no tail');
  if (glass?.stuck()) bad('GLASS-TAIL-STUCK', 'a tail of frames is still running a second after the last change');

  // --- the layers the window and the runtime put on the glass --------------
  const overlays = [...document.querySelectorAll('.hd-win__overlay')];
  const live = overlays.filter((o) => !o.classList.contains('is-parked'));
  const cards = live.filter((o) => o.classList.contains('is-attention'));
  const pages = live.filter((o) => !o.classList.contains('is-attention'));
  /* Music mode built ahead on a press (pages/music-mode/screen.js) waits
   * parked only while the finger is down or its click is coming: at a settle
   * it has been shown or let go. */
  const prepared = [...document.querySelectorAll('.hd-detail.is-parked')];
  for (const d of prepared) bad('PREPARED-LEFT', `${cls(d)} still parked at a settle (inert=${d.hasAttribute('inert')}, opacity ${getComputedStyle(d).opacity})`);
  const details = [...document.querySelectorAll('.hd-detail')].filter((d) => !d.classList.contains('is-parked'));
  const kbd = document.querySelector('.hd-kbd');
  if (!sm) {
    const up = (e) => shown(e) && !e.hasAttribute('inert');
    front = details.some(up) ? 'detail' : cards.some(up) ? 'window-card' : pages.some((o) => !o.matches('.is-closing')) ? 'window-nav' : null;
  }

  // Transient classes outlive their timers: a fade or a slide that never finished cleaning up.
  for (const o of overlays) for (const c of ['is-closing', 'is-leaving', 'is-entering', 'is-off', 'is-swap']) {
    if (o.classList.contains(c)) bad('LAYER-TRANSIENT', `${cls(o)} still ${c}`);
  }
  // These leave on their own clocks (a note after its seconds, a greeting, the
  // track chip), so one can be leaving at any check: stuck is leaving at two
  // checks a second apart, not caught once in its 450 ms (the soak, 2026-11-28).
  const seen = (window.__invLeaving ??= new WeakMap());
  const now = performance.now();
  for (const o of document.querySelectorAll('.hd-win__note.is-leaving, .hd-win__greet.is-leaving, .hd-win__track.is-leaving, .hd-win__camera-layer.is-leaving')) {
    if (!seen.has(o)) seen.set(o, now);
    if (now - seen.get(o) > 1000) bad('LAYER-TRANSIENT', `${cls(o)} still leaving`);
  }
  // Parked means not drawn and not reachable.
  for (const o of overlays.filter((x) => x.classList.contains('is-parked'))) {
    const o2 = +getComputedStyle(o).opacity;
    if (o2 > 0.002) bad('PARKED-DRAWN', `${cls(o)} opacity ${o2}`);
    if (!o.hasAttribute('inert')) bad('PARKED-REACHABLE', `${cls(o)} parked but not inert`);
    if (o.matches('.is-under, .is-covered, .is-stacked, .is-suspended')) bad('PARKED-DIRTY', `${cls(o)} parked with ${o.className}`);
  }

  // What the arbiter says is in front is what the glass shows, and nothing else.
  const want = {
    'window-nav': front === 'window-nav',
    'window-card': front === 'window-card' || snap.some((e) => e.key === 'window-card'),
    detail: front === 'detail' || snap.some((e) => e.key === 'detail'),
  };
  if (sm && !snap.some((e) => e.key === 'window-nav') && pages.length) bad('ORPHAN-PAGE', `${pages.length} overlay(s) on the glass, no nav entry: ${pages.map(cls).join(' | ')}`);
  if (sm && !want['window-card'] && cards.length) bad('ORPHAN-CARD', `${cards.length} attention card(s), no card entry`);
  if (sm && !want.detail && details.length) bad('ORPHAN-DETAIL', `${details.length} detail screen(s), no detail entry`);
  if (front === 'window-nav') {
    const tops = pages.filter((o) => !o.matches('.is-under, .is-covered'));
    if (tops.length !== 1) bad('NAV-TOP', `${tops.length} uncovered pages: ${tops.map(cls).join(' | ')}`);
    for (const t of tops) if (t.hasAttribute('inert')) bad('NAV-TOP-INERT', `${cls(t)} in front but inert`);
  }
  // A page over a page is stacked (its own backdrop clear): the photo dimmed once.
  if (pages.some((o) => o.matches('.is-under, .is-covered'))) {
    for (const t of pages.filter((o) => !o.matches('.is-under, .is-covered'))) {
      if (!t.classList.contains('is-stacked')) bad('NAV-STACKED', `${cls(t)} over another page but not is-stacked (photo dimmed twice)`);
    }
  }
  // What happened between settles (WATCH, engine.py): a closing layer that came back without being opened.
  // A watch finding's third item is its evidence (glitches.js): after the detail, whole.
  for (const w of (window.__hfWatch?.take?.() ?? [])) {
    if (w[2]) V.push([w[0], `${String(w[1]).slice(0, 200)} ${String(w[2]).slice(0, 360)}`]);
    else bad(w[0], w[1]);
  }
  if (front === 'detail') {
    const vis = details.filter(shown);
    if (vis.length !== 1) bad('DETAIL-TOP', `${vis.length} visible detail screens`);
    for (const d of vis) if (d.hasAttribute('inert')) bad('DETAIL-TOP-INERT', 'the detail in front is inert');
  }
  // Two layers that both think they are on top: drawn, reachable, full-glass, same stacking.
  const tops = [...live.filter((o) => !o.matches('.is-under, .is-covered') && !o.hasAttribute('inert') && shown(o)),
    ...details.filter((d) => shown(d) && !d.hasAttribute('inert'))];
  if (tops.length > 1) bad('TWO-TOPS', tops.map(cls).join(' | '));

  // Nothing half there at rest: a big element drawn between 2% and 98% is a fade
  // that stopped (or a dim nobody listed). The list is what the design dims on purpose.
  const DIMS = ['.hd-win__overlay', '.hd-backdrop', '.hd-win__tiles', '.hd-win__quiet', '.hd-detail__backdrop', '.hd-album__photo:not(.is-in)'];
  for (const e of document.querySelectorAll('body *')) {
    const o = +getComputedStyle(e).opacity;
    if (o <= 0.02 || o >= 0.98 || !big(e) || !shown(e)) continue;
    // A fade still running is not one that stopped: a camera's next still
    // cross-fades on its own clock (core/snapshot.js paintStill, 300 ms).
    if (e.getAnimations?.().some((a) => a.playState === 'running')) continue;
    if (e.matches('.is-parked.is-priming, .hd-mm__backdropimg')) continue;
    // The stage's album art on the low tier: no blur there, so it is dimmed to
    // .35 instead (window.css), a backdrop by design (desk/livingtab stage).
    if (e.matches("[data-tier='low'] .hd-win__stage-art")) continue;
    // Dimmed by design (a past day, a chore for later), and a camera tile's
    // still crossfading to its next snapshot on its own clock.
    if (e.matches('.hd-meals__day.is-past, .hd-chores__item.is-later, .hd-still-fade')) continue;
    if (html.classList.contains('hd-rest-window') && e.matches('.hd-win__tiles, .hd-win__quiet, .hd-backdrop')) continue;
    if (e.closest('.hd-win.is-night') && e.matches('.hd-backdrop')) continue;
    bad('HALF-DRAWN', `${cls(e)} opacity ${o.toFixed(3)}${DIMS.some((s) => e.matches(s)) ? ' (a dim layer: list it if meant)' : ''}`);
  }

  // Nothing moving at rest (infinite spinners named by the design are allowed).
  const anims = document.getAnimations ? document.getAnimations() : [];
  for (const a of anims) {
    const t = a.effect?.getTiming?.() ?? {};
    const target = a.effect?.target;
    // Running for over 1.5 s after the glass settled: stuck or a loop nobody named. One just
    // started (a camera tile's still cross-fading on its own clock) is the board living.
    // A playing track's bar glides for the rest of the song (core/progress.js): it is the board living.
    // The Now Playing card's line is the same bar (window-nowplaying.js, the dock's timeline).
    const glide = target?.closest?.('[class*="progress"], .hd-win__now-line');
    if (!glide && a.playState === 'running' && t.iterations !== Infinity && Number(a.currentTime) > 1500) bad('ANIM-RUNNING', `${a.animationName || a.transitionProperty || 'anim'} on ${target ? cls(target) : '?'} for ${Math.round(a.currentTime)} ms`);
    // A finished animation that fills holds its last frame (and a transform) for ever (renderer.js disownEntrance).
    if (a.playState === 'finished' && /forwards|both/.test(t.fill || '') && target && big(target)) bad('ANIM-FILL-HELD', `${a.animationName || 'anim'} on ${cls(target)}`);
  }

  // The board under nothing is reachable: no inert, no pointer-events:none, nothing over it.
  const win = document.querySelector('.hd-win');
  if (!front && win) {
    for (let p = win; p && p.nodeType === 1; p = p.parentElement) {
      if (p.hasAttribute('inert')) bad('BOARD-INERT', cls(p));
      if (getComputedStyle(p).pointerEvents === 'none') bad('BOARD-NO-POINTER', cls(p));
    }
    for (const fx of [0.15, 0.5, 0.85]) for (const fy of [0.2, 0.5, 0.8]) {
      const hit = document.elementFromPoint(vw * fx, vh * fy);
      if (!hit) continue;
      const layer = hit.closest('.hd-win__overlay, .hd-detail, .hd-kbd, .hd-overlay, .hd-alarm-ring');
      if (layer) bad('BOARD-COVERED', `(${Math.round(fx * 100)}%,${Math.round(fy * 100)}%) hits ${cls(layer)}`);
    }
    for (const c of ['hd-has-detail', 'hd-detail-entering', 'hd-kbd-open', 'hd-kbd-lifted']) if (html.classList.contains(c)) bad('HTML-CLASS-LEFT', c);
    if (html.style.getPropertyValue('--hd-kbd-lift')) bad('HTML-CLASS-LEFT', '--hd-kbd-lift');
  }

  // Focus is somewhere a person can see; the keyboard is up only for a live field.
  const act = document.activeElement;
  if (act && act !== document.body) {
    if (!act.isConnected) bad('FOCUS-DETACHED', cls(act));
    else if (act.closest('[inert], .is-parked, .is-covered')) bad('FOCUS-HIDDEN', cls(act));
  }
  if (kbd?.isConnected && kbd.classList.contains('is-open')) {
    if (!act || !/^(INPUT|TEXTAREA)$/.test(act.tagName)) bad('KBD-NO-FIELD', `keys up, focus on ${act ? cls(act) : 'nothing'}`);
    else if (act.closest('[inert], .is-parked, .is-covered') || !shown(act)) bad('KBD-HIDDEN-FIELD', cls(act));
  }

  // A pill-shaped fill narrower than the track is tall is no bar: it draws as a
  // lens, a sliver or a half moon at the track's end (the stage's quiet rooms,
  // living room tablet, 2026-11-28). Above zero it is at least a full circle.
  for (const f of document.querySelectorAll('.hd-slider--horizontal > .hd-slider__fill')) {
    if (!shown(f) || !f.parentElement.getBoundingClientRect().width) continue;
    const r = f.getBoundingClientRect();
    if (r.width > 0.5 && r.width < r.height - 1) bad('SLIDER-LENS', `${cls(f.parentElement)}${f.closest('.hd-win__room') ? ` (${f.closest('.hd-win__room').querySelector('b')?.textContent ?? ''})` : ''}: fill ${Math.round(r.width)} px wide, ${Math.round(r.height)} px tall`);
  }

  // Press feedback that outlived the press (no finger is down at rest).
  for (const e of document.querySelectorAll('.is-pressed')) if (e.isConnected && shown(e)) bad('PRESSED-LEFT', cls(e));

  return {
    ok: V.length === 0,
    violations: V.slice(0, 40),
    facts: { front, snap, overlays: overlays.length, live: live.length, details: details.length, anims: anims.length,
      active: act ? cls(act) : null },
  };
})()
