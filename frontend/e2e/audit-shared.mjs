/**
 * What the layout auditors measure, and what counts as a defect.
 *
 * Shared by `audit-live.mjs` (opens its own browser at a dashboard URL, needs a
 * device token) and `audit-attached.mjs` (attaches to a panel's own chromium over
 * CDP, needs none). One definition, because two auditors that disagree about what
 * an overlap is are worse than one auditor.
 */

const overlaps = (a, b) =>
  a.w > 0 && a.h > 0 && b.w > 0 && b.h > 0 &&
  a.l < b.r - 1 && b.l < a.r - 1 && a.t < b.b - 1 && b.t < a.b - 1;

export const MEASURE = () => {
  const box = (el) => {
    const r = el.getBoundingClientRect();
    return {
      t: Math.round(r.top), l: Math.round(r.left),
      b: Math.round(r.bottom), r: Math.round(r.right),
      w: Math.round(r.width), h: Math.round(r.height),
    };
  };
  const label = (el) => {
    const cls = [...el.classList].find((c) => /^hd-[a-z]+$/.test(c)) || el.className;
    const text = (el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 32);
    return `${cls}${text ? ` "${text}"` : ''}`;
  };
  const grab = (sel) =>
    [...document.querySelectorAll(sel)].map((el) => ({
      sel, label: label(el), box: box(el),
      visible: !!(el.offsetWidth || el.offsetHeight),
    }));

  const canvas = document.querySelector('.hd-canvas');
  const doc = document.documentElement;
  return {
    title: document.title,
    /* Whether the resting screen is covering the board.
     *
     * Reported rather than worked around. A measurement taken behind the
     * screensaver is not a measurement of the board, and it must not be possible
     * to read this output without noticing — "nothing overlaps" is trivially true
     * of a clock on a black field, and a whole run was read that way once. */
    resting: !!document.querySelector(
      '.hd-screensaver, .hd-ambient, [data-screensaver], .hd-root.is-resting',
    ),
    /* The panel's resolved touch minimum. Derived from the profile's physical
     * diagonal, so it is the number to check a control against — not 44px. */
    touchMin: getComputedStyle(doc).getPropertyValue('--hd-touch-min').trim(),
    theme: doc.dataset.theme || getComputedStyle(doc).colorScheme || null,
    tier: doc.dataset.tier || document.body.dataset.tier || null,
    scaleVar: getComputedStyle(doc).getPropertyValue('--hd-scale').trim(),
    scroll: {
      docScrollH: doc.scrollHeight, docClientH: doc.clientHeight,
      canvasScrollH: canvas?.scrollHeight ?? null,
      canvasClientH: canvas?.clientHeight ?? null,
    },
    tabs: [...document.querySelectorAll('.hd-tabs__tab')].map((el) => ({
      text: (el.textContent || '').trim(),
      current: el.classList.contains('is-current'),
      box: box(el),
    })),
    // The cold-start chip is chrome too: it floats over the board, and a
    // census that only grabbed the bar called a 16px pill sitting on the
    // kitchen's blinds track clean. (The pill itself is gone with D1; the
    // DOCK_MEASURE probe still looks for it, as a tripwire for a stale
    // bundle.)
    chrome: [
      ...grab('.hd-tabs'), ...grab('.hd-dock'),
      ...grab('.hd-dock__start'), ...grab('.hd-statusbar'),
    ],
    cards: grab('.hd-card, .hd-tile'),
    // Every mounted widget, chrome included. `cards` counts *tiles*, and three
    // bedroom widgets (clock, scenes, alerts) are not tiles — which made a
    // correct 5 read as three missing cards and cost an evening's false alarm.
    // Two numbers with two names, so nobody compares them by accident.
    widgets: grab('[data-widget-id]'),

    // Collisions *inside* a card, which the card-vs-card check cannot see.
    //
    // The desk House tab was reported clean while a cover tile printed "0%"
    // straight through the words "Garage Door" — the two boxes both sit inside
    // one card, so comparing cards to each other says nothing about them. Every
    // intra-tile overlap this session was found by looking at a screenshot,
    // which does not scale to every tab of every board.
    //
    // Only pairs where BOTH elements render their own text: a fill behind
    // content and an icon halo are deliberate stacking, and flagging them would
    // bury the real defects. "Its own text" means it has a non-empty text node
    // directly inside it, so a wrapper is not mistaken for its contents.
    insideCards: (() => {
      const ownText = (el) =>
        [...el.childNodes].some(
          (n) => n.nodeType === 3 && (n.textContent || '').trim().length > 0,
        );

      /* What is actually painted, not what is laid out.
       *
       * `getBoundingClientRect` reports the layout box even where an ancestor
       * clips it away. The thermostat's readout is 154px tall with
       * `overflow: hidden` and its value block lays out at 197px, so the last
       * line has a box below the readout and is never drawn — yet comparing
       * layout boxes called that a collision with the humidity line underneath.
       * A checker that reports a defect nobody can see is as bad as one that
       * misses a real one: both stop being believed.
       *
       * So intersect with every clipping ancestor. Zero area means nothing is
       * painted, and nothing painted cannot collide. */
      const painted = (el) => {
        let rect = el.getBoundingClientRect();
        for (let n = el.parentElement; n; n = n.parentElement) {
          const o = getComputedStyle(n);
          const clips = [o.overflow, o.overflowX, o.overflowY].some(
            (v) => v === 'hidden' || v === 'clip' || v === 'auto' || v === 'scroll',
          );
          if (!clips) continue;
          const c = n.getBoundingClientRect();
          const top = Math.max(rect.top, c.top);
          const left = Math.max(rect.left, c.left);
          const bottom = Math.min(rect.bottom, c.bottom);
          const right = Math.min(rect.right, c.right);
          if (bottom <= top || right <= left) return null;
          rect = { top, left, bottom, right };
        }
        return {
          t: Math.round(rect.top), l: Math.round(rect.left),
          b: Math.round(rect.bottom), r: Math.round(rect.right),
          w: Math.round(rect.right - rect.left),
          h: Math.round(rect.bottom - rect.top),
        };
      };
      const out = [];
      for (const card of document.querySelectorAll('.hd-card, .hd-tile')) {
        const parts = [...card.querySelectorAll('*')].filter(
          (el) => ownText(el) && (el.offsetWidth || el.offsetHeight),
        );
        for (let a = 0; a < parts.length; a += 1) {
          for (let b = a + 1; b < parts.length; b += 1) {
            // An ancestor always contains its descendant; that is nesting, not
            // a collision.
            if (parts[a].contains(parts[b]) || parts[b].contains(parts[a])) continue;
            const pa = painted(parts[a]);
            const pb = painted(parts[b]);
            if (!pa || !pb) continue;
            out.push({
              card: label(card).slice(0, 40),
              a: { label: label(parts[a]), box: pa },
              b: { label: label(parts[b]), box: pb },
            });
          }
        }
      }
      return out;
    })(),
  };
};

