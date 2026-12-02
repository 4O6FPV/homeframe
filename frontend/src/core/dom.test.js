/**
 * Safe DOM construction — FR-SEC-6.
 *
 * The M1 adversarial pass is "XSS via attributes/friendly-names". These are
 * those payloads, asserted not to execute.
 */

import { describe, expect, it, vi } from 'vitest';
import { bdi, el, icon, NAME, pageText, replaceChildren, resolvePicture, safeUrl, setText, watchPageText } from './dom.js';

const XSS_STRINGS = [
  '<script>window.__pwned = true</script>',
  '<img src=x onerror="window.__pwned = true">',
  '"><script>window.__pwned=1</script>',
  "';window.__pwned=1;//",
  '<svg/onload=window.__pwned=1>',
  '<iframe src="javascript:window.__pwned=1"></iframe>',
  '</div><script>window.__pwned=1</script><div>',
];

describe('el()', () => {
  it('inserts text as a text node, never as markup', () => {
    for (const payload of XSS_STRINGS) {
      const node = el('div', { text: payload });
      expect(node.querySelector('script')).toBeNull();
      expect(node.querySelector('img')).toBeNull();
      expect(node.textContent).toBe(payload);
      expect(node.childNodes[0].nodeType).toBe(Node.TEXT_NODE);
    }
    expect(window.__pwned).toBeUndefined();
  });

  it('drops event-handler attributes', () => {
    const node = el('div', {
      attrs: { onclick: 'window.__pwned=1', onerror: 'window.__pwned=1', ONLOAD: 'x' },
    });
    expect(node.getAttribute('onclick')).toBeNull();
    expect(node.getAttribute('onerror')).toBeNull();
    expect(node.getAttribute('ONLOAD')).toBeNull();
  });

  it('drops a raw style attribute but honours the style option', () => {
    const node = el('div', {
      attrs: { style: 'background:url(javascript:alert(1))' },
      style: { color: 'red' },
    });
    expect(node.getAttribute('style')).not.toContain('javascript');
    expect(node.style.color).toBe('red');
  });

  it('renders ordinary attributes normally', () => {
    const node = el('a', { attrs: { 'data-x': '1', title: 'hello', href: '/safe' } });
    expect(node.getAttribute('data-x')).toBe('1');
    expect(node.getAttribute('title')).toBe('hello');
    expect(node.getAttribute('href')).toBe('/safe');
  });

  it('accepts class names as a string, a space-separated string, or an array', () => {
    // Regression: `classList.add` throws on a token containing whitespace, so
    // a widget author writing class: 'a b' would crash the render.
    expect([...el('div', { class: 'a' }).classList]).toEqual(['a']);
    expect([...el('div', { class: 'a b' }).classList]).toEqual(['a', 'b']);
    expect([...el('div', { class: ['a', 'b c', null, false] }).classList]).toEqual(
      ['a', 'b', 'c'],
    );
  });

  it('attaches listeners and children', () => {
    const spy = vi.fn();
    const node = el('div', {
      children: [el('span', { text: 'a' }), null, false, el('span', { text: 'b' })],
      on: { click: spy },
    });
    expect(node.children).toHaveLength(2);
    node.click();
    expect(spy).toHaveBeenCalledOnce();
  });
});

describe('safeUrl()', () => {
  it.each([
    'javascript:alert(1)',
    'JavaScript:alert(1)',
    '  javascript:alert(1)',
    'vbscript:msgbox(1)',
    'data:text/html,<script>alert(1)</script>',
    'data:text/html;base64,PHNjcmlwdD4=',
    'file:///etc/passwd',
    '',
    '   ',
    null,
    undefined,
    123,
  ])('rejects %s', (value) => {
    expect(safeUrl(value)).toBeNull();
  });

  it.each([
    'https://example.com/x.png',
    'http://192.0.2.5:8123/api/camera',
    '/local/photo.jpg',
    './relative.png',
    '#anchor',
    'data:image/png;base64,iVBORw0KGgo=',
    'mailto:someone@example.com',
  ])('allows %s', (value) => {
    expect(safeUrl(value)).not.toBeNull();
  });

  it('treats protocol-relative URLs as absolute, not relative', () => {
    // `//evil.com` is not a relative path — it inherits the page scheme and
    // goes off-origin.
    const result = safeUrl('//evil.com/x.png');
    expect(result).toContain('evil.com');
    expect(result.startsWith('http')).toBe(true);
  });

  it('refuses an unsafe URL in a URL-bearing attribute', () => {
    const anchor = el('a', { attrs: { href: 'javascript:window.__pwned=1' } });
    expect(anchor.getAttribute('href')).toBeNull();

    const img = el('img', { attrs: { src: 'data:text/html,<script>x</script>' } });
    expect(img.getAttribute('src')).toBeNull();
  });
});

