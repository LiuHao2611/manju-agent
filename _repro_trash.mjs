import { chromium } from 'playwright';
import fs from 'node:fs';
const OUT = 'D:/AI/manju_agent/_shots';
fs.mkdirSync(OUT, { recursive: true });

const browser = await chromium.launch({ headless: true });
try {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  const errs = [];
  page.on('console', m => { if (m.type() === 'error') errs.push(m.text()); });
  page.on('pageerror', e => errs.push('PAGEERROR: ' + (e.stack || e.message)));

  await page.goto('http://127.0.0.1:8099/txt2img', { waitUntil: 'domcontentloaded', timeout: 30000 });
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.waitForSelector('.segment-tabs', { timeout: 10000 });
  await page.waitForTimeout(1000);

  async function clickTab(text) {
    await page.locator('.res-tabs span', { hasText: text }).first().click({ timeout: 5000 });
    await page.waitForTimeout(900);
  }

  await clickTab('历史记录');
  const histState = await page.evaluate(() => {
    const grid = document.querySelector('.asset-grid');
    return { gridCards: document.querySelectorAll('.asset-card').length, empty: !!document.querySelector('.empty') };
  });
  console.log('HISTORY_STATE:', JSON.stringify(histState));

  await clickTab('回收站');
  const trashState = await page.evaluate(() => {
    const grid = document.querySelector('.asset-grid');
    return {
      gridCards: document.querySelectorAll('.asset-card').length,
      empty: !!document.querySelector('.empty'),
      bodyLen: document.body.innerText.length,
      appHtmlLen: (document.querySelector('#app')?.innerHTML || '').length,
    };
  });
  console.log('TRASH_STATE:', JSON.stringify(trashState));

  await page.screenshot({ path: `${OUT}/repro_trash.png`, fullPage: false });
  console.log('ERRORS:', JSON.stringify(errs.slice(0, 8), null, 2));
} finally {
  await browser.close();
}
console.log('DONE');