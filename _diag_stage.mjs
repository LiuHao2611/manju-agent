import { chromium } from 'playwright';
const base = 'http://127.0.0.1:8080/pic/theme-editor';
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
await page.goto(base, { waitUntil: 'networkidle' });
await page.waitForSelector('#preview');
await page.waitForTimeout(600);

const snap = () => page.evaluate(() => {
  const r = el => { const b = el.getBoundingClientRect(); return { top: +b.top.toFixed(2), h: +b.height.toFixed(2) }; };
  const colPv = document.getElementById('colPv');
  const kids = [...colPv.children].map(c => ({ cls: c.className, ...r(c) }));
  return {
    stage: r(document.getElementById('stage')),
    shellCW: document.getElementById('shell') ? document.getElementById('shell').clientWidth : null,
    docCW: document.documentElement.clientWidth, winW: window.innerWidth,
    colPvOverflowY: getComputedStyle(colPv).overflowY,
    colPvScrollH: colPv.scrollHeight, colPvCH: colPv.clientHeight,
    kids,
  };
});

const box = await page.locator('#preview').boundingBox();
const cx = box.x + box.width / 2, cy = box.y + box.height / 2;
const before = await snap();
await page.mouse.move(cx, cy);
await page.mouse.down();
await page.waitForTimeout(100);
const after = await snap();
await page.mouse.up();

console.log('BEFORE stage.top', before.stage.top, 'AFTER stage.top', after.stage.top, 'DIFF', (after.stage.top - before.stage.top).toFixed(2));
console.log('docCW', before.docCW, '->', after.docCW, ' winW', before.winW);
console.log('colPvOverflowY', before.colPvOverflowY, ' scrollH', before.colPvScrollH, 'clientH', before.colPvCH);
console.log('KIDS before:', JSON.stringify(before.kids));
console.log('KIDS after :', JSON.stringify(after.kids));
await browser.close();
