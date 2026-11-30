import { chromium } from '@playwright/test';
const b = await chromium.connectOverCDP(`http://127.0.0.1:${process.argv[2]}`);
const pages = b.contexts().flatMap(c => c.pages());
await pages[0].goto('about:blank');
console.log('now at:', pages[0].url());
await b.close();
