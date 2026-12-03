import { defineConfig } from 'vite';
import { resolve } from 'node:path';
import { legacyStylesheet } from './scripts/legacy-css.mjs';
import { languagesPlugin } from './tools/i18n-languages.js';

/**
 * Runtime build — NFR-2.
 *
 * This config builds ONLY the panel runtime. It has no framework dependency
 * and must never acquire one: NFR-2 caps the runtime at ~300 KB gzip, and the
 * M1 exit gate tests that builder assets are not shipped to the runtime. The
 * React admin gets its own config in M3 with its own output directory.
 *
 * Output goes into the backend's static directory so the FastAPI app serves it
 * from the same origin — no CORS, and one thing to deploy.
 */
export default defineConfig({
  root: resolve(import.meta.dirname, 'runtime'),
  // Relative, so a preview opened inside Home Assistant (ingress) finds its
  // assets and fonts; the server roots the shell's paths for where it is
  // served (backend api/runtime.py, root_assets).
  base: './',
  publicDir: false,
  // A copy of the stylesheet for a browser without color-mix() (an iPad on
  // iOS 15): beside the modern one, never named in index.html.
  plugins: [languagesPlugin(), legacyStylesheet()],
  build: {
    outDir: resolve(import.meta.dirname, '../backend/homeframe/web/runtime'),
    emptyOutDir: true,
    // Panels are pinned Chromium on Pi OS; no legacy transpilation tax.
    target: 'chrome110',
    cssCodeSplit: false,
    sourcemap: true,
    rollupOptions: {
      input: resolve(import.meta.dirname, 'runtime/index.html'),
      output: {
        // One chunk: the panel loads the whole dashboard engine anyway, and
        // extra requests cost more on a Pi than the bytes saved.
        manualChunks: undefined,
        entryFileNames: 'assets/runtime-[hash].js',
        chunkFileNames: 'assets/runtime-[hash].js',
        assetFileNames: 'assets/runtime-[hash][extname]',
      },
    },
  },
  test: {
    environment: 'jsdom',
    include: ['../src/**/*.test.js', 'src/**/*.test.js'],
    globals: true,
  },
});
