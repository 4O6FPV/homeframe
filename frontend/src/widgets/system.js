/**
 * System widgets — FR-W-15.
 *
 * "Header/Title, Divider, Spacer, Text/Markdown, Clock/Date, Image, Group,
 *  Tab/Page, iFrame, Navigation. Each places and renders; iFrame `src` is
 *  allowlisted (FR-SEC-6)."
 *
 * These are chrome, not entities, so they carry `category: 'system'` and no
 * `supportedDomains`. Two of them are security-relevant and are treated as
 * such: the markdown widget renders author-supplied text (and, later,
 * server-rendered templates), and the iFrame embeds a whole other origin.
 */

import energyWidget from './energy.js';
import graphWidget from './graph.js';
import { createTile } from './base.js';
import { NAME, el, icon as iconEl, safeUrl, setText } from '../core/dom.js';
import { isResting, onWake } from '../core/rest.js';
import { ICONS } from '../core/icons.js';
import { openKeyboard } from '../core/keyboard.js';
import { renderMarkdown } from '../core/markdown.js';
import alertsWidget from './alerts.js';
import roomsWidget from './rooms.js';
import scenesWidget from './scenes.js';
import { ClockFace } from '../parts/clock-face.js';
import { statusWidget } from './status.js';
import { formatLocale, isRtl } from '../core/i18n.js';

// --- Header / Title --------------------------------------------------------

export const headerWidget = {
  type: 'header',
  displayName: 'Header',
  category: 'system',
  defaultSize: { w: 12, h: 1 },
  minSize: { w: 2, h: 1 },
  configSchema: [
    { key: 'text', type: 'text', label: 'Heading', default: 'Section' },
    { key: 'subtitle', type: 'text', label: 'Subtitle' },
    { key: 'align', type: 'select', label: 'Alignment', default: 'left',
      options: ['left', 'center', 'right'] },
  ],
  render(ctx) {
    const heading = el('h2', { class: 'hd-header__title', attrs: { ...NAME } });
    const subtitle = el('p', { class: 'hd-header__subtitle', attrs: { ...NAME } });
    const root = el('div', { class: 'hd-header', children: [heading, subtitle] });
    root._refs = { heading, subtitle };
    this.update(root, ctx);
    return root;
  },
  update(root, ctx) {
    const { heading, subtitle } = root._refs ?? {};
    if (!heading) return;
    setText(heading, ctx.config?.text ?? '');
    setText(subtitle, ctx.config?.subtitle ?? '');
    subtitle.hidden = !ctx.config?.subtitle;
    root.dataset.align = ctx.config?.align ?? 'left';
  },
};

// --- Divider ---------------------------------------------------------------

export const dividerWidget = {
  type: 'divider',
  displayName: 'Divider',
  category: 'system',
  defaultSize: { w: 12, h: 1 },
  minSize: { w: 1, h: 1 },
  configSchema: [
    { key: 'orientation', type: 'select', label: 'Orientation', default: 'horizontal',
      options: ['horizontal', 'vertical'] },
  ],
  render(ctx) {
    const root = el('div', { class: 'hd-divider', attrs: { role: 'separator' } });
    this.update(root, ctx);
    return root;
  },
  update(root, ctx) {
    root.dataset.orientation = ctx.config?.orientation ?? 'horizontal';
  },
};

// --- Spacer ----------------------------------------------------------------

export const spacerWidget = {
  type: 'spacer',
  displayName: 'Spacer',
  category: 'system',
  defaultSize: { w: 2, h: 1 },
  minSize: { w: 1, h: 1 },
  configSchema: [],
  render() {
    // Present in the layout, invisible and inert to assistive tech.
    return el('div', { class: 'hd-spacer', attrs: { 'aria-hidden': 'true' } });
  },
};

// --- Text / Markdown -------------------------------------------------------

