// The theme fingerprint of the settled glass (themecheck.py): for every element
// a person can see, what a theme is meant to decide about it — its text color
// and face where it carries text, its ground where it has one, its edge where
// it has one, its corner where it has a ground or an edge. Keyed by a path of
// tags and classes (no ids, no text), so the same element is found again under
// another theme. Pictures, camera frames and what sits on them are left out.
// Words over a photograph elsewhere (a recipe card's name on its scrim) wear
// the theme's ink on photos, --hd-ink-on-photo or its quiet step, which a
// theme may leave white: their text and glyph colors are marked `photoInk`
// when they resolve to that token here, and themecheck.py does not judge a
// color that is the ink on photos under both themes (#100).
(() => {
  const MEDIA = /(^|[\s_-])(cam|camera|photo|picture|cover|art|poster|thumb|frame|still|video|snapshot|wallpaper|backdrop-img|avatar|face(circle)?)([\s_-]|$)/i;
  const out = {};
  const W = innerWidth, H = innerHeight;
  const seen = new Map();
  const visible = (el, r, cs) => r.width > 1 && r.height > 1 && r.right > 0 && r.bottom > 0 && r.left < W && r.top < H
    && cs.visibility !== 'hidden' && cs.display !== 'none' && Number(cs.opacity) > 0.05;
  const onMedia = (el) => {
    for (let n = el; n && n !== document.body; n = n.parentElement) {
      if (/^(IMG|VIDEO|CANVAS|PICTURE)$/.test(n.tagName)) return true;
      const cls = typeof n.className === 'string' ? n.className : (n.className?.baseVal ?? '');
      if (MEDIA.test(cls)) return true;
      if (n.dataset?.media === 'true') return true;
    }
    return false;
  };
  const probe = document.createElement('span');
  document.body.append(probe);
  const inkOf = (name) => { probe.style.color = `var(${name})`; return getComputedStyle(probe).color; };
  const PHOTO_INK = new Set([inkOf('--hd-ink-on-photo'), inkOf('--hd-ink-on-photo-dim')]);
  probe.remove();
  const opaque = (c) => c && c !== 'transparent' && !/rgba\([^)]*,\s*0\)$/.test(c);
  const ownText = (el) => [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim());
  const keyOf = (el) => {
    const parts = [];
    for (let n = el; n && n !== document.body && parts.length < 6; n = n.parentElement) {
      const cls = (typeof n.className === 'string' ? n.className : '').split(/\s+/).filter((c) => c && !/^is-|^has-/.test(c)).slice(0, 2).join('.');
      parts.unshift(n.tagName.toLowerCase() + (cls ? '.' + cls : ''));
    }
    const k = parts.join('>');
    const i = (seen.get(k) ?? 0) + 1;
    seen.set(k, i);
    return `${k}#${i}`;
  };
  for (const el of document.body.querySelectorAll('*')) {
    if (el.closest('svg') && el.tagName.toLowerCase() !== 'svg') continue;
    const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    if (!visible(el, r, cs) || onMedia(el)) continue;
    const rec = {};
    if (ownText(el)) { rec.color = cs.color; rec.font = cs.fontFamily; }
    if (opaque(cs.backgroundColor)) rec.bg = cs.backgroundColor;
    const bw = parseFloat(cs.borderTopWidth) || parseFloat(cs.borderBottomWidth);
    if (bw > 0 && cs.borderTopStyle !== 'none' && opaque(cs.borderTopColor)) rec.edge = cs.borderTopColor;
    if (el.tagName.toLowerCase() === 'svg' && opaque(cs.color)) rec.glyph = cs.color;
    if ((rec.color || rec.glyph) && PHOTO_INK.has(cs.color)) rec.photoInk = true;
    if ((rec.bg || rec.edge) && cs.borderTopLeftRadius) rec.radius = cs.borderTopLeftRadius;
    if (Object.keys(rec).length) {
      rec.label = (el.getAttribute('aria-label') || el.textContent || '').trim().slice(0, 40);
      out[keyOf(el)] = rec;
    }
  }
  return out;
})()