/**
 * The now-playing dock, measured against the board it sits over.
 *
 * What the dock census (2026-09-15) recorded per board, page and state, and
 * what `e2e/dock.spec.mjs` asserts against: the bar's box against every
 * mounted widget; the bar's own parts against each other (the title under
 * the transport, a progress line collapsed to a dot); the collapsed pill's
 * box and what it floats over; every custom property the reservation is
 * made of, so a linger can be told from a reflow; the status strip's chip
 * text against its boxes; and the geometry of every thermostat dial, since
 * the reserve is what shortens the card the dial lives in.
 *
 * Run in the page, like `MEASURE`. Every number is a rendered box.
 */
export const DOCK_MEASURE = () => {
  const r = (el) => {
    const b = el.getBoundingClientRect();
    return {
      t: Math.round(b.top), l: Math.round(b.left), b: Math.round(b.bottom),
      r: Math.round(b.right), w: Math.round(b.width), h: Math.round(b.height),
    };
  };
  const vis = (el) => {
    if (!el || el.hidden) return false;
    const st = getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden') return false;
    const b = el.getBoundingClientRect();
    return b.width > 0 && b.height > 0;
  };
  const hits = (a, b) => a.t < b.b - 1 && a.b > b.t + 1 && a.l < b.r - 1 && a.r > b.l + 1;
  const doc = document.documentElement;
  const root = document.querySelector('.hd-root');
  const canvas = document.querySelector('.hd-canvas');
  const cs = canvas ? getComputedStyle(canvas) : null;
  const surface = document.querySelector('.hd-surface');
  const dock = document.querySelector('.hd-dock');
  const dockwrap = document.querySelector('.hd-dockwrap');
  const dockVisible = vis(dock) && (!dockwrap || getComputedStyle(dockwrap).visibility !== 'hidden');
  const dockBox = dock && !dock.hidden ? r(dock) : null;

  const widgets = [...document.querySelectorAll('[data-widget-id]')].map((w) => ({
    id: w.dataset.widgetId, type: w.dataset.widgetType, box: r(w),
  })).filter((w) => w.box.w > 0 && w.box.h > 0);
  const over = (box) => (box
    ? widgets.filter((w) => hits(w.box, box)).map((w) => ({
      id: w.id, type: w.type, overlapPx: Math.min(w.box.b, box.b) - Math.max(w.box.t, box.t),
    }))
    : []);

  const inner = {};
  if (dock) {
    const parts = [
      ['open', '.hd-dock__open'], ['art', '.hd-dock__art'], ['text', '.hd-dock__text'],
      ['title', '.hd-dock__text b'], ['bar', '.hd-dock__bar'], ['rooms', '.hd-dock__rooms'],
      ['transport', '.hd-dock__transport'], ['prev', '.hd-dock__prev'], ['play', '.hd-dock__play'],
      ['next', '.hd-dock__next'], ['vol', '.hd-dock__vol'], ['dismiss', '.hd-dock__dismiss'],
    ];
    for (const [key, sel] of parts) {
      const n = dock.querySelector(sel);
      inner[key] = n ? {
        box: r(n), visible: vis(n),
        overflowX: n.scrollWidth - n.clientWidth,
        text: (n.textContent || '').trim().slice(0, 70),
      } : null;
    }
    inner.roomChips = [...dock.querySelectorAll('.hd-dock__room')].map((c) => ({
      text: c.textContent.trim(), box: r(c), visible: vis(c),
    }));
  }
  const leafParts = dock
    ? [...dock.querySelectorAll(
      '.hd-dock__art, .hd-dock__text, .hd-dock__bar, .hd-dock__room, .hd-dock__prev, '
      + '.hd-dock__play, .hd-dock__next, .hd-dock__vol, .hd-dock__dismiss',
    )].filter(vis).map((n) => ({
      name: [...n.classList].find((c) => c.startsWith('hd-dock__')) || n.className, box: r(n),
    }))
    : [];
  const partOverlaps = [];
  for (let a = 0; a < leafParts.length; a += 1) {
    for (let b = a + 1; b < leafParts.length; b += 1) {
      const A = leafParts[a].box;
      const B = leafParts[b].box;
      if (hits(A, B)) {
        partOverlaps.push(
          `${leafParts[a].name} >< ${leafParts[b].name} (${Math.min(A.r, B.r) - Math.max(A.l, B.l)}px)`,
        );
      }
    }
  }

  /* The pill, which D1 removed. Kept in the probe on purpose: `handle` must
   * now read null and `handleOverlaps` empty on every page, which makes the
   * pair a tripwire — a handle on the glass means the panel is serving a
   * bundle from before the band landed. */
  const handle = document.querySelector('.hd-dock__handle');
  const handleBox = handle && vis(handle) ? r(handle) : null;

  /* The dismissed bar's way back: the status strip's playing chip (D1). What
   * the dock spec asks of it is that it exists, says how many are playing,
   * and wears the folded mark while the bar is down. */
  const chipEl = document.querySelector('.hd-summary__chip[data-category="media"]');
  const chip = chipEl ? {
    visible: vis(chipEl),
    label: (chipEl.textContent || '').trim(),
    folded: chipEl.dataset.dock === 'folded',
    box: r(chipEl),
  } : null;

  const thermo = [...document.querySelectorAll('.hd-tile--thermostat')].map((tile) => {
    const textRect = (el) => {
      const range = document.createRange();
      range.selectNodeContents(el);
      const b = range.getBoundingClientRect();
      return { l: b.left, t: b.top, r: b.right, b: b.bottom, w: b.width, h: b.height };
    };
    const readout = tile.querySelector('.hd-thermostat__readout');
    const caption = tile.querySelector('.hd-thermostat__current');
    const target = tile.querySelector('.hd-thermostat__target');
    const svg = tile.querySelector('.hd-thermostat__arc');
    const buttons = [...tile.querySelectorAll('.hd-thermostat > .hd-iconbtn')].map((b) => r(b));
    let ring = null;
    const circle = svg && [...svg.querySelectorAll('circle')]
      .sort((a, b) => Number(b.getAttribute('r')) - Number(a.getAttribute('r')))[0];
    if (circle) {
      const bb = circle.getBBox();
      const m = circle.getScreenCTM();
      const sx = Math.hypot(m.a, m.b);
      const ux = bb.x + bb.width / 2;
      const uy = bb.y + bb.height / 2;
      const rr = (bb.width / 2) * sx;
      const sw = (parseFloat(getComputedStyle(circle).strokeWidth) || 0) * sx;
      ring = { cx: m.a * ux + m.c * uy + m.e, cy: m.b * ux + m.d * uy + m.f, r: rr, inner: rr - sw / 2 };
    }
    // Glyph box, not line box: digits occupy ~0.72em of the line, centered.
    const glyph = (el) => {
      if (!el) return null;
      const t = textRect(el);
      const fs = parseFloat(getComputedStyle(el).fontSize) || 0;
      const mid = (t.t + t.b) / 2;
      return { ...t, t: mid - 0.38 * fs, b: mid + 0.38 * fs };
    };
    // Inside the ring's inner chord at its own row.
    const fits = (rect) => {
      if (!ring || !rect) return null;
      const dy = Math.max(Math.abs(rect.t - ring.cy), Math.abs(rect.b - ring.cy));
      const half2 = ring.inner ** 2 - dy ** 2;
      if (half2 <= 0) return false;
      const half = Math.sqrt(half2);
      return rect.l >= ring.cx - half - 0.5 && rect.r <= ring.cx + half + 0.5;
    };
    return {
      id: tile.closest('[data-widget-id]')?.dataset.widgetId ?? null,
      tile: r(tile),
      readoutH: readout ? Math.round(readout.getBoundingClientRect().height) : null,
      ring: ring && { r: +ring.r.toFixed(1), inner: +ring.inner.toFixed(1) },
      caption: caption?.textContent ?? null,
      captionFits: fits(glyph(caption)),
      target: target?.textContent ?? null,
      targetFits: fits(glyph(target)),
      buttonMax: Math.max(0, ...buttons.map((b) => Math.max(b.w, b.h))),
    };
  });

  const chips = [...document.querySelectorAll('.hd-summary__chip')].filter(vis).map((chip) => {
    const label = chip.querySelector('.hd-summary__chip-label');
    return {
      text: (chip.textContent || '').trim().slice(0, 40),
      more: chip.classList.contains('hd-summary__chip--more'),
      labelOverflow: label ? label.scrollWidth - label.clientWidth : 0,
      ownOverflow: chip.scrollWidth - chip.clientWidth,
    };
  });

  return {
    viewport: [innerWidth, innerHeight],
    touchMin: parseFloat(getComputedStyle(doc).getPropertyValue('--hd-touch-min')) || 44,
    scale: parseFloat(getComputedStyle(doc).getPropertyValue('--hd-scale')) || 1,
    hasDock: !!root?.classList.contains('has-dock'),
    hasDockReserve: !!root?.classList.contains('has-dock-reserve'),
    dockVisible,
    dockBox,
    dockH: cs?.getPropertyValue('--hd-dock-h').trim() ?? null,
    dockReserve: cs?.getPropertyValue('--hd-dock-reserve').trim() ?? null,
    dockGap: cs?.getPropertyValue('--hd-dock-gap').trim() ?? null,
    rowHeight: cs?.getPropertyValue('--hd-row-height').trim() ?? null,
    gapVar: cs?.getPropertyValue('--hd-gap').trim() ?? null,
    // The root's own copies: the bar, its pill and the toast lift read these
    // off `.hd-root`, not the canvas, so a canvas that is right proves
    // nothing about where the chrome floats.
    rootGap: root ? getComputedStyle(root).getPropertyValue('--hd-gap').trim() : null,
    rootDockReserve: root ? getComputedStyle(root).getPropertyValue('--hd-dock-reserve').trim() : null,
    fit: canvas?.dataset.fit ?? null,
    held: canvas?.dataset.held ?? null,
    canvas: canvas ? {
      scrollH: canvas.scrollHeight, clientH: canvas.clientHeight, paddingBottom: cs.paddingBottom,
      box: r(canvas), paddingLeft: cs.paddingLeft, paddingRight: cs.paddingRight,
    } : null,
    // A remount replaces the surface; a mark set on it from outside survives
    // only as long as the element does.
    surfaceMark: surface?.__dockProbe ?? null,
    widgets,
    overlapsDock: dockVisible ? over(dockBox) : [],
    inner,
    partOverlaps,
    handle: handleBox && { box: handleBox },
    handleOverlaps: over(handleBox),
    chip,
    /* Whether the band can MOVE on this glass. A panel whose Chromium has no
     * `CSS.registerProperty` snaps the board from 0 to the full band and
     * says nothing about it; this is the one thing a screenshot cannot
     * show, so it is measured. */
    bandAnimates: (canvas ? getComputedStyle(canvas).transitionProperty.includes('--hd-dock-h') : false)
      && typeof CSS !== 'undefined' && typeof CSS.registerProperty === 'function',
    thermo,
    chips,
    lowestWidgetBottom: Math.max(0, ...widgets.map((w) => w.box.b)),
  };
};

