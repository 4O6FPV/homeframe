import { defineConfig } from '@playwright/test';

// The custom tiles' sandbox (e2e/custom-tiles-sandbox.spec.mjs) in the tablet app's
// WebView on an Android emulator (scripts/tiles-webview.sh, HF_TILES_ANDROID=1): the
// spec reaches the WebView over adb and holds it to Chromium's answers.
export default defineConfig({
  testDir: './e2e',
  testMatch: '**/custom-tiles-sandbox.spec.mjs',
  workers: 1,
  fullyParallel: false,
  // An emulator draws in software: slower than a desktop browser.
  timeout: 120000,
  expect: { timeout: 20000 },
  reporter: process.env.CI ? 'line' : [['list']],
  use: { trace: 'off', screenshot: 'off' },
  projects: [{ name: 'android-webview', use: { browserName: 'chromium' } }],
});
