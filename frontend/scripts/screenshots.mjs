// Walks the 6-step wizard against the real pipeline (npm run dev first) and screenshots each step,
// including a framework override and the degraded rainfall path.
//   npx -y playwright@1.54 install chromium && node scripts/screenshots.mjs ../docs/screenshots
import { chromium } from 'playwright';
const out = process.argv[2];
const b = await chromium.launch();
const p = await b.newPage({ viewport: { width: 1440, height: 1024 } });
const errs = []; p.on('pageerror', e => errs.push(e.message)); p.on('console', m => m.type()==='error' && errs.push(m.text()));
const shot = n => p.screenshot({ path: `${out}/${n}.png`, fullPage: true });
const click = async (re, wait=600) => { await p.getByRole('button', { name: re }).click(); await p.waitForTimeout(wait); };
await p.goto('http://localhost:3000'); await p.waitForTimeout(1500);
await p.fill('textarea', 'What is the land cover distribution in Mobile County, Alabama?');
await click(/parse request/i, 4000); await shot('1-request');
await click(/continue to data/i, 1500); await shot('2-data');
await click(/continue to chart/i); await shot('3-chart');
await click(/continue to story/i); await shot('4-story');
await click(/continue to layout/i); await shot('5-layout');
await p.getByText('Framework 0', { exact: true }).click(); await p.waitForTimeout(4000); await shot('5-layout-override-fw0');
await click(/continue to preview/i); await shot('6-preview');
// degraded path (river gauge degrades even with PostGIS up; reload resets the store)
await p.goto('http://localhost:3000'); await p.waitForTimeout(1000);
await p.fill('textarea', 'What is the river gauge status in Mobile County, Alabama?');
await click(/parse request/i, 4000); await click(/continue to data/i, 1500); await shot('7-degraded-data');
const cont = p.getByRole('button', { name: /inspect chart|continue to chart/i }); if (await cont.count()) { await cont.click(); await p.waitForTimeout(500); const cc = p.getByRole('button', { name: /continue to story/i }); if (await cc.count()) { await cc.click(); await p.waitForTimeout(500); const cl = p.getByRole('button', { name: /continue to layout/i }); if (await cl.count()) { await cl.click(); await p.waitForTimeout(500); } } }
await shot('8-degraded-blocked');
console.log('ERRORS', JSON.stringify(errs)); await b.close();