/** Turn one measurement into the defect lists, given the viewport measured. */
export function defectsFrom(m, width, height) {
  const boxes = [...m.chrome, ...m.cards].filter((x) => x.visible);

  const collisions = [];
  for (let a = 0; a < boxes.length; a += 1) {
    for (let b = a + 1; b < boxes.length; b += 1) {
      if (overlaps(boxes[a].box, boxes[b].box)) {
        collisions.push(`${boxes[a].label} >< ${boxes[b].label}`);
      }
    }
  }

  const inside = m.insideCards
    .filter((pair) => overlaps(pair.a.box, pair.b.box))
    .map((pair) => `${pair.card}: ${pair.a.label} >< ${pair.b.label}`);

  /* The chrome row is full width, whatever its contents measure. `.hd-tabs` is
   * only as wide as its pills, and on the desk they sit in the left corner — so a
   * card placed to the right of them, inside the row they occupy, did not
   * intersect the container and read as clean. */
  const chromeBand = m.chrome
    .filter((c) => c.visible && c.sel === '.hd-tabs')
    .map((c) => ({ ...c, box: { ...c.box, l: 0, r: width } }));
  const inChromeRow = m.cards
    .filter((c) => c.visible)
    .filter((c) => chromeBand.some((band) => overlaps(band.box, c.box)))
    .map((c) => `${c.label} sits in the chrome row @ ${JSON.stringify(c.box)}`);

  const chromeBottom = Math.max(
    0,
    ...m.chrome.filter((c) => c.sel === '.hd-tabs' && c.visible).map((c) => c.box.b),
  );
  const firstCardTop = Math.min(
    Infinity,
    ...m.cards.filter((c) => c.visible).map((c) => c.box.t),
  );

  const clipped = boxes.filter(
    (x) => x.box.r > width + 1 || x.box.b > height + 1 || x.box.l < -1 || x.box.t < -1,
  );

  const scrolls =
    m.scroll.docScrollH > m.scroll.docClientH + 1 ||
    (m.scroll.canvasScrollH ?? 0) > (m.scroll.canvasClientH ?? 0) + 1;

  return {
    resting: m.resting,
    cards: m.cards.length,
    theme: m.theme,
    tier: m.tier,
    scaleVar: m.scaleVar,
    touchMin: m.touchMin,
    chromeBottom,
    firstCardTop: Number.isFinite(firstCardTop) ? firstCardTop : null,
    deadTop: Number.isFinite(firstCardTop) ? firstCardTop - chromeBottom : null,
    scrolls,
    scroll: m.scroll,
    clipped: clipped.map((c) => `${c.label} @ ${JSON.stringify(c.box)}`),
    collisions,
    inside,
    inChromeRow,
  };
}
