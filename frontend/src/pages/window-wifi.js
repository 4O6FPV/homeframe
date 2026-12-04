/**
 * The guests' Wi-Fi card (window-menu.js opens it on a Guest screen; backend
 * moments/guest.py): the network's name and password in words, and the code a
 * phone's camera joins with. The code is drawn here as SVG from `qrcode`'s
 * module matrix, loaded only when the card opens (it is no start-up's business),
 * and built from DOM nodes, so the screens' content policy needs nothing new.
 */

import { el, setText } from '../core/dom.js';
import { t } from '../core/i18n.js';
import { label } from './window-parts.js';

const SVG = 'http://www.w3.org/2000/svg';

/** An SVG of the code for `text`: one path of the dark modules, a quiet zone of 4. */
export async function qrSvg(text) {
  const { default: QRCode } = await import('qrcode');
  const code = QRCode.create(text, { errorCorrectionLevel: 'M' });
  const size = code.modules.size;
  const quiet = 4;
  let d = '';
  for (let row = 0; row < size; row += 1) {
    for (let col = 0; col < size; col += 1) {
      if (code.modules.get(row, col)) d += `M${col + quiet} ${row + quiet}h1v1h-1z`;
    }
  }
  const box = size + quiet * 2;
  const svg = document.createElementNS(SVG, 'svg');
  svg.setAttribute('viewBox', `0 0 ${box} ${box}`);
  svg.setAttribute('class', 'hd-wifi__code');
  svg.setAttribute('role', 'img');
  svg.setAttribute('aria-label', t('wifi.code'));
  svg.setAttribute('shape-rendering', 'crispEdges');
  const back = document.createElementNS(SVG, 'rect');
  back.setAttribute('width', String(box));
  back.setAttribute('height', String(box));
  back.setAttribute('fill', '#fff');
  const dark = document.createElementNS(SVG, 'path');
  dark.setAttribute('d', d);
  dark.setAttribute('fill', '#000');
  svg.append(back, dark);
  return svg;
}

export function wifiSheet(w) {
  const api = w.live.api;
  const body = el('div', { class: 'hd-wifi' });
  const note = el('p', { class: 'hd-wifi__note' });

  async function load() {
    setText(note, t('wifi.loading'));
    body.replaceChildren(note);
    try {
      const { wifi } = await api.wifi();
      const rows = [
        label(t('wifi.network')), el('p', { class: 'hd-wifi__name', text: wifi.ssid }),
      ];
      if (wifi.password) rows.push(label(t('wifi.password')), el('p', { class: 'hd-wifi__password', text: wifi.password }));
      const words = el('div', { class: 'hd-wifi__words', children: rows });
      body.replaceChildren(words, el('p', { class: 'hd-wifi__note', text: t('wifi.scan') }));
      body.prepend(await qrSvg(wifi.qr));
    } catch {
      setText(note, t('wifi.none'));
      body.replaceChildren(note);
    }
  }

  return {
    title: t('wifi.title'),
    icon: 'wifi',
    sections: [body],
    paint: () => {},
    start: () => { load(); },
  };
}
