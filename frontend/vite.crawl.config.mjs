import { resolve } from 'node:path';
import { defineConfig } from 'vite';

/** The UI crawl gate's page (crawl/index.html), built on its own: never shipped. */
export default defineConfig({
  root: resolve(import.meta.dirname),
  publicDir: false,
  logLevel: 'warn',
  build: {
    outDir: process.env.CRAWL_OUT ?? resolve(import.meta.dirname, '../.crawl-harness'),
    emptyOutDir: true,
    target: 'chrome110',
    rollupOptions: {
      input: {
        index: resolve(import.meta.dirname, 'crawl/index.html'),
        // The grid board, on demo data, for the themes' tile variants (src/harness/board-harness.js).
        board: resolve(import.meta.dirname, 'crawl/board.html'),
      },
    },
  },
});
