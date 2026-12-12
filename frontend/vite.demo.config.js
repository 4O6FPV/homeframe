import { readdirSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import tailwindcss from '@tailwindcss/vite';
import { defineConfig } from 'vite';
import { languagesPlugin } from './tools/i18n-languages.js';

/**
 * The in-browser demo (docs/DEMO.md, "In-browser demo"): the real screens and
 * the real admin, built from the same source as the server's, over a stand-in
 * server that runs in the visitor's browser (demo/shim). Published under the
 * docs site's /demo/ by .github/workflows/docs.yml; never shipped in the image.
 *
 *   npm run build:demo                 -> ../.demo-site/demo/
 *   DEMO_OUT=/somewhere npm run build:demo
 *   DEMO_ONLY=app DEMO_OUT=...         the board page alone: what the tablet app
 *                                      bundles for "Try a demo house"
 *                                      (tv-app/scripts/demo-assets.sh)
 *
 * Everything lands under demo/ in the output, assets included, so the folder
 * drops into the docs site beside MkDocs' own assets/ without touching them.
 * Each board also gets a page of its own (demo/dashboards/<id>.html, a copy of
 * the board page), because the admin's previews open `/dashboards/<id>`; GitHub
 * Pages serves `<id>.html` for that path.
 */
const here = import.meta.dirname;
const capture = JSON.parse(readFileSync(resolve(here, 'demo/fixtures/capture.json'), 'utf8'));
const boards = [...new Set([
  ...Object.values(capture.panels ?? {}),
  ...(capture.http['/api/dashboards']?.body?.dashboards ?? []).map((b) => b.id),
  // The house without Home Assistant (demo/shim/server.js STANDALONE_BOARD).
  'standalone-window',
])].filter((id) => /^[a-z0-9-]+$/.test(id ?? ''));
const SAMPLES = resolve(here, '../backend/homeframe/pictures/samples');
const BRAND = resolve(here, '../docs/brand');
const MEDIA = resolve(here, 'demo/media');

/** The sample pictures and the brand marks beside the demo, and a page per board. */
function demoFiles() {
  return {
    name: 'homeframe-demo-files',
    // After Vite's own HTML plugin has put the pages in the bundle.
    enforce: 'post',
    generateBundle(_options, bundle) {
      for (const name of readdirSync(SAMPLES).filter((f) => f.endsWith('.jpg'))) {
        this.emitFile({ type: 'asset', fileName: `demo/pictures/${name}`, source: readFileSync(resolve(SAMPLES, name)) });
      }
      for (const name of ['mark-dark.svg', 'mark-light.svg', 'lockup-dark.svg', 'lockup-light.svg', 'favicon.svg']) {
        this.emitFile({ type: 'asset', fileName: `demo/brand/${name}`, source: readFileSync(resolve(BRAND, name)) });
      }
      const page = bundle['demo/app/index.html'];
      if (!page) throw new Error('demo: the board page was not built');
      // Same depth as app/index.html, so its relative asset paths hold.
      for (const id of boards) {
        this.emitFile({ type: 'asset', fileName: `demo/dashboards/${id}.html`, source: page.source });
      }
      this.emitFile({ type: 'asset', fileName: 'demo/boards.json', source: JSON.stringify(boards) });
      // The tablet app's bundle is the board alone: the landing page's files stay out of it.
      if (process.env.DEMO_ONLY === 'app') return;
      // The TV app's own screens (tools/demo/tv_shots.py) and the e-ink pictures the
      // server's renderer drew (tools/demo/capture.py), fetched only when shown.
      for (const name of readdirSync(MEDIA).filter((f) => /\.(webp|json)$/.test(f))) {
        this.emitFile({ type: 'asset', fileName: `demo/media/${name}`, source: readFileSync(resolve(MEDIA, name)) });
      }
      for (const shot of capture.eink ?? []) {
        if (!/^eink\/[\w.-]+\.png$/.test(shot.file ?? '')) continue;
        this.emitFile({ type: 'asset', fileName: `demo/${shot.file}`, source: readFileSync(resolve(here, 'demo/fixtures', shot.file)) });
      }
      // The landing page's themes: the catalog, and each compiled theme on its own,
      // so the landing page never loads the whole capture (a phone's first load).
      // The house's language and units, for the landing page's own choices (the e-ink picture).
      const look = Object.values(capture.sockets ?? {}).flat().find((f) => f?.type === 'hello')?.appearance ?? {};
      const houseLook = { locale: look.locale, temperature_unit: look.temperature_unit };
      const catalog = (capture.http['/api/themes']?.body?.themes ?? []).filter((t) => t.shipped)
        .map(({ id, name, description, swatch }) => ({ id, name, description, swatch }));
      this.emitFile({ type: 'asset', fileName: 'demo/themes.json', source: JSON.stringify({
        themes: catalog, eink: capture.eink ?? [], captured_at: capture.captured_at, appearance: houseLook, rooms: capture.http['/api/rooms']?.body?.rooms?.map(({ id, name, board_id: board }) => ({ id, name, board })) ?? [] }) });
      for (const { id } of catalog) {
        const compiled = capture.http[`/api/themes/${id}`]?.body?.compiled;
        if (compiled) this.emitFile({ type: 'asset', fileName: `demo/themes/${id}.json`, source: JSON.stringify(compiled) });
      }
    },
  };
}

export default defineConfig({
  // The frontend folder, as the other builds: Tailwind finds the admin's classes from here.
  root: here,
  base: './',
  publicDir: false,
  logLevel: 'warn',
  plugins: [languagesPlugin(), tailwindcss(), demoFiles()],
  resolve: { alias: { '@': resolve(here, 'admin') } },
  esbuild: { jsx: 'automatic' },
  build: {
    outDir: process.env.DEMO_OUT ?? resolve(here, '../.demo-site'),
    emptyOutDir: true,
    assetsDir: 'demo/assets',
    target: 'chrome110',
    sourcemap: false,
    chunkSizeWarningLimit: 4000,
    rollupOptions: {
      // React's libraries mark themselves "use client"; that means nothing to a bundle.
      onwarn(warning, warn) {
        if (warning.code !== 'MODULE_LEVEL_DIRECTIVE') warn(warning);
      },
      input: process.env.DEMO_ONLY === 'app' ? { app: resolve(here, 'demo/app/index.html') } : {
        landing: resolve(here, 'demo/index.html'),
        app: resolve(here, 'demo/app/index.html'),
        admin: resolve(here, 'demo/admin/index.html'),
        pair: resolve(here, 'demo/pair/index.html'),
      },
    },
  },
});
