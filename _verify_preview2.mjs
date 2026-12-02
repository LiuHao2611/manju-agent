import { chromium } from 'playwright';

const base = 'http://127.0.0.1:8080/pic/theme-editor';
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
await page.goto(base, { waitUntil: 'networkidle' });
await page.waitForSelector('#preview');
await page.waitForTimeout(600);

function snap(tag) {
  return page.evaluate((t) => {
    const g = id => { const e = document.getElementById(id); const r = e.getBoundingClientRect(); const cs = getComputedStyle(e); return { top: +r.top.toFixed(2), transform: cs.transform, ta: cs.touchAction, pe: cs.pointerEvents, ud: cs.webkitUserDrag }; };
    return { tag: t, stage: g('stage'), colPv: g('colPv'), bodyTop: +document.body.getBoundingClientRect().top.toFixed(2), sy: window.scrollY };
  }, tag);
}

const box = await page.locator('#preview').boundingBox();
const cx = box.x + box.width / 2, cy = box.y + box.height / 2;

const b0 = await snap('before');
await page.mouse.move(cx, cy);
await page.mouse.down();                 // 仅按下，不移动
await page.waitForTimeout(120);
const b1 = await snap('mousedown-only');
await page.mouse.move(cx, cy + 8, { steps: 5 });
await page.waitForTimeout(120);
const b2 = await snap('mousedown+move');
await page.mouse.up();
await page.waitForTimeout(120);
const b3 = await snap('after-up');

for (const s of [b0, b1, b2, b3]) console.log(JSON.stringify(s));
await browser.close();
