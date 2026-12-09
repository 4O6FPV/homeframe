(() => {
  // FIT / TCH / TXT audit of what is on the glass now (parked, covered, inert layers excluded).
  const vw = innerWidth, vh = innerHeight;
  const out = { vw, vh, sideways: document.documentElement.scrollWidth > vw + 1 ? document.documentElement.scrollWidth : false,
    hardCut: [], ellipsis: [], inputs: [], dimByDesign: [], offscreen: [], overlap: [], small: [], tinyText: [], lowContrast: [], raw: [], scrolls: [], covered: [], cut: [], dropped: [] };
  const touchMin = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--hd-touch-min')) || 44;
  out.touchMin = touchMin;
  const hiddenUp = (e) => e.closest('[hidden], [inert], .is-parked, .is-covered, [aria-hidden=true], .is-closing');
  const vis = (e) => {
    const r = e.getBoundingClientRect();
    if (!r.width || !r.height || hiddenUp(e)) return null;
    for (let p = e; p && p !== document.documentElement; p = p.parentElement) {
      const cs = getComputedStyle(p);
      if (cs.visibility === 'hidden' || cs.display === 'none' || +cs.opacity < 0.05) return null;
    }
    if (r.bottom <= 0 || r.top >= vh || r.right <= 0 || r.left >= vw) return null;
    return r;
  };
  const label = (e) => (e.getAttribute('aria-label') || e.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 36);
  const cls = (e) => String(e.className && e.className.baseVal !== undefined ? e.className.baseVal : e.className).split(' ')[0].slice(0, 40);
  const inScroller = (e) => { for (let p = e.parentElement; p && p !== document.body; p = p.parentElement) {
    const cs = getComputedStyle(p);
    if ((/(auto|scroll)/.test(cs.overflowY) && p.scrollHeight > p.clientHeight + 1) || (/(auto|scroll)/.test(cs.overflowX) && p.scrollWidth > p.clientWidth + 1)) return p; }
    return null; };
  // The box that cuts what overflows it sideways: the nearest ancestor that
  // clips (hidden, clip) before any that scrolls (whatever scrolls is reached).
  const clipBox = (e) => { for (let p = e.parentElement; p && p !== document.body; p = p.parentElement) {
    const x = getComputedStyle(p).overflowX;
    if (/(auto|scroll)/.test(x)) return null;
    if (/(hidden|clip)/.test(x)) return p.getBoundingClientRect(); }
    return null; };
  const droppedLine = (e) => {
    const row = e.closest('.hd-win__line'), box = row?.parentElement;
    if (!box || !box.classList.contains('hd-win__lines')) return false;
    // inset(<block> 0px): the box's own sides are where it cuts.
    if (!/^inset\(\S+ 0(px)?\)$/.test(getComputedStyle(box).clipPath)) return false;
    const r = row.getBoundingClientRect(), b = box.getBoundingClientRect();
    return r.right <= b.left + 1 || r.left >= b.right - 1;
  };
  // Only the top layer: the open detail screen, else the top sheet, else the board.
  const hu = (e) => e.closest('[hidden], [inert], .is-parked, .is-covered, .is-closing');
  const det = [...document.querySelectorAll('.hd-detail')].filter((d) => d.getBoundingClientRect().width && !hu(d)).pop();
  const ov = [...document.querySelectorAll('.hd-win__overlay')].filter((o) => o.getBoundingClientRect().width && !hu(o)).pop();
  const root = det || ov || document.querySelector('.hd-win') || document.body;
  out.root = String(root.className).slice(0, 50);
  const all = [...root.querySelectorAll('*')];
  for (const e of all) {
    const r = vis(e); if (!r) continue;
    const cs = getComputedStyle(e);
    if ((/(auto|scroll)/.test(cs.overflowY)) && e.scrollHeight > e.clientHeight + 2) out.scrolls.push([cls(e), e.clientHeight, e.scrollHeight, getComputedStyle(e).maskImage !== 'none' || e.classList.contains('has-more')]);
    if (/(auto|scroll)/.test(cs.overflowX) && e.scrollWidth > e.clientWidth + 2) {
      // Which descendant reaches furthest past the edge: the culprit, named.
      const edge = e.getBoundingClientRect().left + e.clientWidth;
      let far = null;
      for (const d of e.querySelectorAll('*')) {
        const r = d.getBoundingClientRect();
        if (r.width && r.right > edge + 2 && (!far || r.right > far[1])) far = [cls(d) || d.tagName.toLowerCase(), Math.round(r.right), Math.round(r.width)];
      }
      out.scrolls.push(['X ' + cls(e), e.clientWidth, e.scrollWidth, ...(far ? [far] : [])]);
    }
    const own = [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim());
    if (!own) continue;
    if (e.scrollWidth > e.clientWidth + 1 && cs.overflowX !== 'visible') (cs.textOverflow === 'ellipsis' ? out.ellipsis : out.hardCut).push([cls(e), label(e)]);
    // Text cut by the box it sits in rather than by its own ellipsis: a tile's
    // name wider than the tile, its edge cutting it mid-word ("Bedroom Spea", #89).
    const box = clipBox(e);
    if (box && (r.right > box.right + 1 || r.left < box.left - 1)) out.cut.push([cls(e), label(e), Math.round(Math.max(r.right - box.right, box.left - r.left))]);
    // A line of the day the glance had no room for (#206, pages/window.css
    // `.hd-win__lines`): it goes whole into a wrapped column beside the lines'
    // box, which clips it away (clip-path). Its box can still touch the glass's
    // edge (x -407..30 on the family board in larger text, 05:00 on: the morning
    // brief's longer lines), so it read as "off the glass" though nobody sees
    // it. Not a thing run off the glass: a line given up by design, listed apart
    // (`dropped`, a warning in gate.py). Only while the clip is in force and the
    // whole line is outside it sideways: a line half out, or the clip gone, is
    // judged as before.
    if (droppedLine(e)) { out.dropped.push([cls(e), label(e), Math.round(r.left), Math.round(r.right)]); continue; }
    if (!inScroller(e) && (r.right > vw + 1 || r.left < -1 || r.bottom > vh + 1)) out.offscreen.push([cls(e), label(e), Math.round(r.left), Math.round(r.right), Math.round(r.bottom)]);
    const fs = parseFloat(cs.fontSize);
    if (fs < 16) out.tinyText.push([cls(e), label(e), fs]);
    // Contrast: the text color over the first opaque-ish background up the tree (DOM; photos skipped).
    // rgb()/rgba() in 0-255; color(srgb r g b / a), what color-mix() computes to, in 0-1.
    const rgba = (v) => { const n = (v.match(/[\d.]+/g) || []).map(Number);
      return /^color\(/.test(v) ? [n[0] * 255, n[1] * 255, n[2] * 255, n[3]] : n; };
    const col = rgba(cs.color);
    let bg = null, overImage = false, a = 1;
    for (let p = e; p; p = p.parentElement) {
      const ps = getComputedStyle(p);
      if (ps.backgroundImage && ps.backgroundImage !== 'none' && !/gradient/.test(ps.backgroundImage)) { overImage = true; break; }
      const m = rgba(ps.backgroundColor);
      if (m.length >= 3 && (m[3] === undefined || +m[3] > 0.6)) { bg = m; break; }
    }
    if (overImage) continue;
    bg = bg || [0, 0, 0];
    const L = (c) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]); };
    let op = (col[3] === undefined ? 1 : col[3]);
    for (let p = e; p; p = p.parentElement) op *= +getComputedStyle(p).opacity;
    const fg = [0, 1, 2].map((i) => op * col[i] + (1 - op) * bg[i]);
    const lf = L(fg), lb = L(bg);
    const ratio = (Math.max(lf, lb) + 0.05) / (Math.min(lf, lb) + 0.05);
    const large = fs >= 24 || (fs >= 18.7 && +cs.fontWeight >= 600);
    // Dim by design, judged by a person: the night face (a bedroom's light at
    // 2 am is the point) and the faces of whoever is away (on the board, and
    // their initial in the People sheet, beside the name that says it).
    const byDesign = e.closest('.hd-win.is-night, .hd-win__face.is-away, .hd-win__row--person:not(.is-home) .hd-win__facecircle, [disabled], .is-disabled');
    // An element with no class of its own is named by its tag and its parent's.
    const who = cls(e) || `${e.tagName.toLowerCase()}<${cls(e.parentElement) || e.parentElement?.tagName.toLowerCase()}`;
    if (ratio < (large ? 3 : 4.5)) (byDesign ? out.dimByDesign : out.lowContrast).push([who, label(e), Math.round(ratio * 10) / 10, fs]);
  }
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const bad = /\b(unavailable|unknown|undefined|null|None|NaN|\[object|Invalid Date|Error:|Traceback|HTTP \d{3})\b|\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}|\uFFFD|[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?:^|[^\uD800-\uDBFF])[\uDC00-\uDFFF]|\b(light|switch|cover|lock|fan|climate|media_player|sensor|binary_sensor|scene|script|person|calendar|weather|todo|timer|camera|input_[a-z]+)\.[a-z0-9_]+\b|\b[a-z]{3,}_[a-z]{3,}\b/;
  for (let n; (n = walker.nextNode());) {
    const t = n.textContent.trim();
    if (!t || !n.parentElement || n.parentElement.closest('script, style') || !vis(n.parentElement)) continue;
    const m = t.match(bad); if (m) out.raw.push([cls(n.parentElement), t.slice(0, 60)]);
  }
  // Right-to-left names are isolated (UI sign-off: Arabic and Hebrew names in
  // a left-to-right board): every visible text node holding a right-to-left
  // letter sits in a <bdi>, a dir=auto/rtl element, or one whose computed
  // unicode-bidi isolates (isolate, plaintext, isolate-override), looked for
  // from the node up to its nearest block (an isolate around the whole board
  // is not one around the name); or each such letter is inside an FSI/LRI/RLI
  // … PDI pair in the text itself (core/format.js isolate).
  const RTL = /[\u0590-\u08FF\uFB1D-\uFDFF\uFE70-\uFEFC]|[\u{10800}-\u{10FFF}\u{1E800}-\u{1EEFF}]/u;
  const inlineDisp = (d) => d === 'inline' || d === 'contents';
  const isoEl = (e) => { for (let p = e; p && p !== document.documentElement; p = p.parentElement) {
    if (p.tagName === 'BDI' || /^(auto|rtl)$/i.test(p.getAttribute('dir') || '')) return true;
    const cs = getComputedStyle(p);
    if (/isolate|plaintext/.test(cs.unicodeBidi)) return true;
    if (!inlineDisp(cs.display)) return false; } return false; };
  const isoText = (t) => { let depth = 0;
    for (const ch of t) {
      if (ch === '\u2066' || ch === '\u2067' || ch === '\u2068') depth++;
      else if (ch === '\u2069') depth = Math.max(0, depth - 1);
      else if (!depth && RTL.test(ch)) return false;
    } return true; };
  out.bidi = [];
  // The page's own direction (core/i18n.js puts it on the root). Laid out
  // right to left (an Arabic house), Arabic is the page's own text, not a name
  // to isolate: the check is for right-to-left names on a left-to-right board.
  out.dir = document.documentElement.getAttribute('dir') || 'ltr';
  const bw = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let n; out.dir !== 'rtl' && (n = bw.nextNode());) {
    const t = n.textContent;
    if (!RTL.test(t) || !n.parentElement || n.parentElement.closest('script, style') || !vis(n.parentElement)) continue;
    if (isoText(t) || isoEl(n.parentElement)) continue;
    out.bidi.push([cls(n.parentElement), t.replace(/\s+/g, ' ').trim().slice(0, 48)]);
  }
  // The mirror image on a right-to-left page: a sentence that mixes the page's
  // right-to-left words with a left-to-right name ("Living Room 2" in an
  // Arabic sentence) holds the name in an isolate (core/format.js isolate).
  // A text node that is all English (a sentence not translated yet) is not
  // mixed, and is not judged here.
  const LTR = /[A-Za-z\u00C0-\u024F\u0370-\u03FF\u0400-\u04FF]/;
  const isoLtr = (t) => { let depth = 0;
    for (const ch of t) {
      if (ch === '\u2066' || ch === '\u2067' || ch === '\u2068') depth++;
      else if (ch === '\u2069') depth = Math.max(0, depth - 1);
      else if (!depth && LTR.test(ch)) return false;
    } return true; };
  const rw = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let n; out.dir === 'rtl' && (n = rw.nextNode());) {
    const t = n.textContent;
    if (!RTL.test(t) || !LTR.test(t) || !n.parentElement || n.parentElement.closest('script, style') || !vis(n.parentElement)) continue;
    if (isoLtr(t)) continue;
    out.bidi.push([cls(n.parentElement), t.replace(/\s+/g, ' ').trim().slice(0, 48)]);
  }
  const ctl = [...root.querySelectorAll('button, [role=button], [role=slider], [role=switch], [data-control], a[href], input, select, .hd-win__chip')]
    .map((e) => [e, vis(e)]).filter(([e, r]) => r && !e.disabled);
  const top = ctl.filter(([e]) => !ctl.some(([o]) => o !== e && o.contains(e)));
  for (const [e, r] of top) {
    const pb = getComputedStyle(e, '::before');
    let hw = r.width, hh = r.height;
    if (pb.content && pb.content !== 'none' && pb.position === 'absolute') {
      const n = (v) => parseFloat(v) || 0;
      hw = Math.max(hw, r.width - n(pb.left) - n(pb.right)); hh = Math.max(hh, r.height - n(pb.top) - n(pb.bottom));
    }
    if (Math.min(hw, hh) < touchMin - 4) out.small.push([cls(e), label(e), Math.round(hw), Math.round(hh)]);
    const sc = inScroller(e);
    if (!sc && (r.right > vw + 1 || r.left < -1 || r.bottom > vh + 1 || r.top < -1)) out.offscreen.push(['CTL ' + cls(e), label(e), Math.round(r.left), Math.round(r.right), Math.round(r.bottom)]);
    const cx = Math.min(vw - 1, Math.max(0, r.x + r.width / 2)), cy = Math.min(vh - 1, Math.max(0, r.y + r.height / 2));
    if (!sc || (cy > sc.getBoundingClientRect().top && cy < sc.getBoundingClientRect().bottom)) {
      const hit = document.elementFromPoint(cx, cy);
      if (hit && !e.contains(hit) && !hit.contains(e)) out.covered.push([cls(e), label(e), cls(hit)]);
    }
  }
  // What of a control is on the glass: its box clipped by every ancestor that
  // clips (a list scrolled under a field is not over it).
  const shown = (e, r) => { let t = r.top, l = r.left, b = r.bottom, rt = r.right;
    for (let p = e.parentElement; p && p !== document.body; p = p.parentElement) {
      const cs = getComputedStyle(p);
      if (/(hidden|auto|scroll|clip)/.test(cs.overflow + cs.overflowX + cs.overflowY)) {
        const c = p.getBoundingClientRect(); t = Math.max(t, c.top); l = Math.max(l, c.left); b = Math.min(b, c.bottom); rt = Math.min(rt, c.right); } }
    return { top: t, left: l, bottom: b, right: rt }; };
  // A control stretched over its row (`data-stretched`: a result row's play,
  // music/search.js) has the row's other controls over it by design.
  const clipped = top.filter(([e]) => !e.hasAttribute('data-stretched')).map(([e, r]) => [e, shown(e, r)]);
  for (let i = 0; i < clipped.length; i++) for (let j = i + 1; j < clipped.length; j++) {
    const [a, ra] = clipped[i], [b, rb] = clipped[j];
    const ix = Math.min(ra.right, rb.right) - Math.max(ra.left, rb.left), iy = Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top);
    if (ix > 2 && iy > 2) out.overlap.push([label(a), label(b), Math.round(ix), Math.round(iy)]);
  }
  // Fields a person types into, at their computed size: iOS Safari zooms the
  // page on focus of one under 16 px and does not zoom back (judged ZOOM on phones).
  for (const e of root.querySelectorAll('input:not([type=range]):not([type=checkbox]):not([type=radio]):not([type=button]), textarea, [contenteditable=""], [contenteditable=true]')) {
    if (!vis(e) || e.disabled || e.readOnly) continue;
    out.inputs.push([cls(e), e.getAttribute('aria-label') || e.placeholder || '', parseFloat(getComputedStyle(e).fontSize)]);
  }
  out.controls = top.length;
  for (const k of Object.keys(out)) if (Array.isArray(out[k])) out[k] = out[k].slice(0, 30);
  return out;
})()