export const textWidget = {
  type: 'markdown',
  displayName: 'Text / Markdown',
  category: 'system',
  defaultSize: { w: 6, h: 3 },
  minSize: { w: 2, h: 1 },
  configSchema: [
    { key: 'content', type: 'text', label: 'Content (markdown)', multiline: true, default: '' },
  ],
  render(ctx) {
    const root = el('div', { class: 'hd-markdown' });
    this.update(root, ctx);
    return root;
  },
  update(root, ctx) {
    // FR-SEC-6: markdown is an injection surface. `renderMarkdown` builds DOM
    // nodes rather than an HTML string, so there is no parse step to subvert.
    root.replaceChildren(...renderMarkdown(String(ctx.config?.content ?? '')));
  },
};

// --- Clock / Date ----------------------------------------------------------

export const clockWidget = {
  type: 'clock',
  displayName: 'Clock',
  category: 'system',
  defaultSize: { w: 4, h: 2 },
  minSize: { w: 2, h: 1 },
  configSchema: [
    { key: 'show_seconds', type: 'boolean', label: 'Show seconds', default: false },
    { key: 'show_date', type: 'boolean', label: 'Show date', default: true },
    { key: 'hour12', type: 'boolean', label: '12-hour clock', default: true },
  ],
  render(ctx) {
    const time = el('div', { class: 'hd-clock__time' });
    const date = el('div', { class: 'hd-clock__date' });
    // The hands, for a theme's analog face (themes/board.css; hidden otherwise).
    const face = ClockFace();
    face.root.classList.add('hd-clock__face');
    const root = el('div', { class: 'hd-clock', children: [face.root, time, date] });
    root._refs = { time, date, face };

    const tick = () => {
      const now = new Date();
      face.set(now);
      const config = root._config ?? {};
      setText(
        time,
        now.toLocaleTimeString(formatLocale(), {
          hour: 'numeric',
          minute: '2-digit',
          second: config.show_seconds ? '2-digit' : undefined,
          hour12: config.hour12 !== false,
        }),
      );
      setText(
        date,
        config.show_date === false
          ? ''
          : now.toLocaleDateString(formatLocale(), { weekday: 'long', month: 'long', day: 'numeric' }),
      );
    };

    // Align to the next second boundary, then tick on the minute unless
    // seconds are shown — an idle panel should not wake 60x more than it needs.
    //
    // And no DOM write while the panel rests: a seconds clock under the
    // opaque saver was sixty commits a minute for a face nobody could see
    // (the kitchen, 2026-09-15). The timer keeps its phase so the first tick
    // after wake still lands on the boundary; one skipped tick is repaid on
    // wake so the face is current the moment somebody looks (core/rest.js).
    let missed = false;
    const schedule = () => {
      if (isResting()) missed = true;
      else tick();
      const config = root._config ?? {};
      const periodMs = config.show_seconds ? 1000 : 60000;
      const now = Date.now();
      root._timer = setTimeout(schedule, periodMs - (now % periodMs));
    };
    const offWake = onWake(() => {
      if (!missed) return;
      missed = false;
      tick();
    });

    root._config = ctx.config ?? {};
    schedule();
    // The runtime calls this when the widget leaves the DOM.
    root._destroy = () => {
      clearTimeout(root._timer);
      offWake();
    };
    return root;
  },
  update(root, ctx) {
    root._config = ctx.config ?? {};
  },
};

// --- Image -----------------------------------------------------------------

export const imageWidget = {
  type: 'image',
  displayName: 'Image',
  category: 'system',
  defaultSize: { w: 6, h: 4 },
  minSize: { w: 1, h: 1 },
  configSchema: [
    { key: 'url', type: 'text', label: 'Image URL' },
    { key: 'entity_id', type: 'entity', label: 'Or an image entity',
      domains: ['image', 'camera', 'person'] },
    { key: 'fit', type: 'select', label: 'Fit', default: 'cover',
      options: ['cover', 'contain', 'fill'] },
    { key: 'alt', type: 'text', label: 'Alt text' },
  ],
  render(ctx) {
    const root = el('div', { class: 'hd-image' });
    this.update(root, ctx);
    return root;
  },
  update(root, ctx) {
    const fromEntity = ctx.state?.attributes?.entity_picture;
    // Validated before it reaches `src`: escaping does not help against a
    // `javascript:` URL, only rejecting the scheme does (FR-SEC-6).
    const url = safeUrl(ctx.config?.url || fromEntity || '');
    root.dataset.fit = ctx.config?.fit ?? 'cover';

    if (!url) {
      root.replaceChildren(
        el('div', { class: 'hd-image__empty', text: 'No image configured' }),
      );
      return;
    }
    const image = el('img', {
      class: 'hd-image__img',
      attrs: {
        src: url,
        alt: ctx.config?.alt ?? '',
        loading: 'lazy',
        decoding: 'async',
        referrerpolicy: 'no-referrer',
      },
    });
    // A URL that 404s or fails TLS otherwise leaves the browser's own broken
    // -image glyph on a wall panel — the one piece of chrome on the whole
    // screen that nobody chose. Say what happened instead.
    image.addEventListener('error', () => {
      root.replaceChildren(
        el('div', { class: 'hd-image__empty', text: 'Image unavailable' }),
      );
    });
    root.replaceChildren(image);
  },
};

