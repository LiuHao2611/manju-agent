/**
 * 验收：预览热区标题标签按需显示——默认全部隐藏（不遮挡画面），
 *       鼠标压住哪个热区才显示哪个（且与点击命中是同一个），选中（浮窗）保持显示。
 *
 * 运行：cd D:\AI\manju_agent && node tests/verify_region_labels.mjs
 */
import { chromium } from 'playwright';

const URL = 'http://127.0.0.1:8080/pic/theme-editor';
const checks = [];
const ok = (name, cond, extra = '') => {
  checks.push({ name, pass: !!cond });
  console.log(`${cond ? 'PASS' : 'FAIL'}  ${name}${extra ? '  — ' + extra : ''}`);
};

const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
const pg = await ctx.newPage();
const errs = [];
pg.on('pageerror', e => errs.push(String(e)));

const visibleLabels = () => pg.evaluate(() =>
  [...document.querySelectorAll('.pv-region')].filter(r => {
    const rv = r.querySelector('.rv');
    return rv && getComputedStyle(rv).display !== 'none';
  }).map(r => r.dataset.field)
);

try {
  await pg.goto(URL, { waitUntil: 'networkidle', timeout: 60000 });
  await pg.waitForSelector('#pvTabs button', { timeout: 30000 });
  await pg.locator('#pvTabs button', { hasText: '菜单' }).click();   // 菜单热区最多，最能看出遮挡
  await pg.waitForTimeout(1500);

  ok('编辑模式开启（默认）', await pg.$eval('#pvInteract', e => e.checked));
  const nRegions = await pg.$$eval('.pv-region', els => els.length);
  ok('有热区可测', nRegions > 2, `regions=${nRegions}`);

  // 1) 默认：全部标签隐藏
  ok('默认无任何标题标签显示', (await visibleLabels()).length === 0);

  // 2) 悬停某热区 → 只显示它的标签
  const hit = await pg.evaluate(() => {
    const el = [...document.querySelectorAll('.pv-region')].find(e => {
      const r = e.getBoundingClientRect();
      return r.width > 50 && r.height > 50 && r.x > 60 && r.y > 60;
    });
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return { f: el.dataset.field, x: r.x + r.width / 2, y: r.y + r.height / 2 };
  });
  ok('找到可悬停热区', !!hit);
  if (hit) {
    await pg.mouse.move(hit.x, hit.y, { steps: 4 });
    await pg.waitForTimeout(200);
    const vis = await visibleLabels();
    // 注意：鼠标点可能同时压住多个重叠热区，pickBest（颜色类优先）才是「点击会编辑的」，
    // 所以这里断言「只显示一个」，至于显示的是谁，与点击选中的一致性在下一步验证。
    ok('悬停时只显示一个热区标题', vis.length === 1, vis.join(',') || '(none)');

    // 点击 → 浮窗打开；且「悬停显示的」与「点击选中的（.sel）」是同一个热区（所见即所点）
    await pg.mouse.click(hit.x, hit.y);
    await pg.waitForTimeout(400);
    const popOpen = await pg.$eval('#pop', e => !e.hidden);
    ok('悬停热区可点击打开浮窗', popOpen);
    const selF = await pg.$eval('.pv-region.sel', e => e.dataset.field).catch(() => null);
    ok('悬停显示的与点击选中的是同一个', !!selF && vis[0] === selF, `hover=${vis[0]} sel=${selF}`);
    ok('选中热区标签保持显示', !!selF && (await visibleLabels()).includes(selF));
    await pg.keyboard.press('Escape');
    await pg.waitForTimeout(300);
  }

  // 3) 移出预览区 → 标签全部隐藏
  await pg.mouse.move(60, 60, { steps: 4 });   // 移到左侧面板（离开 overlay）
  await pg.waitForTimeout(250);
  ok('移出后标签全部隐藏', (await visibleLabels()).length === 0);

  // 4) 悬停在热区外（stage 空白）→ 也全部隐藏
  const blank = await pg.evaluate(() => {
    const s = document.querySelector('#stage').getBoundingClientRect();
    return { x: s.x + 30, y: s.y + 30 };
  });
  await pg.mouse.move(blank.x, blank.y, { steps: 3 });
  await pg.waitForTimeout(250);
  ok('悬停空白处标签全部隐藏', (await visibleLabels()).length === 0);

  ok('全程无 JS 报错', errs.length === 0, errs.slice(0, 2).join(' | '));
  await pg.screenshot({ path: '../qq_bridge/tests/_shot_region_labels.png' });
} catch (e) {
  ok('脚本未抛异常', false, String(e).slice(0, 300));
} finally {
  await browser.close();
}

const failed = checks.filter(c => !c.pass);
console.log(`\n${checks.length - failed.length}/${checks.length} 通过`);
if (failed.length) { console.log('FAILED: ' + failed.map(f => f.name).join(', ')); process.exit(1); }
console.log('REGION_LABELS_OK');
