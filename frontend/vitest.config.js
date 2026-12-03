import { defineConfig } from 'vitest/config';
import { resolve } from 'node:path';
import { languagesPlugin } from './tools/i18n-languages.js';

/* One time zone for every run, set before the forks start so each inherits it
 * (Node reads TZ at startup). The host's zone decided which day a UTC instant
 * fell on; the guard run in ci.sh picks another through HOMEFRAME_TEST_TZ.
 * The instant itself is test-clock.js's. */
process.env.TZ = process.env.HOMEFRAME_TEST_TZ || 'UTC';

/**
 * Separate from vite.config.js because that one sets `root` to the runtime
 * entry directory for the build; tests live alongside the sources.
 */
export default defineConfig({
  // The languages manifest, made from the catalogs (src/core/i18n.js imports it).
  plugins: [languagesPlugin()],
  esbuild: { jsx: 'automatic' },
  resolve: {
    // Mirror of vite.admin.config.js — the shadcn/ui components under
    // admin/components/ui import through `@/`, and a test that mounts a
    // screen pulling one in has to resolve it the same way the build does.
    alias: { '@': resolve(import.meta.dirname, 'admin') },
  },
  test: {
    environment: 'jsdom',
    /* A collector, for the one test that measures reachability.
     *
     * `src/runtime/retention.test.js` asserts that a page change does not keep
     * the page it replaced, which can only be asked of a real garbage
     * collector — and `globalThis.gc` exists only under `--expose-gc`. Set for
     * every worker rather than per file because vitest runs each file in a
     * forked worker and there is no per-file way to add a V8 flag. (Vitest 4
     * moved this from `poolOptions.forks.execArgv` to `test.execArgv`, and an
     * unknown key is ignored silently: that is what the guard below is for.) The test asserts
     * the flag is present before it asserts anything else, so a config change
     * that loses this cannot turn it into a green no-op. */
    execArgv: ['--expose-gc'],
    // `.js` in admin too: the stylesheet-collision test reads files off disk,
    // so it is plain JavaScript, and a glob that only matched `.ts` silently
    // dropped it from the run when it was renamed — a test not running is
    // worse than one failing, because nothing says so.
    // `runtime/` holds the panel's entry point, and it was outside this glob —
    // so `main.js` had never been tested at all. That is the file where a fatal
    // boot error is either caught or turns three wall panels into empty shells.
    include: ['src/**/*.test.js', 'runtime/**/*.test.js', 'admin/**/*.test.{js,ts,tsx}',
      // The cascade gate lives beside the analyzer it gates on.
      'tools/**/*.test.js',
      // The in-browser demo's stand-in server (demo/shim).
      'demo/**/*.test.js'],
    globals: true,
    // The suite runs on the house server beside its other work (camera
    // decoding, the screen crawler), where a jsdom render can take seconds.
    // At vitest's 5 s default, Pictures' "renames on blur" failed at 5042 ms
    // twice (2026-10-28, 2026-10-29) while passing alone; a test that is slow
    // under load is not wrong. 15 s still catches a hang.
    testTimeout: 15_000,
    setupFiles: ['./test-setup.js'],
    // afterEach hooks in the order they were registered, so Testing Library's
    // unmount (registered when a test file imports it) runs before the file's
    // own mockReset. Vitest's default runs them newest first: the page stayed
    // mounted across an await while its mocks were reset, and a pending effect
    // calling a reset mock threw "reading 'then'" into the next test — the
    // SetupGuide resume flake (captured 2026-10-31).
    sequence: { hooks: 'list' },
    // What `vi.useFakeTimers()` replaces: vitest 2's list. Vitest 3 and later
    // fake every timer the environment has, requestAnimationFrame and
    // performance included, so `vi.getTimerCount()` counted settleRepaint's
    // frames (core/motion.js) and the screensaver's "no timer left behind"
    // tests read 1 for 0. A test that wants frames faked asks for them.
    fakeTimers: {
      toFake: ['setTimeout', 'clearTimeout', 'setImmediate', 'clearImmediate',
        'setInterval', 'clearInterval', 'Date'],
    },
    coverage: {
      provider: 'v8',
      include: ['src/**/*.js', 'runtime/**/*.js'],
      exclude: ['src/**/*.test.js', 'runtime/**/*.test.js'],
    },
  },
});