// --- Group -----------------------------------------------------------------

export const groupWidget = {
  type: 'group',
  displayName: 'Group',
  category: 'system',
  defaultSize: { w: 8, h: 4 },
  minSize: { w: 2, h: 2 },
  configSchema: [
    { key: 'title', type: 'text', label: 'Title' },
    { key: 'collapsible', type: 'boolean', label: 'Collapsible', default: false },
  ],
  render(ctx) {
    // `hd-groupbox`, not `hd-group`: the entity-group widget's body already
    // claimed `hd-group`, so the two widgets' rules were overwriting each
    // other — this container inherited `justify-content: flex-end` from a
    // control tile, and the control tile inherited this one's padding and
    // border. Same class, two unrelated widgets, and whichever rule came last
    // in the file won.
    const title = el('h3', { class: 'hd-groupbox__title', attrs: { ...NAME } });
    const slot = el('div', { class: 'hd-groupbox__slot' });
    const root = el('section', { class: 'hd-groupbox', children: [title, slot] });
    root._refs = { title, slot };
    // The runtime places child widgets into this element.
    root.dataset.slot = 'group';
    this.update(root, ctx);
    return root;
  },
  update(root, ctx) {
    const { title } = root._refs ?? {};
    if (!title) return;
    setText(title, ctx.config?.title ?? '');
    title.hidden = !ctx.config?.title;
  },
};

// --- iFrame ----------------------------------------------------------------

export const iframeWidget = {
  type: 'iframe',
  displayName: 'iFrame',
  category: 'system',
  defaultSize: { w: 8, h: 6 },
  minSize: { w: 2, h: 2 },
  configSchema: [
    { key: 'url', type: 'text', label: 'URL', required: true },
    { key: 'title', type: 'text', label: 'Accessible title', default: 'Embedded content' },
    { key: 'keyboard', type: 'boolean', label: 'Offer the on-screen keyboard',
      default: true },
  ],
  render(ctx) {
    const root = el('div', { class: 'hd-iframe' });
    this.update(root, ctx);
    return root;
  },
  update(root, ctx) {
    const url = safeUrl(ctx.config?.url ?? '');
    // FR-SEC-6 requires the src be allowlisted. The allowlist is supplied by
    // the runtime from server config, so a dashboard author cannot widen it by
    // editing dashboard JSON.
    const allowed = url && (ctx.isUrlAllowed ? ctx.isUrlAllowed(url) : false);

    if (!allowed) {
      root.replaceChildren(
        el('div', {
          class: 'hd-iframe__blocked',
          children: [
            el('p', { text: url ? 'This URL is not on the embed allowlist' : 'No URL configured' }),
            url ? el('code', { class: 'hd-iframe__url', text: url }) : null,
          ],
        }),
      );
      return;
    }

    const frame = el('iframe', {
      class: 'hd-iframe__frame',
      attrs: {
        src: url,
        title: ctx.config?.title || 'Embedded content',
        loading: 'lazy',
        referrerpolicy: 'no-referrer',
        // Even an allowlisted origin is sandboxed: it may run scripts, but
        // it cannot navigate us away, open popups, or reach our origin.
        sandbox: 'allow-scripts allow-same-origin allow-forms',
      },
    });

    const children = [frame];
    // The keyboard affordance, where the embedded page is meant to be typed
    // into. Off by default: most embeds are dashboards to look at, and a
    // permanent button floating over one is clutter.
    if (ctx.config?.keyboard !== false) {
      children.push(buildIframeKeyboard(root, ctx));
    }
    root.replaceChildren(...children);
  },
};

