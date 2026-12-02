import { chromium } from 'playwright';
const base = 'http://127.0.0.1:8080/pic/theme-editor';
const browser = await chromium.launch();

async function run(label, opts) {
  const ctx = await browser.newContext(opts);
  const page = await ctx.newPage();
  const errs = [];
  page.on('console', m => { if (m.type() === 'error') errs.push(m.text()); });
  page.on('pageerror', e => errs.push('PAGEERR ' + e.message));
  await page.goto(base, { waitUntil: 'networkidle' });
  await page.waitForSelector('#preview');
  await page.waitForTimeout(500);
  await page.evaluate(() => { window.__drag = false; document.addEventListener('dragstart', () => { window.__drag = true; }, true); });

  const stageTop = () => page.evaluate(() => +document.getElementById('stage').getBoundingClientRect().top.toFixed(2));
  const scrollY = () => page.evaluate(() => window.scrollY);

  let dragFired = false, popOk = false, stageMove = 0, scrollMove = 0;

  const box = await page.locator('#preview').boundingBox();
  const cx = box.x + box.width / 2, cy = box.y + box.height / 2;

  if (opts.hasTouch) {
    // 触摸：按下-轻微移动-松开（复现“触摸下移又弹回”）
    await page.touchscreen.tap(cx, cy); // 先触发合成 hover
    await page.evaluate(() => { const t = document.createEvent('TouchEvent'); });
    const before = await stageTop();
    // 模拟触摸拖动
    await page.mouse.move(cx, cy);
    await page.mouse.down();
    await page.mouse.move(cx, cy + 10, { steps: 5 });
    await page.waitForTimeout(120);
    const during = await stageTop();
    await page.mouse.up();
    stageMove = +(during - before).toFixed(2);
    scrollMove = await scrollY();
  } else {
    const before = await stageTop();
    await page.mouse.move(cx, cy);
    await page.mouse.down();
    await page.mouse.move(cx, cy + 10, { steps: 5 });
    await page.waitForTimeout(120);
    const during = await stageTop();
    await page.mouse.up();
    stageMove = +(during - before).toFixed(2);
    scrollMove = await scrollY();
  }
  dragFired = await page.evaluate(() => window.__drag);

  // 点热区弹浮窗
  try {
    const reg = page.locator('.pv-region').first();
    if (await reg.count()) { await reg.click({ force: true }); await page.waitForTimeout(200); popOk = await page.evaluate(() => !document.getElementById('pop').hidden); }
  } catch (e) { errs.push('popErr ' + e.message); }

  console.log(`[${label}] stageMove=${stageMove}px scrollMove=${scrollMove}px dragFired=${dragFired} popOpened=${popOk} errors=${errs.length ? errs.join('|') : 'none'}`);
  await ctx.close();
}

await run('mouse', {});
await run('touch', { hasTouch: true, isMobile: true });
await browser.close();
