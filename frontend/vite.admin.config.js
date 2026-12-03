import { defineConfig } from 'vite';
import tailwindcss from '@tailwindcss/vite';
import { resolve } from 'node:path';
import { languagesPlugin } from './tools/i18n-languages.js';

/**
 * Admin/builder build — FR-B-1..6.
 *
 * Deliberately a *separate config with a separate output directory* from
 * `vite.config.js`. §13.1's guardrail is that "React is a build-time dependency
 * of `/admin` **only** — it must never ship in the runtime bundle", and the
 * cleanest way to guarantee that is for the two builds to share no entry point
 * and no output. `scripts/check-bundle-budget.mjs` then scans the runtime
 * output for framework substrings and fails the build if any appear, so the
 * separation is enforced rather than merely intended.
 *
 * No `@vitejs/plugin-react`: its current major requires Vite 8 and we are on 6,
 * and esbuild's automatic JSX runtime covers everything the builder needs. The
 * only thing given up is React Fast Refresh during `vite dev`, which is a
 * comfort rather than a capability.
 */
export default defineConfig({
  root: resolve(import.meta.dirname, 'admin'),
  publicDir: false,
  // Both builds would otherwise emit `/assets/...`, and the runtime already
  // owns that mount — the builder's HTML would request the panel's bundle.
  // Emitting into `admin-assets/` lets the server mount exactly that
  // subdirectory, so `index.html` stays behind the auth check on `/admin`
  // rather than being served by a static mount that has no auth at all.
  // Relative, so the same build works under Home Assistant's ingress prefix;
  // the server roots the shell's asset paths for the path it serves
  // (backend api/admin.py, shell_for).
  base: './',
  plugins: [languagesPlugin(), tailwindcss()],
  resolve: {
    // Mirror of tsconfig's `@/*` — the import shape shadcn/ui components are
    // generated with. Scoped to this config: the runtime build has no alias,
    // so a runtime file reaching for `@/` fails loudly instead of quietly
    // pulling React-world code across the §13.1 boundary.
    alias: { '@': resolve(import.meta.dirname, 'admin') },
  },
  esbuild: {
    jsx: 'automatic',
  },
  build: {
    outDir: resolve(import.meta.dirname, '../backend/homeframe/web/admin'),
    emptyOutDir: true,
    // The builder runs in a real browser on a laptop (§3 "thin device, heavy
    // server" applies to the *panel*), so there is no payload budget here and
    // no reason to avoid modern syntax.
    target: 'chrome120',
    sourcemap: true,
    rollupOptions: {
      input: resolve(import.meta.dirname, 'admin/index.html'),
      output: {
        // Split the vendor bundle so a builder code change does not invalidate
        // React in the browser cache on every deploy.
        manualChunks: {
          vendor: ['react', 'react-dom', 'react-dom/client'],
        },
        entryFileNames: 'admin-assets/admin-[hash].js',
        chunkFileNames: 'admin-assets/admin-[name]-[hash].js',
        assetFileNames: 'admin-assets/admin-[hash][extname]',
      },
    },
  },
});
