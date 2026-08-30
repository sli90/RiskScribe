// Walks the 6-step wizard and screenshots each step. Run: npm run dev, then
//   npx -y playwright@1.54 install chromium && node scripts/screenshots.mjs ../docs/screenshots
import { chromium } from 'playwright';
const out = process.argv[2];
const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1440, height: 1024 } });
const errs = []; p.on('pageerror', e => errs.push(e.message)); p.on('console', m => m.type()==='error' && errs.push(m.text()));
const shot = n => p.screenshot({ path: `${out}/${n}.png`, fullPage: true });
await p.goto('http://localhost:3000'); await p.waitForTimeout(1500);
await p.fill('textarea', 'What is the land cover distribution in Mobile County, Alabama?');
await shot('1-request-empty');
await p.getByRole('button', { name: /detect fields/i }).click(); await p.waitForTimeout(1200); await shot('1-request-parsed');
await p.getByRole('button', { name: /retrieve data/i }).click(); await p.waitForTimeout(1500); await shot('2-data');
await p.getByRole('button', { name: /continue to chart/i }).click(); await p.waitForTimeout(500); await shot('3-chart');
await p.getByRole('button', { name: /confirm chart/i }).click(); await p.waitForTimeout(500); await shot('4-story');
await p.getByRole('button', { name: /continue to layout/i }).click(); await p.waitForTimeout(500); await shot('5-layout');
await p.getByRole('button', { name: /continue to preview/i }).click(); await p.waitForTimeout(500); await shot('6-preview');
console.log('ERRORS', JSON.stringify(errs)); await b.close();
