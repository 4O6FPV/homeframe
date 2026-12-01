/**
 * The demo's pictures, with no server: the built-in sample landscapes (copied
 * beside the demo by vite.demo.config.js) for wallpapers and photo frames, and
 * album covers drawn here from their name, so nothing is fetched from anywhere.
 */

const SAMPLES = [
  '01-dawn-ridges.jpg', '02-still-lake.jpg', '03-dusk-sea.jpg', '04-night-hills.jpg',
  '05-autumn-valley.jpg', '06-winter-ridge.jpg', '07-desert-dunes.jpg', '08-aurora.jpg',
];

const PALETTES = [
  ['#f4b860', '#c4532d'], ['#86c5da', '#2f5d8a'], ['#c3a6e0', '#5b3f8c'], ['#9fd3a8', '#2e6b4f'],
  ['#f2a1a1', '#8c2f4a'], ['#e8d6a0', '#7a5c2e'], ['#a0c4e8', '#30406b'], ['#f0c27b', '#4b1248'],
];

function hash(text) {
  let h = 2166136261;
  for (const ch of String(text)) h = Math.imul(h ^ ch.charCodeAt(0), 16777619);
  return h >>> 0;
}

/** An album cover, drawn: two colours and a few soft shapes from its name. */
export function coverArt(seed) {
  const h = hash(seed);
  const [a, b] = PALETTES[h % PALETTES.length];
  const x = 20 + (h % 60);
  const y = 20 + ((h >> 8) % 60);
  const r = 18 + ((h >> 16) % 22);
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="512" height="512">`
    + `<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${a}"/><stop offset="1" stop-color="${b}"/></linearGradient></defs>`
    + `<rect width="100" height="100" fill="url(#g)"/>`
    + `<circle cx="${x}" cy="${y}" r="${r}" fill="#fff" fill-opacity=".18"/>`
    + `<circle cx="${100 - y}" cy="${100 - x / 2}" r="${r * 1.6}" fill="#000" fill-opacity=".10"/>`
    + `<path d="M0 ${70 + (h % 12)} Q 50 ${50 + (h % 20)} 100 ${72 + ((h >> 4) % 10)} V100 H0Z" fill="#000" fill-opacity=".16"/>`
    + '</svg>';
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
}

/** A plain picture for anything else a screen asks the server to draw. */
const BLANK = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(
  '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 9" width="1600" height="900">'
  + '<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#3b4a5c"/><stop offset="1" stop-color="#1c232c"/></linearGradient></defs>'
  + '<rect width="16" height="9" fill="url(#g)"/></svg>',
)}`;

/**
 * Where a picture the app asked the server for really comes from in the demo,
 * or null when the URL is not the server's. `root` is the demo's own folder
 * (where pictures/ is).
 */
export function pictureFor(url, root) {
  const path = url.pathname;
  const sample = path.match(/\/(?:wallpapers|tv-hub)\/img\/b\/([^/?]+)$/);
  if (sample && SAMPLES.includes(sample[1])) return `${root}/pictures/${sample[1]}`;
  if (/\/api\/media\/cover$/.test(path)) {
    const inner = url.searchParams.get('url') ?? path;
    const seed = decodeURIComponent(inner.split('/').pop() ?? inner).replace(/\.\w+$/, '');
    return coverArt(seed);
  }
  if (/\/api\/(photos|wallpapers|tv-hub)\//.test(path)) {
    return `${root}/pictures/${SAMPLES[hash(path) % SAMPLES.length]}`;
  }
  return BLANK;
}

export { SAMPLES };