/**
 * "Keyboard" — the only way to type into an embedded page.
 *
 * The iframe is cross-origin, so we can neither see what has focus inside it
 * nor deliver a synthetic key to it; that is a browser boundary, not a gap in
 * the implementation. What *can* reach it is the panel's own agent, which
 * injects the key into Chromium through DevTools — real input, arriving at
 * whatever the page has focused, exactly as a USB keyboard would.
 *
 * The button lives in this document rather than inside the frame, positioned
 * over it: the frame swallows every touch that lands on it.
 */
function buildIframeKeyboard(root, ctx) {
  let session = null;

  const button = el('button', {
    class: 'hd-iframe__keyboard',
    attrs: { type: 'button', 'aria-label': 'Show the on-screen keyboard' },
    children: [iconEl(ICONS.keyboard, { size: 22 }), el('span', { text: 'Keyboard' })],
  });

  const close = () => {
    session?.close();
    session = null;
    button.classList.remove('is-active');
    button.setAttribute('aria-pressed', 'false');
  };

  const toggle = () => {
    if (session) {
      close();
      return;
    }
    const live = root._ctx ?? ctx;
    const send = (payload) =>
      live.api?.sendKeys?.(payload).catch(() =>
        live.notify?.(
          'The keyboard needs this panel\'s agent to be running',
          'error',
        ));

    session = openKeyboard({
      label: live.config?.title || 'Embedded page',
      onText: (text) => send({ text }),
      onKey: (key) => send({ key }),
      onClose: () => {
        session = null;
        button.classList.remove('is-active');
        button.setAttribute('aria-pressed', 'false');
      },
    });
    button.classList.add('is-active');
    button.setAttribute('aria-pressed', 'true');
  };
  // Keyboard and assistive tech still activate it the ordinary way; only the
  // pointer path is diverted, because only the pointer path steals focus.
  button.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      toggle();
    }
  });
  // A tap on the button must not fall through to the tile's own gestures —
  // and must not take focus either.
  //
  // Focus is the whole mechanism here: the keys are injected into whatever the
  // *browser* has focused, which is a field inside the embedded page. Letting
  // this button focus itself moves focus to the parent document, and every key
  // after that lands nowhere. Measured on the panel: the keys registered, the
  // press animation played, and the recipe site's field stayed empty.
  button.addEventListener('pointerdown', (event) => {
    event.preventDefault();
    event.stopPropagation();
  });
  // With the default prevented there is no `click`, so the press is driven
  // from `pointerup` — on the button itself, so a drag that started elsewhere
  // does not trigger it.
  button.addEventListener('pointerup', (event) => {
    event.preventDefault();
    event.stopPropagation();
    toggle();
  });
  button.setAttribute('aria-pressed', 'false');

  return button;
}

// --- Navigation ------------------------------------------------------------