describe('resolvePicture()', () => {
  /* HA emits `entity_picture` relative to the HASS host. On a panel that path
   * resolves against the Homeframe server and 404s — silently, because a failed
   * image paint says nothing — so host-relative pictures ride through the
   * backend's proxy instead, with the raw value as a cache-busting `v`. */
  it('routes a HASS-host-relative picture through the backend proxy', () => {
    expect(resolvePicture('media_player.office', '/api/media_player_proxy/office?token=abc')).toBe(
      '/api/ha/picture?entity_id=media_player.office&v='
        + encodeURIComponent('/api/media_player_proxy/office?token=abc'),
    );
  });

  it('passes an absolute URL straight through — a CDN cover loads from anywhere', () => {
    expect(resolvePicture('media_player.a', 'https://i.scdn.co/image/abc'))
      .toBe('https://i.scdn.co/image/abc');
  });

  it('says null when there is no picture, so callers keep their glyphs', () => {
    expect(resolvePicture('media_player.a', undefined)).toBeNull();
    expect(resolvePicture('media_player.a', null)).toBeNull();
    expect(resolvePicture('media_player.a', '')).toBeNull();
  });

  it('refuses what safeUrl refuses (FR-SEC-6)', () => {
    expect(resolvePicture('media_player.a', 'javascript:alert(1)')).toBeNull();
  });

  it('does not mistake protocol-relative for host-relative', () => {
    // `//evil.com` inherits the page scheme and goes off-origin; it must be
    // treated as the absolute URL it is, not proxied as a HASS path.
    expect(resolvePicture('media_player.a', '//evil.com/x.png')).not.toContain('/api/ha/picture');
  });
});

describe('setText()', () => {
  it('escapes and avoids redundant writes', () => {
    const node = el('div');
    setText(node, '<b>not bold</b>');
    expect(node.querySelector('b')).toBeNull();
    expect(node.textContent).toBe('<b>not bold</b>');

    setText(node, null);
    expect(node.textContent).toBe('');
  });
});

describe('icon()', () => {
  it('builds inert SVG geometry from path data', () => {
    const svg = icon('M1 1 L2 2');
    expect(svg.tagName.toLowerCase()).toBe('svg');
    expect(svg.querySelector('path').getAttribute('d')).toBe('M1 1 L2 2');
  });

  it('does not parse a hostile path as markup', () => {
    const svg = icon('"><script>window.__pwned=1</script>');
    expect(svg.querySelector('script')).toBeNull();
    expect(window.__pwned).toBeUndefined();
  });

  it('coerces a non-string path to empty rather than throwing', () => {
    expect(icon(null).querySelector('path').getAttribute('d')).toBe('');
  });

  it('renders a stroke glyph in the artifact language: 1.8, round, no fill', () => {
    // tile_anatomy.icon.treatment: "full-hue 24px stroke glyph (stroke-width
    // 1.8, fill none)" — the v2 outline set's whole rendering contract.
    const path = icon({ d: 'M4 4h16', stroke: true }).querySelector('path');
    expect(path.getAttribute('d')).toBe('M4 4h16');
    expect(path.getAttribute('fill')).toBe('none');
    expect(path.getAttribute('stroke')).toBe('currentColor');
    expect(path.getAttribute('stroke-width')).toBe('1.8');
    expect(path.getAttribute('stroke-linecap')).toBe('round');
    expect(path.getAttribute('stroke-linejoin')).toBe('round');
  });

  it('keeps legacy string paths filled, and a hostile stroke object inert', () => {
    expect(icon('M1 1 L2 2').querySelector('path').getAttribute('fill'))
      .toBe('currentColor');
    const hostile = icon({ d: '"><script>window.__pwned=2</script>', stroke: true });
    expect(hostile.querySelector('script')).toBeNull();
    expect(window.__pwned).toBeUndefined();
    expect(icon({ d: 42, stroke: true }).querySelector('path').getAttribute('d')).toBe('');
  });
});

describe('replaceChildren()', () => {
  it('clears then appends', () => {
    const node = el('div', { children: [el('span'), el('span')] });
    replaceChildren(node, el('p', { text: 'only' }));
    expect(node.children).toHaveLength(1);
    expect(node.textContent).toBe('only');
  });
});

describe('nested class arrays (#119 root cause)', () => {
  it('flattens rather than stringifying with commas', () => {
    // String(['a', null]) is "a," — a token no selector matches. Every group
    // tile in the house carried `hd-tile--group,` and the modifier's whole
    // stylesheet was dead while the tile looked fine off the generic rules.
    const node = el('div', { class: ['hd-tile', ['hd-tile--group', null]] });
    expect([...node.classList]).toEqual(['hd-tile', 'hd-tile--group']);
    expect(node.matches('.hd-tile--group')).toBe(true);
  });
});

