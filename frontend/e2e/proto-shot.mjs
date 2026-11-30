/** A screenshot of the prototype's own screen, on a named device and tab. */
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { chromium } from '@playwright/test';

import { openTab, putOnDevice } from './proto-device.mjs';

const [device, tab, out] = process.argv.slice(2);
const b = await chromium.launch();
const p = await b.newPage({ viewport: { width: 1600, height: 1000 } });
await p.goto(pathToFileURL(resolve(import.meta.dirname, '../../docs/north-star/v2-prototype.html')).href,
  { waitUntil: 'load' });
await p.waitForTimeout(2200);
await putOnDevice(p, device, 'day');
if (tab && tab !== '-') await openTab(p, tab);
await p.locator('.screen').screenshot({ path: out });
console.log('wrote', out);
await b.close();