export const navigationWidget = {
  type: 'navigation',
  displayName: 'Navigation',
  category: 'system',
  defaultSize: { w: 3, h: 2 },
  minSize: { w: 2, h: 1 },
  configSchema: [
    { key: 'label', type: 'text', label: 'Label', default: 'Go' },
    { key: 'target', type: 'text', label: 'Dashboard or page id', required: true },
    { key: 'icon', type: 'icon', label: 'Icon' },
  ],
  render(ctx) {
    const label = el('span', { class: 'hd-nav__label', attrs: { ...NAME } });
    // The schema has offered an `icon` since this widget was written and the
    // render never read it, so every navigation tile was a word on an empty
    // card — the one widget whose whole job is to be recognized in a hurry.
    const iconHolder = el('span', { class: 'hd-nav__icon' });
    // One inner box carries the composition (icon top-left, label at the
    // foot — the press-card grammar every tile beside it wears) so the tile
    // itself can be a size container and the stylesheet can fold the box to
    // a row on a one-row strip: a container query cannot style the container
    // it measures, only what is inside it.
    const body = el('span', { class: 'hd-nav__body', children: [iconHolder, label] });
    /* Through `createTile` rather than by hand (batch 2, D20).
     *
     * The card was a bare <button>.hd-tile: it wore the tile's CSS and had
     * none of its measurement — no rung stamp, so `renderer.js`'s re-fit
     * broadcast reached nothing, and no fit pass. It has no entity, which is
     * why it was hand-rolled; `subject: 'none'` is what lets it come through.
     * The root becomes a <div> with the role on it, because that is where the
     * role belongs on a card that IS the control: there is no inner button to
     * hide from a screen reader and no more-info to narrow the role away from.
     *
     * `header: false` — a navigation tile draws its own icon and label in
     * `.hd-nav__body`, which is what the size container measures. */
    const { root } = createTile(ctx, {
      subject: 'none',
      header: false,
      extraClass: 'hd-tile--nav',
      body,
      role: 'button',
      onActivate: () => {
        const target = ctx.config?.target;
        if (target) ctx.navigate?.(target);
      },
      label: ctx.config?.label ?? 'Go',
    });
    root._refs = { label, iconHolder };
    this.update(root, ctx);
    return root;
  },
  update(root, ctx) {
    const { label, iconHolder } = root._refs ?? {};
    if (label) setText(label, ctx.config?.label ?? 'Go');
    // The accessible name follows the label: the card is the control, so the
    // word on it and the word a screen reader says are the same word.
    root.setAttribute('aria-label', ctx.config?.label ?? 'Go');
    if (!iconHolder) return;
    const name = ctx.config?.icon;
    const path = ICONS[name];
    if (!path) {
      iconHolder.replaceChildren();
      iconHolder.hidden = true;
      return;
    }
    iconHolder.hidden = false;
    // Keyed on the icon's *name*: an ICONS entry can be an object, and a
    // stringified one (`[object Object]`) compared equal for every icon.
    if (iconHolder.dataset.icon !== name) {
      iconHolder.replaceChildren(iconEl(path, { size: 26 }));
      iconHolder.dataset.icon = name;
    }
  },
};

// --- Tabs ------------------------------------------------------------------

/**
 * Center the current pill when the rail scrolls — the owner's binding decision,
 * "scrollable top pill rail, current room centered".
 *
 * On a held profile the rail is a scroller (`.hd-canvas[data-held] .hd-tabs`)
 * — five pages need ~594px and a phone gives ~360 — so the current tab can be
 * past the fold the moment a directive or a swipe lands on it. `nearest`
 * (edge-reveal) both under-delivered — it left the pill jammed against an edge
 * rather than centered — and never ran at all: each page change renders the
 * tabs widget *fresh*, so the reveal fired before the nav was in the document,
 * where `scrollWidth` and `clientWidth` are both 0 and the overflow guard
 * bailed. So it runs after a frame, once the box has a layout, and centers by
 * arithmetic rather than `scrollIntoView` so it plays nicely with the rail's
 * scroll-snap. A wall — where the rail never overflows — keeps `scrollLeft` at
 * 0 by the same guard, so it is a no-op by construction, not by scoping.
 */
function revealCurrentTab(root) {
  const run = () => {
    // Overflow is measured, not assumed: a rail that fits (every wall, a short
    // held board) leaves `scrollLeft` untouched, which is byte-identical to
    // never having scrolled.
    if (!(root.scrollWidth > root.clientWidth)) return;
    const pill = root.querySelector('.hd-tabs__tab.is-current');
    if (!pill) return;
    if (isRtl()) {
      // Right to left a scroller starts at its right end and scrollLeft runs
      // negative from there: move it by how far the pill sits from the middle,
      // measured on the glass, which reads the same in either direction.
      const box = root.getBoundingClientRect();
      const at = pill.getBoundingClientRect();
      root.scrollLeft += (at.left + at.width / 2) - (box.left + root.clientWidth / 2);
      return;
    }
    const target = pill.offsetLeft - (root.clientWidth - pill.offsetWidth) / 2;
    root.scrollLeft = Math.max(0, target);
  };
  // After insertion, not during it. `render()` calls `update()` before the
  // renderer has appended the nav, so measuring now reads zeros; one frame later
  // the box is real. Both nav paths land here — a pill tap and a presence board
  // switch each mount a fresh tabs widget — so both get centered.
  if (typeof requestAnimationFrame === 'function') {
    if (root._revealRaf) cancelAnimationFrame(root._revealRaf);
    root._revealRaf = requestAnimationFrame(() => {
      root._revealRaf = null;
      run();
    });
  } else {
    run();
  }
}