describe('el() string styles', () => {
  /* A string used to enumerate through Object.entries as single characters and
   * apply nothing — silently. The media scrub bar read 100% at every position
   * and the ambient temperature bands never painted. */
  it('applies a style given as a string, including custom properties', () => {
    const node = el('i', { style: 'width:42.5%;--a:10%;--b:80%' });
    expect(node.style.width).toBe('42.5%');
    expect(node.style.getPropertyValue('--a')).toBe('10%');
    expect(node.style.getPropertyValue('--b')).toBe('80%');
  });

  it('still applies object styles property by property', () => {
    const node = el('i', { style: { width: '13%', '--x': '1' } });
    expect(node.style.width).toBe('13%');
    expect(node.style.getPropertyValue('--x')).toBe('1');
  });

  /* The same silent-no-op shape, one layer down. `setProperty` speaks CSS, so
   * `setProperty('backgroundImage', …)` applies nothing and reports nothing —
   * every recipe card drew a gray rectangle where a photograph should have
   * been, and the element had a `style` option that looked correct. */
  it('accepts a JavaScript property name, because every caller writes one', () => {
    const node = el('i', { style: { backgroundImage: 'url("/a.webp")' } });
    expect(node.style.backgroundImage).toBe('url("/a.webp")');
  });

  it('does not mangle a custom property into a CSS one', () => {
    const node = el('i', { style: { '--hd-Glance-N': '4' } });
    expect(node.style.getPropertyValue('--hd-Glance-N')).toBe('4');
  });
});

describe('names a person gave something (right-to-left isolation)', () => {
  it('NAME gives an element that holds only a name dir="auto"', () => {
    const node = el('b', { text: 'שירה (אורחת)', attrs: { ...NAME } });
    expect(node.getAttribute('dir')).toBe('auto');
    expect(node.textContent).toBe('שירה (אורחת)');
  });
  it('NAME cannot be changed by a caller', () => {
    expect(Object.isFrozen(NAME)).toBe(true);
  });
  it('bdi() isolates a name inside a sentence and keeps the text around it', () => {
    const line = el('p', { children: [bdi('سارة 2', { class: 'who' }), document.createTextNode(' is home')] });
    const name = line.querySelector('bdi');
    expect(name.className).toBe('who');
    expect(name.textContent).toBe('سارة 2');
    expect(line.textContent).toBe('سارة 2 is home');
  });
  it('bdi() of nothing is an empty isolate, not "null"', () => {
    expect(bdi(null).textContent).toBe('');
    expect(bdi(undefined).textContent).toBe('');
  });
});

describe('pageText(): English on a right-to-left page', () => {
  const LRI = '⁦';
  const PDI = '⁩';
  const rtl = (fn) => {
    document.documentElement.setAttribute('dir', 'rtl');
    try { fn(); } finally { document.documentElement.removeAttribute('dir'); }
  };

  it('changes nothing on a left-to-right page', () => {
    expect(pageText('1 of 2 on')).toBe('1 of 2 on');
    expect(el('span', { text: '54°, partly cloudy' }).textContent).toBe('54°, partly cloudy');
  });

  it('isolates an English sentence whose number or stop would move', () => rtl(() => {
    expect(pageText('1 of 2 on')).toBe(`${LRI}1 of 2 on${PDI}`);
    expect(pageText('Done.')).toBe(`${LRI}Done.${PDI}`);
    expect(pageText('Turn ⁨Kitchen⁩ off')).toBe(`${LRI}Turn ⁨Kitchen⁩ off${PDI}`);
    expect(el('span', { text: '54°, partly cloudy' }).textContent).toBe(`${LRI}54°, partly cloudy${PDI}`);
    const node = el('span');
    setText(node, '2 blinds open');
    expect(node.textContent).toBe(`${LRI}2 blinds open${PDI}`);
  }));

  it('leaves words alone, Arabic, numbers and text that already says its direction', () => rtl(() => {
    expect(pageText('Lights off')).toBe('Lights off');
    expect(pageText('كل شيء مؤمّن')).toBe('كل شيء مؤمّن');
    expect(pageText('⁨Alex⁩ في المنزل')).toBe('⁨Alex⁩ في المنزل');
    expect(pageText('3:09')).toBe('3:09');
    expect(pageText('78%')).toBe('78%');
    expect(pageText(`${LRI}Done.${PDI}`)).toBe(`${LRI}Done.${PDI}`);
    expect(pageText('‮Hi‬')).toBe('‮Hi‬');
  }));

  it('watches a right-to-left page for English written straight into the text', async () => {
    document.documentElement.setAttribute('dir', 'rtl');
    const node = document.createElement('p');
    document.body.appendChild(node);
    watchPageText(true);
    try {
      node.textContent = 'Starts in every room that can play.';
      await new Promise((resolve) => setTimeout(resolve, 0));
      expect(node.textContent).toBe(`${LRI}Starts in every room that can play.${PDI}`);
      node.firstChild.nodeValue = '3 rooms';
      await new Promise((resolve) => setTimeout(resolve, 0));
      expect(node.textContent).toBe(`${LRI}3 rooms${PDI}`);
    } finally {
      watchPageText(false);
      node.remove();
      document.documentElement.removeAttribute('dir');
    }
    node.textContent = '3 rooms';
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(node.textContent).toBe('3 rooms');
  });
});
