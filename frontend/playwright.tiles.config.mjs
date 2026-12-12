import { defineConfig, devices } from '@playwright/test';

// The custom tiles' sandbox (e2e/custom-tiles-sandbox.spec.mjs, scripts/tiles-sandbox.sh)
// in each engine a screen can be: Chromium (walls, tablets, TVs), Firefox, and
// WebKit (iPads and iPhones). One browser at a time: the spec's servers count
// what reaches them.
export default defineConfig({
  testDir: './e2e',
  testMatch: '**/custom-tiles-sandbox.spec.mjs',
  workers: 1,
  fullyParallel: false,
  timeout: 60000,
  expect: { timeout: 10000 },
  reporter: process.env.CI ? 'line' : [['list']],
  use: { trace: 'retain-on-failure', screenshot: 'only-on-failure' },
  projects: [
    { name: 'chromium', use: { ...devices['Desktop Chrome'] } },
    { name: 'firefox', use: { ...devices['Desktop Firefox'] } },
    { name: 'webkit', use: { ...devices['Desktop Safari'] } },
  ],
});