export const tabsWidget = {
  type: 'tabs',
  displayName: 'Page tabs',
  category: 'system',
  defaultSize: { w: 12, h: 1 },
  minSize: { w: 3, h: 1 },
  configSchema: [
    { key: 'style', type: 'select', label: 'Style', default: 'pills',
      options: ['pills', 'underline'] },
  ],
  render(ctx) {
    const root = el('nav', { class: 'hd-tabs', attrs: { 'aria-label': 'Pages' } });
    this.update(root, ctx);
    return root;
  },
  update(root, ctx) {
    root.dataset.style = ctx.config?.style ?? 'pills';
    const pages = ctx.dashboard?.pages ?? [];
    // The click handlers read the context off the element at event time (the
    // tile idiom): a button now outlives the update that made it, and a
    // handler closing over its render-time ctx would navigate with whatever
    // the board looked like back then.
    root._ctx = ctx;

    /* Rebuilt only when the page list itself changes.
     *
     * `replaceChildren` on every update meant the renderer's page-change
     * update detached the pressed tab in the middle of its own gesture — the
     * finger came down on a button that no longer existed by pointerup, so
     * the tap died and the tab "didn't stick". Which page is current is a
     * class flip on buttons that are already right, not a reason to rebuild
     * the row under the finger. */
    // JSON, not string-joins: a page name with a stray delimiter in it must
    // not make two different lists compare equal.
    const listKey = JSON.stringify(
      pages.map((page) => [page.id, page.name ?? '', page.icon ?? '']),
    );
    if (root._listKey === listKey) {
      for (const button of root.children) {
        const current = button.dataset.pageId === ctx.pageId;
        button.classList.toggle('is-current', current);
        if (current) button.setAttribute('aria-current', 'page');
        else button.removeAttribute('aria-current');
      }
      revealCurrentTab(root);
      return;
    }
    root._listKey = listKey;
    root.replaceChildren(
      ...pages.map((page) =>
        el('button', {
          class: ['hd-tabs__tab', page.id === ctx.pageId ? 'is-current' : null],
          attrs: {
            type: 'button',
            'aria-current': page.id === ctx.pageId ? 'page' : null,
            // Which page this tab *is*, not merely where it sits.
            //
            // Without it the only handle on a tab is its position, so a test
            // that clicks the nth tab can assert that something is current but
            // never that the right thing is — and a board-fit run measuring
            // page one four times over would pass exactly as loudly as a real
            // one. Position is not identity.
            'data-page-id': page.id,
          },
          children: [
            page.icon ? iconEl(page.icon, { size: 20 }) : null,
            el('span', { text: page.name, attrs: { ...NAME } }),
          ],
          on: { click: () => root._ctx?.navigate?.(page.id) },
        }),
      ),
    );
    revealCurrentTab(root);
  },
};

export const systemWidgets = [
  // The graph was registered only in the runtime's own list, so it worked
  // perfectly on a panel and was missing from the builder palette — you could
  // not place one, only inherit one from a dashboard that already had it.
  // `systemWidgets` is read by the runtime *and* the admin, which is the whole
  // point of it existing: one list, so the two cannot drift.
  graphWidget,
  energyWidget,
  headerWidget,
  dividerWidget,
  spacerWidget,
  textWidget,
  clockWidget,
  imageWidget,
  groupWidget,
  iframeWidget,
  navigationWidget,
  tabsWidget,
  statusWidget,
  scenesWidget,
  roomsWidget,
  alertsWidget,
];
