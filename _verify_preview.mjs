import { chromium } from 'playwright';

const base = 'http://127.0.0.1:8080/pic/theme-editor';
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
const errors = [];
page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
page.on('pageerror', e => errors.push('PAGEERR ' + e.message));

await page.goto(base, { waitUntil: 'networkidle' });
await page.waitForSelector('#preview');
await page.waitForTimeout(600);

// 监听 dragstart 是否发生
let dragStarted = false;
await page.evaluate(() => {
  window.__drag = false;
  document.addEventListener('dragstart', () => { window.__drag = true; }, true);
});

const before = await page.evaluate(() => {
  const s = document.getElementById('stage').getBoundingClientRect();
  return { top: s.top, sy: window.scrollY };
});

// 在预览图中心按下并轻微移动（复现“触摸下移”），再松开
const box = await page.locator('#preview').boundingBox();
const cx = box.x + box.width / 2, cy = box.y + box.height / 2;
await page.mouse.move(cx, cy);
await page.mouse.down();
await page.mouse.move(cx, cy + 8, { steps: 5 }); // 模拟手指轻移
await page.waitForTimeout(120);
const during = await page.evaluate(() => {
  const s = document.getElementById('stage').getBoundingClientRect();
  return { top: s.top, sy: window.scrollY };
});
await page.mouse.up();

const dragFlag = await page.evaluate(() => window.__drag);

// 点一个热区，确认浮窗仍能弹出
let popOk = false;
try {
  const reg = page.locator('.pv-region').first();
  if (await reg.count()) {
    await reg.click({ force: true });
    await page.waitForTimeout(200);
    popOk = await page.evaluate(() => !document.getElementById('pop').hidden);
  }
} catch (e) { errors.push('popErr ' + e.message); }

console.log('BEFORE   ', JSON.stringify(before));
console.log('DURING   ', JSON.stringify(during));
console.log('STAGE_MOVE_PX', (during.top - before.top).toFixed(2));
console.log('SCROLL_MOVE_PX', (during.sy - before.sy).toFixed(2));
console.log('DRAG_FIRED', dragFlag);
console.log('POP_OPENED', popOk);
console.log('CONSOLE_ERRORS', errors.length ? errors.join(' | ') : 'none');
await browser.close();
